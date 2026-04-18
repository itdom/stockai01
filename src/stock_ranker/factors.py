from __future__ import annotations

from collections import deque
from typing import Any

from .utils import average, group_by, minmax_map


def compute_capital_factors(
    capital_rows: list[dict[str, Any]],
    price_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    price_index = {
        (row["dt"], row["stock_code"]): row for row in price_rows
    }
    grouped = group_by(capital_rows, "stock_code")

    raw_rows: list[dict[str, Any]] = []
    for stock_code, rows in grouped.items():
        rows.sort(key=lambda item: item["dt"])
        streak = 0
        inflow_window: deque[float] = deque(maxlen=5)
        turnover_window: deque[float] = deque(maxlen=5)
        for row in rows:
            net_inflow = float(row["net_inflow"])
            turnover_amount = float(
                price_index[(row["dt"], stock_code)]["turnover_amount"]
            )
            streak = streak + 1 if net_inflow > 0 else 0
            baseline = average(turnover_window, default=turnover_amount) or 1.0
            turnover_ratio = turnover_amount / baseline if baseline else 1.0
            inflow_window.append(net_inflow)
            turnover_window.append(turnover_amount)
            raw_rows.append(
                {
                    "dt": row["dt"],
                    "stock_code": stock_code,
                    "stock_name": row["stock_name"],
                    "capital_days": streak,
                    "net_inflow_5d": round(sum(inflow_window), 4),
                    "turnover_amount_ratio": round(turnover_ratio, 6),
                }
            )

    by_date = group_by(raw_rows, "dt")
    finalized: list[dict[str, Any]] = []
    for dt, rows in by_date.items():
        days_norm = minmax_map(
            {row["stock_code"]: float(row["capital_days"]) for row in rows}
        )
        inflow_norm = minmax_map(
            {row["stock_code"]: float(row["net_inflow_5d"]) for row in rows}
        )
        ratio_norm = minmax_map(
            {row["stock_code"]: float(row["turnover_amount_ratio"]) for row in rows}
        )
        for row in rows:
            stock_code = row["stock_code"]
            capital_score = (
                0.4 * days_norm[stock_code]
                + 0.4 * inflow_norm[stock_code]
                + 0.2 * ratio_norm[stock_code]
            )
            finalized.append(
                {
                    **row,
                    "capital_score": round(capital_score, 6),
                }
            )
    finalized.sort(key=lambda item: (item["dt"], item["stock_code"]))
    return finalized


def compute_sector_factors(
    sector_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_date = group_by(sector_rows, "dt")
    finalized: list[dict[str, Any]] = []
    for dt, rows in by_date.items():
        ranked = sorted(
            rows,
            key=lambda item: (
                float(item["sector_pct_chg"]),
                float(item["sector_turnover"]),
                int(item["limit_up_count"]),
            ),
            reverse=True,
        )
        total_turnover = sum(float(row["sector_turnover"]) for row in ranked) or 1.0
        turnover_share_map = {
            row["sector"]: float(row["sector_turnover"]) / total_turnover for row in ranked
        }
        turnover_share_norm = minmax_map(turnover_share_map)
        limit_up_norm = minmax_map(
            {row["sector"]: float(row["limit_up_count"]) for row in ranked}
        )
        sector_count = max(len(ranked) - 1, 1)
        for rank, row in enumerate(ranked, start=1):
            rank_score = 1.0 - ((rank - 1) / sector_count)
            sector_score = (
                0.5 * rank_score
                + 0.3 * turnover_share_norm[row["sector"]]
                + 0.2 * limit_up_norm[row["sector"]]
            )
            finalized.append(
                {
                    "dt": dt,
                    "sector": row["sector"],
                    "sector_rank": rank,
                    "turnover_share": round(turnover_share_map[row["sector"]], 6),
                    "limit_up_count": int(row["limit_up_count"]),
                    "sector_score": round(sector_score, 6),
                }
            )
    finalized.sort(key=lambda item: (item["dt"], item["sector"]))
    return finalized


def compute_fundamental_factors(
    fundamental_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    actual_values = {}
    for row in fundamental_rows:
        value = row.get("profit_yoy")
        if value is not None:
            actual_values[row["stock_code"]] = float(value)
    normalized_actual = minmax_map(actual_values, neutral=0.5)
    finalized = []
    for row in fundamental_rows:
        score = normalized_actual.get(row["stock_code"], 0.5)
        finalized.append(
            {
                "report_date": row["report_date"],
                "stock_code": row["stock_code"],
                "stock_name": row["stock_name"],
                "profit_yoy": 0.0 if row["profit_yoy"] is None else float(row["profit_yoy"]),
                "fundamental_score": round(score, 6),
            }
        )
    finalized.sort(key=lambda item: item["stock_code"])
    return finalized


def compute_technical_factors(
    price_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    grouped = group_by(price_rows, "stock_code")
    finalized: list[dict[str, Any]] = []
    for stock_code, rows in grouped.items():
        rows.sort(key=lambda item: item["dt"])
        close_window: deque[float] = deque(maxlen=20)
        high_window: deque[float] = deque(maxlen=20)
        for row in rows:
            previous_high = max(high_window) if high_window else float(row["high"])
            close_window.append(float(row["close"]))
            ma20 = average(close_window, default=float(row["close"]))
            above_ma20 = 1 if float(row["close"]) >= ma20 else 0
            breakout_prev_high = 1 if float(row["close"]) >= previous_high else 0
            technical_score = 0.6 * above_ma20 + 0.4 * breakout_prev_high
            finalized.append(
                {
                    "dt": row["dt"],
                    "stock_code": stock_code,
                    "stock_name": row["stock_name"],
                    "ma20": round(ma20, 4),
                    "prev20_high": round(previous_high, 4),
                    "above_ma20": above_ma20,
                    "breakout_prev_high": breakout_prev_high,
                    "technical_score": round(technical_score, 6),
                }
            )
            high_window.append(float(row["high"]))
    finalized.sort(key=lambda item: (item["dt"], item["stock_code"]))
    return finalized
