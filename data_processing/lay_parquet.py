from pathlib import Path
from dataclasses import dataclass
from datetime import datetime
import csv
import tempfile
import pyarrow as pa
import pyarrow.parquet as pq
import h5py
import pyarrow.compute as pc

# Import works both when started directly and via application.py
try:
    from Extern.Sharepoint.sharepoint_public_sync import SharePointClient, safe_target
except ImportError:
    from .Extern.Sharepoint.sharepoint_public_sync import SharePointClient, safe_target

spc = SharePointClient(timeout=90)
root_path = Path(__file__).resolve().parent.parent

url = "https://hochschulekempten-my.sharepoint.com/:f:/g/personal/stmmseif_hochschulekempten_onmicrosoft_com/IgDZN0bQJv3pQarjiJU8889jAQrw3zdKSNzvk75zhwHT6-Q?e=oMu64C"


@dataclass
class ParquetConverter:
    mat_dir: Path = root_path/"temp"
    raw_parquet_dir: Path = root_path/"data"
    downsampled_parquet_dir: Path = root_path/"sorted_data"
    signal_csv: Path = root_path/"gewollte_signale.csv"
    log_file: Path = root_path/"logs"/"conversion_log.txt"
    MS_PER_DAY: int = 86400000
    MAT_T_OFFSET: int = 719529
    downsampling: bool = True
    samplerate: int = 50

    def __post_init__(self):
        self.mat_dir.mkdir(parents=True, exist_ok=True)
        self.raw_parquet_dir.mkdir(parents=True, exist_ok=True)
        self.downsampled_parquet_dir.mkdir(parents=True, exist_ok=True)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)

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

    def list_onedrive_files(self):
        # all .mat files from the OneDrive, the slprj folders are not needed
        files = {}
        for path, info in spc.list_files(url).items():
            if path.lower().endswith(".mat") and "slprj/" not in path:
                files[path] = info["url"]
        return files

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

        if self.downsampling:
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
            target_dir = self.downsampled_parquet_dir
        else:
            target_dir = self.raw_parquet_dir

        # name = path in the OneDrive, for local files the path relative to the temp folder
        if name is None:
            name = mat_file.relative_to(self.mat_dir).as_posix()
        parquet_name = Path(name).with_suffix(".parquet").as_posix().replace("/", "_").replace(" ", "_") # with_suffix and as_posix simplify building the file name
        target_path = target_dir / parquet_name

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
        # on_progress(done_steps, total_steps, text) is called after every step, e.g. for a progress bar.
        # every file has two steps: download and conversion
        start = datetime.now()
        wanted = self.load_wanted_signals()
        found = set()
        log_lines = []

        try:
            files = self.list_onedrive_files()
            print(f"{len(files)} .mat files found in the OneDrive")
            total = len(files)
            total_steps = 2 * total
            if on_progress:
                on_progress(0, total_steps, f"{total} files found")

            # files are only downloaded into a temp folder briefly and deleted afterwards
            with tempfile.TemporaryDirectory(prefix="mat_") as tmp:
                for i, (name, download_url) in enumerate(sorted(files.items())):
                    if on_progress:
                        on_progress(2 * i, total_steps, f"Downloading {name} ({i + 1}/{total})")
                    try:
                        mat_file = safe_target(Path(tmp), name)
                        spc.download(download_url, mat_file)
                    except Exception as e:
                        log_lines.append(f"{name} | download ERROR: {e} | conversion not attempted")
                        continue

                    if on_progress:
                        on_progress(2 * i + 1, total_steps, f"Converting {name} ({i + 1}/{total})")
                    try:
                        path, signals = self.mat_to_parquet(mat_file, name, wanted)
                        found.update(signals)
                        if path:
                            result = f"OK ({len(signals)} signals)"
                        else:
                            result = "skipped (no wanted signals)"
                    except Exception as e:
                        result = f"ERROR: {e}"

                    log_lines.append(f"{name} | download OK | conversion {result}")
                    mat_file.unlink()

            if on_progress:
                on_progress(total_steps, total_steps, f"Done: {total} files processed")
        finally:
            # the log is written even if something goes wrong along the way
            self.write_log(start, log_lines, wanted, found)

    def write_log(self, start, log_lines, wanted, found):
        missing = sorted(wanted - found)
        ok_count = len([line for line in log_lines if "conversion OK" in line])

        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write("\n" + "#" * 80 + "\n")
            f.write(f"Run {start:%Y-%m-%d %H:%M:%S} to {datetime.now():%H:%M:%S} | "
                    f"downsampling={self.downsampling} | {ok_count}/{len(log_lines)} files OK\n")
            f.write("\n".join(log_lines) + "\n")
            f.write(f"\nCSV entries not found in any file ({len(missing)}/{len(wanted)}):\n")
            f.write("\n".join(missing) + "\n")

        print(f"Log appended: {self.log_file}")


if __name__ == "__main__":
    converter = ParquetConverter(downsampling=False)
    converter.convert_all()
