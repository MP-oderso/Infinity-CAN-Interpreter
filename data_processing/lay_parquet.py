from pathlib import Path
from dataclasses import dataclass
import csv
import re
import tempfile
import pyarrow as pa
import pyarrow.parquet as pq
import h5py
import pyarrow.compute as pc

# Import works both when started directly and via application.py
try:
    from Extern.Sharepoint.sharepoint_public_sync import SharePointClient, safe_target
    from conversion_db import ConversionDatabase
except ImportError:
    from .Extern.Sharepoint.sharepoint_public_sync import SharePointClient, safe_target
    from .conversion_db import ConversionDatabase

spc = SharePointClient(timeout=90)
root_path = Path(__file__).resolve().parent.parent

# a file still has to be downloaded and converted if its status is one of these
TODO_STATUS = ["new", "changed", "failed", "parquet deleted"]
DAY_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2})_")

url = "https://hochschulekempten-my.sharepoint.com/:f:/g/personal/stmmseif_hochschulekempten_onmicrosoft_com/IgDZN0bQJv3pQarjiJU8889jAQrw3zdKSNzvk75zhwHT6-Q?e=oMu64C"


@dataclass
class ParquetConverter:
    parquet_dir: Path = root_path/"sorted_data"
    signal_csv: Path = root_path/"gewollte_signale.csv"
    db_file: Path = None    # empty -> conversions.sqlite next to the Parquet files
    MS_PER_DAY: int = 86400000
    MAT_T_OFFSET: int = 719529
    samplerate: int = 50    # every signal is always downsampled to one value per 50 ms

    def __post_init__(self):
        self.parquet_dir.mkdir(parents=True, exist_ok=True)
        if self.db_file is None:
            self.db_file = self.parquet_dir/"conversions.sqlite"
        self.db = ConversionDatabase(self.db_file)

    def load_wanted_signals(self):
        # first column of the CSV = signal name, the two header rows are removed
        wanted = set()
        with open(self.signal_csv, newline="", encoding="utf-8-sig") as f:
            for row in csv.reader(f):
                if row and row[0].strip():
                    wanted.add(row[0].strip())
        wanted.discard("CAN_Signalverzeichnis")
        wanted.discard("Signal (Nachricht_Signal)")
        return wanted

    def scan_onedrive(self):
        # all .mat files from the OneDrive with test day, session and status, the slprj folders are not needed
        files = []
        for path, info in sorted(spc.list_files(url).items()):
            if not path.lower().endswith(".mat") or "slprj/" in path:
                continue
            # the OneDrive folder is the session, e.g. 2026-09-06_11-13-44/Measurement_3.mat
            session = path.split("/")[0] if "/" in path else "-"
            match = DAY_PATTERN.match(session)
            files.append({
                "path": path,
                "day": match[1] if match else "unknown",
                "session": session,
                "etag": info.get("etag"),
                "size": int(info.get("size") or 0),
            })
        self.update_status(files)
        return files

    def update_status(self, files):
        # status of every file from the database, e.g. after a conversion without scanning again
        known = self.db.all_files()
        for file in files:
            entry = known.get(file["path"])
            parquet_exists = self.parquet_path(file["path"]).exists()
            file["error"] = entry["error"] if entry else None
            if entry is None:
                # Parquet files from before the database count as converted
                file["status"] = "converted" if parquet_exists else "new"
            elif entry["status"] == "failed":
                file["status"] = "failed"
            elif entry["etag"] and file["etag"] and entry["etag"] != file["etag"]:
                file["status"] = "changed"
            elif entry["status"] == "no signals":
                file["status"] = "no signals"
            elif parquet_exists:
                file["status"] = "converted"
            else:
                file["status"] = "parquet deleted"
        return files

    def parquet_path(self, name):
        # name = path in the OneDrive, e.g. 2026-09-06_11-13-44/Measurement_3.mat -> 2026-09-06_11-13-44_Measurement_3.parquet
        parquet_name = Path(name).with_suffix(".parquet").as_posix().replace("/", "_").replace(" ", "_")
        return self.parquet_dir / parquet_name

    def mat_to_parquet(self, mat_file: Path, name=None, wanted=None):
        signal, time, value = [], [], []
        with h5py.File(mat_file, "r") as mat:
            for signal_name, data in mat.items():
                # only keep signals from the CSV (if a list was passed)
                if wanted is not None and signal_name not in wanted:
                    continue
                signal.extend([signal_name] * data.shape[1])
                time.extend((data[0] - self.MAT_T_OFFSET) * self.MS_PER_DAY)
                value.extend(data[1])

        if not signal:
            return None, set()

        # columns of the Parquet files: signal / time / value
        table = pa.table(
            {
                "signal": signal,
                "time": pa.array(time, type = pa.int64()).cast(pa.timestamp("ms")),
                "value": pc.round(pa.array(value, type = pa.float64()), ndigits=3),
            }
        )

        # downsampling: only the first value of every signal in each 50 ms window is kept
        _sorted = table.sort_by(
            [
                ("signal", "ascending"),
                ("time", "ascending"),
            ]
        )

        _time_ms = pc.cast(_sorted["time"], pa.int64())

        _bucket_ms = pa.array(
            [
                (t // self.samplerate) * self.samplerate
                for t in _time_ms.to_pylist()
            ],
            type=pa.int64(),
        )

        _sorted = _sorted.append_column("_bucket_ms", _bucket_ms)

        grouped = (
            _sorted
            .group_by(
                ["signal", "_bucket_ms"],
                use_threads=False,
            )
            .aggregate(
                [
                    ("time", "first"),
                    ("value", "first"),
                ]
            )
        )

        table = pa.table(
            {
                "signal": grouped["signal"],
                "time": grouped["time_first"],
                "value": grouped["value_first"],
            }
        )

        # name = path in the OneDrive, for local files the file name
        if name is None:
            name = mat_file.name
        target_path = self.parquet_path(name)

        pq.write_table(
            table,
            target_path,
            use_dictionary=['signal', 'value'],
            column_encoding={'time': 'DELTA_BINARY_PACKED'},
            compression='zstd',
            compression_level=6
        )

        print(f"File created: {target_path}")
        return target_path, set(signal)

    def convert_all(self, on_progress=None):
        # scans the OneDrive and converts every file that is not converted yet
        files = self.scan_onedrive()
        todo = [f for f in files if f["status"] in TODO_STATUS]
        print(f"{len(files)} .mat files found in the OneDrive, {len(todo)} still to convert")
        self.convert_files(todo, on_progress)

    def convert_files(self, files, on_progress=None):
        # files = list from scan_onedrive(). Every file is downloaded into a temp folder,
        # converted, saved in the database and deleted again.
        # on_progress(done_steps, total_steps, text) is called after every step, e.g. for a progress bar.
        # every file has two steps: download and conversion
        wanted = self.load_wanted_signals()
        total = len(files)
        total_steps = 2 * total
        if on_progress:
            on_progress(0, total_steps, f"{total} files selected, fetching download links ...")

        try:
            # the download links expire after a while, so they are fetched again right before the download
            download_urls = {path: info["url"] for path, info in spc.list_files(url).items()}
            with tempfile.TemporaryDirectory(prefix="mat_") as tmp:
                for i, file in enumerate(files):
                    name = file["path"]
                    if on_progress:
                        on_progress(2 * i, total_steps, f"Downloading {name} ({i + 1}/{total})")
                    try:
                        mat_file = safe_target(Path(tmp), name)
                        spc.download(download_urls[name], mat_file)
                    except Exception as e:
                        self.db.save(file, "failed", error=f"download: {e}")
                        print(f"{name}: download failed: {e}")
                        continue

                    if on_progress:
                        on_progress(2 * i + 1, total_steps, f"Converting {name} ({i + 1}/{total})")
                    try:
                        path, signals = self.mat_to_parquet(mat_file, name, wanted)
                        if path:
                            self.db.save(file, "converted", path.name, len(signals))
                        else:
                            self.db.save(file, "no signals")
                    except Exception as e:
                        self.db.save(file, "failed", error=f"conversion: {e}")
                        print(f"{name}: conversion failed: {e}")
                    mat_file.unlink(missing_ok=True)

            if on_progress:
                on_progress(total_steps, total_steps, f"Done: {total} files processed")
        finally:
            # the status is updated even if something goes wrong along the way
            self.update_status(files)


if __name__ == "__main__":
    converter = ParquetConverter()
    converter.convert_all()
