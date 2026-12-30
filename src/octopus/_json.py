"""Convert the normalized dataclass model into JSON-compatible values."""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any


def json_value(value: Any, *, exclude_fields: frozenset[str] = frozenset()) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: json_value(getattr(value, field.name), exclude_fields=exclude_fields)
            for field in fields(value)
            if field.name not in exclude_fields
        }
    if isinstance(value, dict):
        return {
            name: json_value(item, exclude_fields=exclude_fields)
            for key, item in value.items()
            if (name := str(key)) not in exclude_fields
        }
    if isinstance(value, (list, tuple)):
        return [json_value(item, exclude_fields=exclude_fields) for item in value]
    return value
