"""
Reads the Parquet files of a test day with DuckDB and stores the signals in dataclasses.

- One dataclass per control unit (device = message name before the first "_": AMS, INV, IVT,
  VCU, ...), generated from CAN_Signalverzeichnis.csv. Every signal is a field (name without
  the device prefix). Unit, CAN ID and message are stored only once, on the class.
- Every field holds a matrix of time-value pairs (structured numpy array, 16 bytes per point):
  "time"  = ISO 8601 timestamp (datetime64[ms], local time of the logger, no time zone)
  "value" = value (float64)
- Test day = date at the start of the file name ("YYYY-MM-DD_..."). All files of a day are read
  together, so every signal has one continuous, time-sorted matrix.
- Data is loaded on first access and only for the requested device. unload() frees the memory.

Example:
    day = ParquetReader(downsampling=True).read_test_day("2026-09-13")   # True: sorted_data, False: data
    m = day["IMU"].data1_Acc_Y               # [(time, value), ...]
    m["time"], m["value"]                    # times only / values only
    day["IMU"].units["data1_Acc_Y"]          # "m/s²"
    day["IMU"].message("IMU_data2")          # all signals of one message
    day.unload("IMU")
"""

from __future__ import annotations

import csv
import keyword
import re
from dataclasses import dataclass, field, fields, make_dataclass
from pathlib import Path
from typing import ClassVar

import duckdb
import numpy as np

root_path = Path(__file__).resolve().parent.parent

DATE_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2})_")
TIME_VALUE = np.dtype([("time", "datetime64[ms]"), ("value", np.float64)])
EMPTY = np.empty(0, TIME_VALUE)      # one shared, read-only matrix for all signals without values
EMPTY.flags.writeable = False
BATCH_ROWS = 1 << 20                 # rows per batch when transferring from DuckDB

# Column names in CAN_Signalverzeichnis.csv
CSV_SIGNAL, CSV_MESSAGE, CSV_CAN_ID, CSV_UNIT = "Signal (Nachricht_Signal)", "Nachricht", "CAN-ID", "Einheit"


@dataclass(slots=True)
class CanDevice:
    """Base class of the device dataclasses; ParquetReader generates the subclasses."""

    device: ClassVar[str]
    messages: ClassVar[dict[str, list[str]]]   # message -> field names
    can_ids: ClassVar[dict[str, str]]          # message -> CAN ID
    units: ClassVar[dict[str, str]]            # field -> unit
    signal_names: ClassVar[dict[str, str]]     # field -> signal name in the Parquet files

    def signals(self) -> dict[str, np.ndarray]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    def signals_with_data(self) -> dict[str, np.ndarray]:
        return {n: m for n, m in self.signals().items() if len(m)}

    def message(self, name: str) -> dict[str, np.ndarray]:
        return {f: getattr(self, f) for f in self.messages[name]}

    def message_of(self, field_name: str) -> str:
        return next(m for m, f in self.messages.items() if field_name in f)

    def __repr__(self) -> str:
        return (f"{type(self).__name__}({len(self.messages)} messages, "
                f"{len(self.signals_with_data())}/{len(fields(self))} signals with data)")


def identifier(name: str) -> str:
    # valid Python name that does not collide with methods/attributes of CanDevice
    name = re.sub(r"\W", "_", name)
    if not name or name[0].isdigit() or keyword.iskeyword(name) or hasattr(CanDevice, name):
        name = "_" + name
    return name


@dataclass(eq=False)
class TestDay:
    """All files of one test day. Devices are loaded on first access (day["AMS"])."""

    date: str
    files: list[str]
    reader: ParquetReader = field(repr=False)
    devices: dict[str, CanDevice] = field(default_factory=dict)   # devices loaded so far
    _signals: frozenset[str] | None = field(default=None, repr=False)

    @property
    def signals_in_files(self) -> frozenset[str]:
        if self._signals is None:   # reads only the signal column, once per test day
            self._signals = frozenset(s for (s,) in self.reader.sql(
                "SELECT DISTINCT signal FROM read_parquet($f)", f=self.files).fetchall())
        return self._signals

    @property
    def devices_with_data(self) -> list[str]:
        present = {self.reader.signal_device.get(s) for s in self.signals_in_files}
        return [d for d in self.reader.classes if d in present]

    @property
    def unknown_signals(self) -> set[str]:
        return set(self.signals_in_files - self.reader.signal_device.keys())

    def __getitem__(self, device: str) -> CanDevice:
        if device not in self.devices:
            self.devices[device] = self.reader.load_device(self.files, device)
        return self.devices[device]

    def __iter__(self):
        # note: loads all devices with data one after another and keeps them in memory
        return (self[d] for d in self.devices_with_data)

    def __len__(self) -> int:
        return len(self.devices_with_data)

    def unload(self, *devices: str):
        for d in devices or list(self.devices):
            self.devices.pop(d, None)

    def __repr__(self) -> str:
        return f"TestDay({self.date} | {len(self.files)} files | loaded: {', '.join(self.devices) or '-'})"


@dataclass
class ParquetReader:
    downsampling: bool = True                        # same as ParquetConverter: True -> sorted_data, False -> data
    parquet_dir: Path | None = None                  # empty -> folder matching downsampling
    signal_list: Path = root_path / "CAN_Signalverzeichnis.csv"
    spill_dir: Path = root_path / "temp" / "duckdb"  # used if RAM is not enough while sorting

    def __post_init__(self):
        self.parquet_dir = Path(self.parquet_dir or root_path / ("sorted_data" if self.downsampling else "data"))
        self.con = duckdb.connect(config={"temp_directory": str(self.spill_dir)})
        self.classes: dict[str, type[CanDevice]] = {}   # device -> dataclass
        self.signal_device: dict[str, str] = {}         # signal name -> device

        groups: dict[str, list[dict]] = {}
        with open(self.signal_list, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                row = {k: (v or "").strip() for k, v in row.items()}
                if row[CSV_SIGNAL] and row[CSV_MESSAGE]:
                    groups.setdefault(row[CSV_MESSAGE].split("_", 1)[0], []).append(row)

        for device, rows in groups.items():
            ns = {"device": device, "messages": {}, "can_ids": {}, "units": {}, "signal_names": {}}
            for row in rows:
                signal, message = row[CSV_SIGNAL], row[CSV_MESSAGE]
                name = identifier(signal.removeprefix(device + "_"))
                if name in ns["signal_names"]:   # duplicate entry in the signal list
                    continue
                ns["messages"].setdefault(message, []).append(name)
                ns["can_ids"].setdefault(message, row[CSV_CAN_ID])
                ns["units"][name] = row[CSV_UNIT]
                ns["signal_names"][name] = signal
                self.signal_device[signal] = device
            class_fields = [(n, np.ndarray, field(default_factory=lambda: EMPTY)) for n in ns["signal_names"]]
            self.classes[device] = make_dataclass(identifier(device), class_fields, bases=(CanDevice,),
                                                  namespace=ns, slots=True, repr=False)

    def sql(self, query: str, **params) -> duckdb.DuckDBPyRelation:
        return self.con.sql(query, params=params)

    def load_device(self, files: list[str], device: str) -> CanDevice:
        cls = self.classes[device]
        field_of = {s: n for n, s in cls.signal_names.items()}
        signals = sorted(field_of)
        p = {"f": files, "s": signals, "a": signals[0], "b": signals[-1]}
        # BETWEEN is applied while reading the Parquet files -> only this device's data is read.
        # The Parquet columns are named signal / time / value (written by lay_parquet.py).
        source = "FROM read_parquet($f) WHERE signal BETWEEN $a AND $b AND signal IN (SELECT unnest($s))"

        # 1. number of values per signal -> allocate one matrix of the right size for the whole device
        counts = self.sql(f"SELECT signal, count(*) {source} GROUP BY signal ORDER BY signal", **p).fetchall()
        matrix = np.empty(sum(n for _, n in counts), TIME_VALUE)

        # 2. write sorted batches straight into the matrix (no intermediate copy of all data)
        pos = 0
        for batch in self.sql(f"SELECT epoch_ms(time), value {source} ORDER BY signal, time", **p).to_arrow_reader(BATCH_ROWS):
            n = batch.num_rows
            matrix["time"][pos:pos + n] = batch.column(0).to_numpy().view("datetime64[ms]")
            matrix["value"][pos:pos + n] = batch.column(1).to_numpy(zero_copy_only=False)
            pos += n

        # 3. every signal gets its slice of the matrix (a view, not a copy)
        values, pos = {}, 0
        for signal, n in counts:
            values[field_of[signal]] = matrix[pos:pos + n]
            pos += n
        return cls(**values)

    def files_per_test_day(self) -> dict[str, list[str]]:
        days: dict[str, list[str]] = {}
        for file in sorted(self.parquet_dir.glob("*.parquet")):
            # date from the logger folder in the file name, otherwise date of the first timestamp
            match = DATE_PATTERN.match(file.name)
            day = match[1] if match else str(self.sql(
                "SELECT min(time)::DATE FROM read_parquet($f)", f=[file.as_posix()]).fetchall()[0][0])
            days.setdefault(day, []).append(file.as_posix())
        return dict(sorted(days.items()))

    def read_test_day(self, date: str, files: list[str | Path] | None = None) -> TestDay:
        files = files or self.files_per_test_day().get(date)
        if not files:
            raise FileNotFoundError(f"No Parquet files for test day {date} in {self.parquet_dir}")
        return TestDay(date, [Path(f).as_posix() for f in files], self)

    def read_all_test_days(self) -> dict[str, TestDay]:
        return {date: TestDay(date, files, self) for date, files in self.files_per_test_day().items()}


if __name__ == "__main__":
    reader = ParquetReader()
    print(f"{len(reader.classes)} device classes: {', '.join(reader.classes)}")
    for day in reader.read_all_test_days().values():
        print(f"{day.date}: {len(day.files)} files | devices with data: {', '.join(day.devices_with_data)}"
              f" | {len(day.unknown_signals)} signals not in the signal list")
