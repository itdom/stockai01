from __future__ import annotations

from collections import defaultdict
from typing import Any


def clean_stock_price(
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    deduped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        deduped[(row["dt"], row["stock_code"])] = dict(row)

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in deduped.values():
        grouped[row["stock_code"]].append(row)

    cleaned: list[dict[str, Any]] = []
    for stock_code, stock_rows in grouped.items():
        stock_rows.sort(key=lambda item: item["dt"])
        previous_close: float | None = None
        previous_turnover_rate = 0.0
        for row in stock_rows:
            close_price = float(row.get("close") or previous_close or 0.0)
            open_price = float(row.get("open") or previous_close or close_price)
            high_price = float(row.get("high") or max(open_price, close_price))
            low_price = float(row.get("low") or min(open_price, close_price))
            volume = float(row.get("volume") or 0.0)
            turnover_amount = float(row.get("amount") or (close_price * volume))
            turnover_rate = row.get("turnover_rate")
            if turnover_rate is None:
                turnover_rate = previous_turnover_rate
            turnover_rate = float(turnover_rate or 0.0)
            cleaned.append(
                {
                    "dt": row["dt"],
                    "stock_code": stock_code,
                    "stock_name": row.get("stock_name", stock_code),
                    "open": round(open_price, 4),
                    "high": round(max(high_price, open_price, close_price), 4),
                    "low": round(min(low_price, open_price, close_price), 4),
                    "close": round(close_price, 4),
                    "volume": round(volume, 4),
                    "turnover_rate": round(turnover_rate, 4),
                    "turnover_amount": round(turnover_amount, 4),
                }
            )
            previous_close = close_price
            previous_turnover_rate = turnover_rate
    cleaned.sort(key=lambda item: (item["dt"], item["stock_code"]))
    return cleaned


def clean_stock_capital(
    capital_rows: list[dict[str, Any]],
    price_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    raw_index: dict[tuple[str, str], float] = defaultdict(float)
    name_index: dict[str, str] = {}
    for row in capital_rows:
        key = (row["dt"], row["stock_code"])
        raw_index[key] += float(row.get("net_inflow") or 0.0)
        name_index[row["stock_code"]] = row.get("stock_name", row["stock_code"])

    cleaned: list[dict[str, Any]] = []
    for row in price_rows:
        key = (row["dt"], row["stock_code"])
        cleaned.append(
            {
                "dt": row["dt"],
                "stock_code": row["stock_code"],
                "stock_name": name_index.get(row["stock_code"], row["stock_name"]),
                "net_inflow": round(raw_index.get(key, 0.0), 4),
            }
        )
    cleaned.sort(key=lambda item: (item["dt"], item["stock_code"]))
    return cleaned


def attach_sector_data(
    price_rows: list[dict[str, Any]],
    stock_sector_rows: list[dict[str, Any]],
    sector_metrics_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    sector_index = {row["stock_code"]: row for row in stock_sector_rows}
    metric_index = {
        (row["dt"], row["sector"]): row for row in sector_metrics_rows
    }
    rows: list[dict[str, Any]] = []
    for price_row in price_rows:
        sector_row = sector_index.get(price_row["stock_code"])
        sector = sector_row["sector"] if sector_row else "UNKNOWN"
        metric_row = metric_index.get((price_row["dt"], sector), {})
        rows.append(
            {
                "dt": price_row["dt"],
                "stock_code": price_row["stock_code"],
                "stock_name": price_row["stock_name"],
                "sector": sector,
                "sector_pct_chg": float(metric_row.get("sector_pct_chg", 0.0)),
                "sector_turnover": float(metric_row.get("sector_turnover", 0.0)),
                "limit_up_count": int(metric_row.get("limit_up_count", 0)),
            }
        )
    rows.sort(key=lambda item: (item["dt"], item["stock_code"]))
    return rows


def latest_fundamental_by_stock(
    rows: list[dict[str, Any]],
    default_names: dict[str, str],
) -> list[dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        current = latest.get(row["stock_code"])
        if current is None or row["report_date"] >= current["report_date"]:
            latest[row["stock_code"]] = dict(row)

    finalized: list[dict[str, Any]] = []
    for stock_code, stock_name in default_names.items():
        row = latest.get(
            stock_code,
            {
                "report_date": "",
                "stock_code": stock_code,
                "stock_name": stock_name,
                "profit_yoy": None,
            },
        )
        finalized.append(
            {
                "report_date": row["report_date"],
                "stock_code": stock_code,
                "stock_name": row.get("stock_name", stock_name),
                "profit_yoy": row.get("profit_yoy"),
            }
        )
    finalized.sort(key=lambda item: item["stock_code"])
    return finalized
