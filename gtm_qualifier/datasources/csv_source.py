"""CSV data source - works today; used for the pilot and tests."""
from __future__ import annotations
import csv
from typing import Iterable
from .base import DataSource


class CSVDataSource(DataSource):
    def __init__(self, path: str):
        self.path = path

    def fetch(self) -> Iterable[dict]:
        with open(self.path, newline="", encoding="utf-8") as f:
            yield from csv.DictReader(f)
