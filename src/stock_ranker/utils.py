from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable


def stable_int(value: str) -> int:
    total = 0
    for index, char in enumerate(value, start=1):
        total += index * ord(char)
    return total


def trading_days(start: date, end: date) -> list[date]:
    current = start
    days: list[date] = []
    while current <= end:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def to_iso(dt: date | datetime | str) -> str:
    if isinstance(dt, str):
        return dt
    if isinstance(dt, datetime):
        return dt.date().isoformat()
    return dt.isoformat()


def group_by(rows: Iterable[dict[str, Any]], key: str) -> dict[Any, list[dict[str, Any]]]:
    grouped: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row[key]].append(row)
    return grouped


def minmax_map(values: dict[Any, float], neutral: float = 0.5) -> dict[Any, float]:
    if not values:
        return {}
    numeric_values = list(values.values())
    min_value = min(numeric_values)
    max_value = max(numeric_values)
    if max_value == min_value:
        return {key: neutral for key in values}
    return {
        key: (value - min_value) / (max_value - min_value)
        for key, value in values.items()
    }


def ensure_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    ensure_directory(path.parent)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    columns = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def write_json(payload: dict[str, Any], path: Path) -> None:
    ensure_directory(path.parent)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def average(values: Iterable[float], default: float = 0.0) -> float:
    items = list(values)
    if not items:
        return default
    return sum(items) / len(items)
