from pathlib import Path
from dataclasses import dataclass
from datetime import datetime
import csv
import tempfile
import pyarrow as pa
import pyarrow.parquet as pq
import h5py
import pyarrow.compute as pc

# Import klappt sowohl beim direkten Start als auch über application.py
try:
    from Extern.Sharepoint.sharepoint_public_sync import SharePointClient, safe_target
except ImportError:
    from .Extern.Sharepoint.sharepoint_public_sync import SharePointClient, safe_target

spc = SharePointClient(timeout=90)
root_path = Path(__file__).resolve().parent.parent

url = "https://hochschulekempten-my.sharepoint.com/:f:/g/personal/stmmseif_hochschulekempten_onmicrosoft_com/IgDZN0bQJv3pQarjiJU8889jAQrw3zdKSNzvk75zhwHT6-Q?e=oMu64C"


@dataclass
class ParquetUmwandlung:
    ungefiltert_mat: Path = root_path/"temp"
    ungefiltert_parquet: Path = root_path/"data"
    gefiltert_parquet: Path = root_path/"sorted_data"
    signal_csv: Path = root_path/"gewollte_signale.csv"
    log_datei: Path = root_path/"logs"/"umwandlung_log.txt"
    MS_PRO_TAG: int = 86400000
    MAT_T_OFFSET: int = 719529
    filterung: bool = True
    samplerate: int = 50

    def __post_init__(self):
        self.ungefiltert_mat.mkdir(parents=True, exist_ok=True)
        self.ungefiltert_parquet.mkdir(parents=True, exist_ok=True)
        self.gefiltert_parquet.mkdir(parents=True, exist_ok=True)
        self.log_datei.parent.mkdir(parents=True, exist_ok=True)

    def lade_csv(self):
        # erste Spalte der CSV = Signalname, die zwei Kopfzeilen werden rausgenommen
        gewollt = set()
        with open(self.signal_csv, newline="", encoding="utf-8-sig") as f:
            for zeile in csv.reader(f):
                if zeile and zeile[0].strip():
                    gewollt.add(zeile[0].strip())
        gewollt.discard("CAN_Signalverzeichnis")
        gewollt.discard("Signal (Nachricht_Signal)")
        return gewollt

    def onedrive_dateiliste(self):
        # alle .mat Dateien aus dem OneDrive, die slprj Ordner brauchen wir nicht
        dateien = {}
        for pfad, info in spc.list_files(url).items():
            if pfad.lower().endswith(".mat") and "slprj/" not in pfad:
                dateien[pfad] = info["url"]
        return dateien

    def mat_zu_parquet(self, mat_datei: Path, name=None, gewollt=None):
        signal, zeit, wert = [], [], []
        with h5py.File(mat_datei, "r") as datei:
            for signalname, daten in datei.items():
                # nur Signale aus der CSV übernehmen (wenn eine Liste übergeben wurde)
                if gewollt is not None and signalname not in gewollt:
                    continue
                signal.extend([signalname] * daten.shape[1])
                zeit.extend((daten[0] - self.MAT_T_OFFSET) * self.MS_PRO_TAG)
                wert.extend(daten[1])

        if not signal:
            return None, set()

        tabelle = pa.table(
            {
                "signal": signal,
                "zeit": pa.array(zeit, type = pa.int64()).cast(pa.timestamp("ms")),
                "wert": pc.round(pa.array(wert, type = pa.float64()), ndigits=3),
            }
        )

        if self.filterung:
            _sortiert = tabelle.sort_by(
                [
                    ("signal", "ascending"),
                    ("zeit", "ascending"),
                ]
            )

            _zeit_ms = pc.cast(_sortiert["zeit"], pa.int64())

            _abschnitt_ms = pa.array(
                [
                    (zeit // self.samplerate) * self.samplerate
                    for zeit in _zeit_ms.to_pylist()
                ],
                type=pa.int64(),
            )

            _sortiert = _sortiert.append_column("_abschnitt_ms", _abschnitt_ms)

            gruppiert = (
                _sortiert
                .group_by(
                    ["signal", "_abschnitt_ms"],
                    use_threads=False,
                )
                .aggregate(
                    [
                        ("zeit", "first"),
                        ("wert", "first"),
                    ]
                )
            )

            tabelle = pa.table(
                {
                    "signal": gruppiert["signal"],
                    "zeit": gruppiert["zeit_first"],
                    "wert": gruppiert["wert_first"],
                }
            )
            zielordner = self.gefiltert_parquet
        else:
            zielordner = self.ungefiltert_parquet

        # name = Pfad im OneDrive, bei lokalen Dateien Pfad relativ zum temp Ordner
        if name is None:
            name = mat_datei.relative_to(self.ungefiltert_mat).as_posix()
        parquet_name = Path(name).with_suffix(".parquet").as_posix().replace("/", "_").replace(" ", "_") #Änderung zu with_suffix zur Vereinfachung der Dateinamenserstellung, ebenso as_posix
        zielpfad = zielordner / parquet_name

        pq.write_table(
            tabelle,
            zielpfad,
            use_dictionary=['signal', 'wert'],
            column_encoding={'zeit': 'DELTA_BINARY_PACKED'},
            compression='zstd',
            compression_level=6
        )

        print(f"Datei erfolgreich erstellt: {zielpfad}")
        return zielpfad, set(signal)

    def alle_mat_zu_parquet(self):
        start = datetime.now()
        gewollt = self.lade_csv()
        gefunden = set()
        log_zeilen = []

        try:
            dateien = self.onedrive_dateiliste()
            print(f"{len(dateien)} .mat-Dateien im OneDrive gefunden")

            # Dateien werden nur kurz in einen temp Ordner geladen und danach wieder gelöscht
            with tempfile.TemporaryDirectory(prefix="mat_") as tmp:
                for name, download_url in sorted(dateien.items()):
                    try:
                        mat_datei = safe_target(Path(tmp), name)
                        spc.download(download_url, mat_datei)
                    except Exception as e:
                        log_zeilen.append(f"{name} | Download FEHLER: {e} | Umwandlung nicht versucht")
                        continue

                    try:
                        pfad, signale = self.mat_zu_parquet(mat_datei, name, gewollt)
                        gefunden.update(signale)
                        if pfad:
                            ergebnis = f"OK ({len(signale)} Signale)"
                        else:
                            ergebnis = "übersprungen (keine gewollten Signale)"
                    except Exception as e:
                        ergebnis = f"FEHLER: {e}"

                    log_zeilen.append(f"{name} | Download OK | Umwandlung {ergebnis}")
                    mat_datei.unlink()
        finally:
            # Log wird auch geschrieben, wenn zwischendrin was schiefgeht
            self.schreibe_log(start, log_zeilen, gewollt, gefunden)

    def schreibe_log(self, start, log_zeilen, gewollt, gefunden):
        fehlend = sorted(gewollt - gefunden)
        anzahl_ok = len([z for z in log_zeilen if "Umwandlung OK" in z])

        with open(self.log_datei, "a", encoding="utf-8") as f:
            f.write("\n" + "#" * 80 + "\n")
            f.write(f"Lauf {start:%Y-%m-%d %H:%M:%S} bis {datetime.now():%H:%M:%S} | "
                    f"filterung={self.filterung} | {anzahl_ok}/{len(log_zeilen)} Dateien OK\n")
            f.write("\n".join(log_zeilen) + "\n")
            f.write(f"\nEinträge aus CSV in keiner Datei gefunden ({len(fehlend)}/{len(gewollt)}):\n")
            f.write("\n".join(fehlend) + "\n")

        print(f"Log angehängt: {self.log_datei}")


if __name__ == "__main__":
    umwandler = ParquetUmwandlung(filterung=False)
    umwandler.alle_mat_zu_parquet()
