"""
Small SQLite database that remembers which OneDrive files were already downloaded and converted.
One row per .mat file, the path in the OneDrive is the key. The etag is the version of the file
on the OneDrive, so a file that was changed there afterwards can be recognized.

status: "converted"  -> Parquet file was written
        "no signals" -> file was read, but it has none of the wanted signals
        "failed"     -> download or conversion did not work, see error
"""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path


class ConversionDatabase:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.execute("""
            CREATE TABLE IF NOT EXISTS files (
                path         TEXT PRIMARY KEY,
                day          TEXT,
                session      TEXT,
                etag         TEXT,
                size         INTEGER,
                status       TEXT NOT NULL,
                parquet_file TEXT,
                signals      INTEGER,
                processed_at TEXT,
                error        TEXT
            )
        """)

    def execute(self, sql, params=()):
        # a new connection for every call, so it also works from the Streamlit threads
        with closing(sqlite3.connect(self.path)) as con:
            con.row_factory = sqlite3.Row
            with con:   # commits at the end
                return con.execute(sql, params).fetchall()

    def save(self, file, status, parquet_file=None, signals=None, error=None):
        # file = entry from ParquetConverter.scan_onedrive(), an existing row is overwritten
        self.execute("""
            INSERT OR REPLACE INTO files
                (path, day, session, etag, size, status, parquet_file, signals, processed_at, error)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (file["path"], file["day"], file["session"], file["etag"], file["size"],
              status, parquet_file, signals, datetime.now().isoformat(timespec="seconds"), error))

    def all_files(self):
        # path -> row (works like a dict: row["status"])
        return {row["path"]: row for row in self.execute("SELECT * FROM files")}
