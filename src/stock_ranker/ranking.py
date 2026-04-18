from __future__ import annotations

from collections import defaultdict
from typing import Any

from .utils import group_by


def compute_stock_scores(
    stock_with_sector_rows: list[dict[str, Any]],
    capital_factor_rows: list[dict[str, Any]],
    sector_factor_rows: list[dict[str, Any]],
    fundamental_factor_rows: list[dict[str, Any]],
    technical_factor_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    capital_index = {
        (row["dt"], row["stock_code"]): row for row in capital_factor_rows
    }
    sector_index = {
        (row["dt"], row["sector"]): row for row in sector_factor_rows
    }
    fundamental_index = {
        row["stock_code"]: row for row in fundamental_factor_rows
    }
    technical_index = {
        (row["dt"], row["stock_code"]): row for row in technical_factor_rows
    }

    rows: list[dict[str, Any]] = []
    for row in stock_with_sector_rows:
        capital = capital_index[(row["dt"], row["stock_code"])]
        sector = sector_index[(row["dt"], row["sector"])]
        fundamental = fundamental_index[row["stock_code"]]
        technical = technical_index[(row["dt"], row["stock_code"])]
        total_score = (
            0.35 * float(capital["capital_score"])
            + 0.30 * float(sector["sector_score"])
            + 0.20 * float(fundamental["fundamental_score"])
            + 0.15 * float(technical["technical_score"])
        )
        rows.append(
            {
                "dt": row["dt"],
                "stock_code": row["stock_code"],
                "stock_name": row["stock_name"],
                "sector": row["sector"],
                "capital_days": int(capital["capital_days"]),
                "capital_score": round(float(capital["capital_score"]), 6),
                "sector_score": round(float(sector["sector_score"]), 6),
                "fundamental_score": round(float(fundamental["fundamental_score"]), 6),
                "technical_score": round(float(technical["technical_score"]), 6),
                "score": round(total_score, 6),
            }
        )
    rows.sort(key=lambda item: (item["dt"], item["stock_code"]))
    return rows


def compute_daily_rank(
    score_rows: list[dict[str, Any]],
    top_n: int,
) -> list[dict[str, Any]]:
    by_date = group_by(score_rows, "dt")
    ordered_dates = sorted(by_date)

    previous_top_map: dict[str, dict[str, Any]] = {}
    previous_streaks: dict[str, int] = defaultdict(int)
    rankings: list[dict[str, Any]] = []

    for dt in ordered_dates:
        current_rows = sorted(
            by_date[dt],
            key=lambda item: (
                float(item["score"]),
                float(item["capital_score"]),
                float(item["sector_score"]),
                item["stock_code"],
            ),
            reverse=True,
        )
        current_top = current_rows[:top_n]
        current_map = {row["stock_code"]: row for row in current_top}
        current_streaks: dict[str, int] = {}

        for rank, row in enumerate(current_top, start=1):
            previous_row = previous_top_map.get(row["stock_code"])
            if previous_row is not None:
                status = "KEEP"
                in_days = previous_streaks.get(row["stock_code"], 0) + 1
                rank_change = int(previous_row["rank"]) - rank
            else:
                status = "NEW"
                in_days = 1
                rank_change = None
            current_streaks[row["stock_code"]] = in_days
            rankings.append(
                {
                    "dt": dt,
                    "stock_code": row["stock_code"],
                    "stock_name": row["stock_name"],
                    "score": round(float(row["score"]), 6),
                    "rank": rank,
                    "rank_change": rank_change,
                    "in_days": in_days,
                    "capital_days": int(row["capital_days"]),
                    "sector": row["sector"],
                    "status": status,
                }
            )

        dropped_codes = set(previous_top_map) - set(current_map)
        for stock_code in sorted(dropped_codes):
            previous_row = previous_top_map[stock_code]
            rankings.append(
                {
                    "dt": dt,
                    "stock_code": previous_row["stock_code"],
                    "stock_name": previous_row["stock_name"],
                    "score": round(float(previous_row["score"]), 6),
                    "rank": None,
                    "rank_change": previous_row["rank"],
                    "in_days": 0,
                    "capital_days": int(previous_row["capital_days"]),
                    "sector": previous_row["sector"],
                    "status": "DROP",
                }
            )

        previous_top_map = {
            row["stock_code"]: {
                "stock_code": row["stock_code"],
                "stock_name": row["stock_name"],
                "score": row["score"],
                "rank": index + 1,
                "capital_days": row["capital_days"],
                "sector": row["sector"],
            }
            for index, row in enumerate(current_top)
        }
        previous_streaks = current_streaks

    rankings.sort(
        key=lambda item: (
            item["dt"],
            item["rank"] is None,
            item["rank"] if item["rank"] is not None else 9999,
            item["stock_code"],
        )
    )
    return rankings


def current_top_rows(
    daily_rank_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not daily_rank_rows:
        return []
    trade_date = max(row["dt"] for row in daily_rank_rows)
    current = [
        row for row in daily_rank_rows
        if row["dt"] == trade_date and row["status"] != "DROP"
    ]
    current.sort(key=lambda item: item["rank"])
    return current
