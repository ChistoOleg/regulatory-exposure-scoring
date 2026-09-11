"""DataSource interface: anything that yields raw company records (dicts)."""
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Iterable


class DataSource(ABC):
    @abstractmethod
    def fetch(self) -> Iterable[dict]:
        """Yield raw company records as dicts (parsed later by Company.from_record)."""
        raise NotImplementedError
