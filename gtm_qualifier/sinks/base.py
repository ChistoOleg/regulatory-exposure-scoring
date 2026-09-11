"""Sink interface: anything that consumes qualification results."""
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Sequence
from ..models import QualificationResult


class Sink(ABC):
    @abstractmethod
    def write(self, results: Sequence[QualificationResult]) -> None:
        raise NotImplementedError
