import csv
import http.cookiejar
import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener

import h5py
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

root_path = Path(__file__).resolve().parent.parent

ONEDRIVE_URL = "https://hochschulekempten-my.sharepoint.com/:f:/g/personal/stmmseif_hochschulekempten_onmicrosoft_com/IgDZN0bQJv3pQarjiJU8889jAQrw3zdKSNzvk75zhwHT6-Q?e=oMu64C"
SIGNAL_CSV = root_path / "gewollte_signale.csv"
UNGEFILTERT_PARQUET = root_path / "data"
GEFILTERT_PARQUET = root_path / "sorted_data"
LOG_DATEI = root_path / "logs" / "umwandlung_log.txt"

MS_PRO_TAG = 86400000
MAT_T_OFFSET = 719529
KOPFZEILEN = {"CAN_Signalverzeichnis", "Signal (Nachricht_Signal)"}


def lade_csv():
    with open(SIGNAL_CSV, newline="", encoding="utf-8-sig") as f:
        return {z[0].strip() for z in csv.reader(f) if z and z[0].strip()} - KOPFZEILEN


def onedrive_dateiliste(url, opener):
    """Gibt {relativer_pfad: download_url} aller .mat-Dateien zurück (ohne slprj)."""
    def get(u):
        with opener.open(Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=90) as r:
            return r.read().decode("utf-8", errors="replace"), r.geturl()

    seite, final_url = get(url)
    feld = lambda n: re.search(r'"' + re.escape(n) + r'":"([^"]+)"', seite).group(1).replace(r"\u002f", "/")
    drive, token = feld(".driveUrl"), feld(".driveAccessToken")
    ordner = unquote(parse_qs(urlparse(final_url).query)["id"][0])[len(feld("listUrl")) + 1:]

    offen = [("", f"{drive}/root:/{quote(ordner, safe='/')}:/children?{token}")]
    dateien = {}
    while offen:
        parent, u = offen.pop()
        antwort = json.loads(get(u)[0])
        for item in antwort.get("value", []):
            rel = f"{parent}/{item['name']}" if parent else item["name"]
            if "folder" in item and item["name"] != "slprj":
                offen.append((rel, f"{drive}/items/{item['id']}/children?{token}"))
            elif "file" in item and rel.lower().endswith(".mat"):
                dateien[rel] = item.get("@content.downloadUrlNoAuth") or item["@content.downloadUrl"]
        if "@odata.nextLink" in antwort:
            offen.append((parent, antwort["@odata.nextLink"]))
    return dateien


def mat_zu_parquet(mat_datei, rel, gewollt, filterung, samplerate):
    signal, zeit, wert = [], [], []
    with h5py.File(mat_datei, "r") as datei:
        for name, daten in datei.items():
            if name not in gewollt:                       # CSV-Filter
                continue
            signal.extend([name] * daten.shape[1])
            zeit.extend((daten[0] - MAT_T_OFFSET) * MS_PRO_TAG)
            wert.extend(daten[1])
    if not signal:
        return None, set()

    tabelle = pa.table(
        {
            "signal": signal,
            "zeit": pa.array(zeit, type=pa.int64()).cast(pa.timestamp("ms")),
            "wert": pc.round(pa.array(wert, type=pa.float64()), ndigits=3),
        }
    )

    if filterung:
        _sortiert = tabelle.sort_by([("signal", "ascending"), ("zeit", "ascending")])
        _zeit_ms = pc.cast(_sortiert["zeit"], pa.int64())
        _abschnitt_ms = pa.array(
            [(z // samplerate) * samplerate for z in _zeit_ms.to_pylist()],
            type=pa.int64(),
        )
        _sortiert = _sortiert.append_column("_abschnitt_ms", _abschnitt_ms)
        gruppiert = _sortiert.group_by(["signal", "_abschnitt_ms"], use_threads=False).aggregate(
            [("zeit", "first"), ("wert", "first")]
        )
        tabelle = pa.table(
            {"signal": gruppiert["signal"], "zeit": gruppiert["zeit_first"], "wert": gruppiert["wert_first"]}
        )
        zielordner = GEFILTERT_PARQUET
    else:
        zielordner = UNGEFILTERT_PARQUET

    parquet_name = Path(rel).with_suffix(".parquet").as_posix().replace("/", "_").replace(" ", "_")
    zielpfad = zielordner / parquet_name
    pq.write_table(
        tabelle,
        zielpfad,
        use_dictionary=["signal", "wert"],
        column_encoding={"zeit": "DELTA_BINARY_PACKED"},
        compression="zstd",
        compression_level=6,
    )
    print(f"Datei erfolgreich erstellt: {zielpfad}")
    return zielpfad, set(signal)


def alle_mat_zu_parquet(filterung=True, samplerate=50):
    """Lädt alle .mat aus OneDrive in einen temporären Ordner, wandelt sie um
    (nur Signale aus der CSV) und hängt ein Protokoll an die Logdatei an."""
    start = datetime.now()
    for ordner in (UNGEFILTERT_PARQUET, GEFILTERT_PARQUET, LOG_DATEI.parent):
        ordner.mkdir(parents=True, exist_ok=True)

    gewollt = lade_csv()
    opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    zeilen, gefunden = [], set()

    try:
        dateien = onedrive_dateiliste(ONEDRIVE_URL, opener)
        print(f"{len(dateien)} .mat-Dateien im OneDrive gefunden")

        with tempfile.TemporaryDirectory(prefix="mat_") as tmp:
            for rel, url in sorted(dateien.items()):
                mat_datei = Path(tmp) / rel
                mat_datei.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with opener.open(url, timeout=90) as r, open(mat_datei, "wb") as f:
                        shutil.copyfileobj(r, f)
                except Exception as e:
                    zeilen.append(f"{rel} | Download FEHLER: {e} | Umwandlung nicht versucht")
                    continue
                try:
                    pfad, signale = mat_zu_parquet(mat_datei, rel, gewollt, filterung, samplerate)
                    gefunden |= signale
                    umwandlung = f"OK ({len(signale)} Signale)" if pfad else "übersprungen (keine gewollten Signale)"
                except Exception as e:
                    umwandlung = f"FEHLER: {e}"
                zeilen.append(f"{rel} | Download OK | Umwandlung {umwandlung}")
                mat_datei.unlink()
    finally:
        fehlend = sorted(gewollt - gefunden)
        ok = sum("Umwandlung OK" in z for z in zeilen)
        with open(LOG_DATEI, "a", encoding="utf-8") as f:
            f.write(f"\n{'#' * 80}\nLauf {start:%Y-%m-%d %H:%M:%S} bis {datetime.now():%H:%M:%S} | "
                    f"filterung={filterung} | {ok}/{len(zeilen)} Dateien OK\n")
            f.write("\n".join(zeilen) + "\n")
            f.write(f"\nEinträge aus CSV in keiner Datei gefunden ({len(fehlend)}/{len(gewollt)}):\n")
            f.write("\n".join(fehlend) + "\n")
        print(f"Log angehängt: {LOG_DATEI}")