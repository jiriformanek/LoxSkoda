"""Append-only Excel history using atomic replacement, preserving the legacy columns."""

import os
import tempfile
import threading
from pathlib import Path

from openpyxl import Workbook, load_workbook

COLUMNS = [
    ("Timestamp", "timestamp"),
    ("VIN", "vin"),
    ("SOC (%)", "soc"),
    ("Range (km)", "range"),
    ("Total Kilometers", "total_kilometers"),
    ("Charging State", "charging_state"),
    ("Charging Power (kW)", "charging_power"),
    ("Remaining Minutes to Full", "remaining_minutes"),
    ("Charging Limit (%)", "charging_limit"),
    ("Doors Locked", "doors_locked"),
    ("Doors Closed", "doors_closed"),
    ("Windows Closed", "windows_closed"),
    ("Heating Active", "heating_active"),
    ("Heating Temperature", "heating_temperature"),
    ("Outside Temperature", "outside_temperature"),
]


class SnapshotManager:
    def __init__(self, filename: str):
        self.path = Path(filename)
        self.lock = threading.Lock()

    def _load(self):
        # A corrupt workbook must never be replaced with a new empty one.
        if self.path.exists():
            book = load_workbook(self.path)
            try:
                if "Snapshots" not in book.sheetnames:
                    raise ValueError("Existing workbook has no Snapshots worksheet")
                actual = [cell.value for cell in book["Snapshots"][1]][: len(COLUMNS)]
                if actual != [header for header, _ in COLUMNS]:
                    raise ValueError("Existing workbook has incompatible snapshot columns")
            except Exception:
                book.close()
                raise
            return book
        book = Workbook()
        book.active.title = "Snapshots"
        book.active.append([header for header, _ in COLUMNS])
        return book

    def save_snapshot(self, data: dict) -> None:
        if not data.get("vin") or not data.get("last_update"):
            raise ValueError("A snapshot needs a VIN and an observation timestamp")
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            book = self._load()
            sheet = book["Snapshots"]
            values = dict(data, timestamp=data["last_update"], heating_active=data.get("heating"))
            sheet.append([values.get(field) for _, field in COLUMNS])
            handle, temporary = tempfile.mkstemp(suffix=".xlsx", dir=str(self.path.parent))
            os.close(handle)
            try:
                book.save(temporary)
                with open(temporary, "r+b") as saved:
                    os.fsync(saved.fileno())
                os.replace(temporary, self.path)
            finally:
                book.close()
                if os.path.exists(temporary):
                    os.unlink(temporary)

    def get_snapshots_for_vin(self, vin: str, limit: int = 100) -> list[dict]:
        with self.lock:
            if not self.path.exists():
                return []
            book = self._load()
            try:
                sheet = book["Snapshots"]
                result = []
                for values in reversed(list(sheet.iter_rows(min_row=2, values_only=True))):
                    if values[1] == vin:
                        result.append({field: value for (_, field), value in zip(COLUMNS, values)})
                        if len(result) >= limit:
                            break
                return result
            finally:
                book.close()

    def get_latest_snapshot(self, vin: str):
        rows = self.get_snapshots_for_vin(vin, 1)
        return rows[0] if rows else None
