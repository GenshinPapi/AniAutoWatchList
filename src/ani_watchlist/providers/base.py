from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MetadataSearchResult:
    provider: str
    media_id: str
    title: str
    confidence_score: float
    payload: dict[str, Any]
