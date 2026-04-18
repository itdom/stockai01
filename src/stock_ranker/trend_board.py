from __future__ import annotations

import math
import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd


TABLE_NAME = "top5_recommendation_history"


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    return connection


def init_recommendation_history(db_path: Path) -> None:
    with _connect(db_path) as connection:
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
                trade_date TEXT NOT NULL,
                rank INTEGER NOT NULL,
                stock_code TEXT NOT NULL,
                stock_name TEXT NOT NULL,
                sector TEXT,
                score REAL NOT NULL,
                x_heat_score REAL NOT NULL,
                sentiment_score REAL NOT NULL,
                raw_score REAL,
                entry_state TEXT,
                topics TEXT,
                reason TEXT,
                source TEXT NOT NULL DEFAULT 'mock',
                created_at TEXT NOT NULL,
                PRIMARY KEY (trade_date, stock_code)
            )
            """
        )
        connection.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{TABLE_NAME}_date_rank ON {TABLE_NAME}(trade_date, rank)"
        )


def _parse_date(value: str | date | None) -> date:
    if isinstance(value, date):
        return value
    if value:
        return date.fromisoformat(str(value)[:10])
    return date.today()


def _business_dates(end_date: str | date | None, count: int) -> list[str]:
    current = _parse_date(end_date)
    dates: list[str] = []
    while len(dates) < count:
        if current.weekday() < 5:
            dates.append(current.isoformat())
        current -= timedelta(days=1)
    return list(reversed(dates))


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _mock_rows_for_dates(dates: list[str]) -> list[dict[str, Any]]:
    stocks = [
        ("300308.SZ", "中际旭创", "通信设备", 86, 83, 74, 0.10),
        ("603083.SH", "剑桥科技", "通信设备", 80, 78, 70, 0.55),
        ("688256.SH", "寒武纪", "半导体", 82, 85, 76, 1.00),
        ("300502.SZ", "新易盛", "通信设备", 84, 80, 72, 1.45),
        ("002463.SZ", "沪电股份", "元器件", 76, 72, 66, 1.90),
        ("688041.SH", "海光信息", "半导体", 79, 75, 69, 2.30),
        ("300476.SZ", "胜宏科技", "元器件", 73, 70, 63, 2.75),
        ("301308.SZ", "江波龙", "存储芯片", 72, 76, 65, 3.05),
        ("600118.SH", "中国卫星", "商业航天", 70, 68, 62, 3.55),
        ("002371.SZ", "北方华创", "半导体", 78, 69, 67, 4.00),
        ("300750.SZ", "宁德时代", "固态电池", 71, 66, 64, 4.40),
        ("002594.SZ", "比亚迪", "汽车整车", 69, 63, 62, 4.80),
    ]
    rows: list[dict[str, Any]] = []
    rng = random.Random(20260418)
    for day_index, trade_date in enumerate(dates):
        day_rows: list[dict[str, Any]] = []
        for code, name, sector, base_score, base_x, base_sentiment, phase in stocks:
            rotation = math.sin(day_index * 0.55 + phase) * 7.5
            x_rotation = math.sin(day_index * 0.68 + phase * 1.3) * 9.0
            fatigue = max(0, day_index - 22) * (1.2 if name in {"中际旭创", "新易盛"} else 0.15)
            late_push = max(0, day_index - 24) * (1.5 if name in {"江波龙", "中国卫星"} else 0.0)
            noise = rng.uniform(-2.2, 2.2)
            score = _clamp(base_score + rotation + late_push - fatigue + noise)
            x_heat = _clamp(base_x + x_rotation + late_push * 1.3 - fatigue * 0.8 + rng.uniform(-2, 2))
            sentiment = _clamp(base_sentiment + x_rotation * 0.45 + late_push * 0.7 - fatigue * 0.55 + rng.uniform(-2, 2))
            day_rows.append(
                {
                    "trade_date": trade_date,
                    "stock_code": code,
                    "stock_name": name,
                    "sector": sector,
                    "score": round(score, 2),
                    "x_heat_score": round(x_heat, 2),
                    "sentiment_score": round(sentiment, 2),
                    "raw_score": round(score * 2.0, 2),
                    "entry_state": "模拟推荐",
                    "topics": sector,
                    "reason": "mock 历史样本，用于验证趋势研判看板",
                    "source": "mock",
                }
            )
        day_rows.sort(key=lambda item: item["score"], reverse=True)
        for rank, row in enumerate(day_rows[:5], start=1):
            row["rank"] = rank
            row["created_at"] = datetime.now().isoformat(timespec="seconds")
            rows.append(row)
    return rows


def seed_mock_recommendation_history(db_path: Path, end_date: str | date | None, days: int = 35) -> None:
    init_recommendation_history(db_path)
    dates = _business_dates(end_date, days)
    with _connect(db_path) as connection:
        existing_dates = {
            row["trade_date"]
            for row in connection.execute(f"SELECT DISTINCT trade_date FROM {TABLE_NAME}").fetchall()
        }
        rows = [
            row for row in _mock_rows_for_dates(dates)
            if row["trade_date"] not in existing_dates
        ]
        if rows:
            pd.DataFrame(rows).to_sql(TABLE_NAME, connection, if_exists="append", index=False)


def save_daily_top5_recommendations(
    db_path: Path,
    trade_date: str | date | None,
    candidates: list[dict[str, Any]],
    *,
    source: str = "actual",
) -> None:
    if not trade_date or not candidates:
        return
    init_recommendation_history(db_path)
    rows = []
    created_at = datetime.now().isoformat(timespec="seconds")
    for rank, candidate in enumerate(candidates[:5], start=1):
        score = _num(candidate.get("score"))
        x_heat = _num(candidate.get("x_heat_score"), score * 0.75)
        sentiment = _num(candidate.get("sentiment_score"), 50.0 + score * 0.28 + x_heat * 0.18)
        rows.append(
            {
                "trade_date": str(trade_date)[:10],
                "rank": rank,
                "stock_code": str(candidate.get("stock_code") or ""),
                "stock_name": str(candidate.get("stock_name") or "-"),
                "sector": str(candidate.get("sector") or "-"),
                "score": round(score, 2),
                "x_heat_score": round(_clamp(x_heat), 2),
                "sentiment_score": round(_clamp(sentiment), 2),
                "raw_score": round(_num(candidate.get("raw_score"), score * 2), 2),
                "entry_state": str(candidate.get("entry_state") or "-"),
                "topics": str(candidate.get("topics") or "-"),
                "reason": str(candidate.get("reason") or "-"),
                "source": source,
                "created_at": created_at,
            }
        )
    with _connect(db_path) as connection:
        connection.execute(f"DELETE FROM {TABLE_NAME} WHERE trade_date = ?", (str(trade_date)[:10],))
        pd.DataFrame(rows).to_sql(TABLE_NAME, connection, if_exists="append", index=False)


def backfill_actual_top5_from_daily_rank(db_path: Path, *, lookback_days: int = 60) -> int:
    init_recommendation_history(db_path)
    created_at = datetime.now().isoformat(timespec="seconds")
    with _connect(db_path) as connection:
        dates = [
            row["dt"]
            for row in connection.execute(
                """
                SELECT DISTINCT dt
                FROM daily_rank
                WHERE rank IS NOT NULL
                ORDER BY dt DESC
                LIMIT ?
                """,
                (lookback_days,),
            ).fetchall()
        ]
        existing_actual_dates = {
            row["trade_date"]
            for row in connection.execute(
                f"""
                SELECT DISTINCT trade_date
                FROM {TABLE_NAME}
                WHERE source = 'actual'
                """
            ).fetchall()
        }
        rows: list[dict[str, Any]] = []
        for trade_date in dates:
            if trade_date in existing_actual_dates:
                continue
            connection.execute(
                f"DELETE FROM {TABLE_NAME} WHERE trade_date = ? AND source != 'actual'",
                (trade_date,),
            )
            daily_rows = connection.execute(
                """
                SELECT
                    dr.dt AS trade_date,
                    dr.rank,
                    dr.stock_code,
                    dr.stock_name,
                    dr.sector,
                    dr.score,
                    dr.status,
                    ads.capital_score,
                    ads.sector_score,
                    ads.technical_score
                FROM daily_rank dr
                LEFT JOIN ads_stock_score ads
                  ON ads.dt = dr.dt
                 AND ads.stock_code = dr.stock_code
                WHERE dr.dt = ?
                  AND dr.rank IS NOT NULL
                ORDER BY dr.rank ASC
                LIMIT 5
                """,
                (trade_date,),
            ).fetchall()
            for row in daily_rows:
                score = _clamp(_num(row["score"]) * 100)
                sector_score = _clamp(_num(row["sector_score"]) * 100)
                technical_score = _clamp(_num(row["technical_score"]) * 100)
                capital_score = _clamp(_num(row["capital_score"]) * 100)
                rows.append(
                    {
                        "trade_date": row["trade_date"],
                        "rank": int(row["rank"]),
                        "stock_code": row["stock_code"],
                        "stock_name": row["stock_name"],
                        "sector": row["sector"] or "-",
                        "score": round(score, 2),
                        "x_heat_score": round(sector_score, 2),
                        "sentiment_score": round(_clamp(45 + sector_score * 0.25 + technical_score * 0.2), 2),
                        "raw_score": round(score * 2, 2),
                        "entry_state": row["status"] or "历史回放",
                        "topics": row["sector"] or "-",
                        "reason": (
                            "由已有 daily_rank 真实交易历史回放生成；"
                            "历史 X 逐日快照不足，X热度暂用板块热度代理。"
                        ),
                        "source": "actual",
                        "created_at": created_at,
                    }
                )
        if rows:
            pd.DataFrame(rows).to_sql(TABLE_NAME, connection, if_exists="append", index=False)
        return len(rows)


def load_recommendation_history(db_path: Path) -> pd.DataFrame:
    init_recommendation_history(db_path)
    with _connect(db_path) as connection:
        frame = pd.read_sql_query(
            f"""
            SELECT *
            FROM {TABLE_NAME}
            ORDER BY trade_date ASC, rank ASC
            """,
            connection,
        )
    return frame


def _to_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return frame.where(pd.notnull(frame), None).to_dict("records")


def _rank_change_label(value: float | None) -> str:
    if value is None:
        return "-"
    if value > 0:
        return f"上升 {int(value)}"
    if value < 0:
        return f"下降 {abs(int(value))}"
    return "持平"


def _build_change_rows(today: pd.DataFrame, previous: pd.DataFrame) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    today_by_code = {row.stock_code: row for row in today.itertuples(index=False)}
    previous_by_code = {row.stock_code: row for row in previous.itertuples(index=False)}
    rows: list[dict[str, Any]] = []

    for code, current in today_by_code.items():
        before = previous_by_code.get(code)
        if before is None:
            status = "新上榜"
            status_class = "new"
            rank_delta = None
            score_delta = None
            x_delta = None
            sentiment_delta = None
            previous_rank = None
        else:
            status = "连续上榜"
            status_class = "keep"
            rank_delta = int(before.rank) - int(current.rank)
            score_delta = round(float(current.score) - float(before.score), 2)
            x_delta = round(float(current.x_heat_score) - float(before.x_heat_score), 2)
            sentiment_delta = round(float(current.sentiment_score) - float(before.sentiment_score), 2)
            previous_rank = int(before.rank)
        rows.append(
            {
                "stock_code": current.stock_code,
                "stock_name": current.stock_name,
                "sector": current.sector,
                "status": status,
                "status_class": status_class,
                "rank": int(current.rank),
                "previous_rank": previous_rank,
                "rank_delta": rank_delta,
                "rank_change_label": _rank_change_label(rank_delta),
                "score": round(float(current.score), 2),
                "previous_score": round(float(before.score), 2) if before is not None else None,
                "score_delta": score_delta,
                "x_delta": x_delta,
                "sentiment_delta": sentiment_delta,
            }
        )

    for code, before in previous_by_code.items():
        if code in today_by_code:
            continue
        rows.append(
            {
                "stock_code": before.stock_code,
                "stock_name": before.stock_name,
                "sector": before.sector,
                "status": "掉榜",
                "status_class": "drop",
                "rank": None,
                "previous_rank": int(before.rank),
                "rank_delta": None,
                "rank_change_label": "-",
                "score": None,
                "previous_score": round(float(before.score), 2),
                "score_delta": None,
                "x_delta": None,
                "sentiment_delta": None,
            }
        )

    rows.sort(key=lambda item: (item["rank"] is None, item["rank"] or item["previous_rank"] or 99))
    new_count = sum(1 for item in rows if item["status"] == "新上榜")
    dropped_count = sum(1 for item in rows if item["status"] == "掉榜")
    kept_count = sum(1 for item in rows if item["status"] == "连续上榜")
    deltas = [float(item["score_delta"]) for item in rows if item["score_delta"] is not None]
    summary = {
        "new_count": new_count,
        "dropped_count": dropped_count,
        "kept_count": kept_count,
        "switch_rate": round((new_count + dropped_count) / 10 * 100, 1),
        "avg_score_delta": round(sum(deltas) / len(deltas), 2) if deltas else 0.0,
    }
    return rows, summary


def _date_window(dates: list[str], size: int) -> list[str]:
    return dates[-min(size, len(dates)):]


def _consecutive_selected_days(frame: pd.DataFrame, dates: list[str], stock_code: str) -> int:
    selected_dates = set(frame.loc[frame["stock_code"] == stock_code, "trade_date"].tolist())
    count = 0
    for trade_date in reversed(dates):
        if trade_date not in selected_dates:
            break
        count += 1
    return count


def _metric_for_window(frame: pd.DataFrame, dates: list[str], stock_code: str, size: int) -> dict[str, Any]:
    window_dates = _date_window(dates, size)
    rows = frame[(frame["stock_code"] == stock_code) & (frame["trade_date"].isin(window_dates))].copy()
    rows = rows.sort_values("trade_date")
    if rows.empty:
        return {
            "selected_count": 0,
            "avg_rank": None,
            "avg_score": 0.0,
            "score_trend": 0.0,
            "x_trend": 0.0,
            "sentiment_trend": 0.0,
        }
    return {
        "selected_count": int(len(rows)),
        "avg_rank": round(float(rows["rank"].mean()), 2),
        "avg_score": round(float(rows["score"].mean()), 2),
        "score_trend": round(float(rows["score"].iloc[-1] - rows["score"].iloc[0]), 2),
        "x_trend": round(float(rows["x_heat_score"].iloc[-1] - rows["x_heat_score"].iloc[0]), 2),
        "sentiment_trend": round(float(rows["sentiment_score"].iloc[-1] - rows["sentiment_score"].iloc[0]), 2),
    }


def _tag_stock(
    *,
    is_new: bool,
    is_dropped: bool,
    consecutive_days: int,
    latest_score: float,
    latest_x: float,
    latest_sentiment: float,
    metric_7: dict[str, Any],
    metric_14: dict[str, Any],
) -> tuple[str, str]:
    if is_dropped or (metric_7["score_trend"] <= -6 and metric_7["x_trend"] <= -4):
        return "热度衰退", "down"
    if latest_score >= 88 and latest_x >= 84 and latest_sentiment >= 72:
        return "高位过热", "danger"
    if consecutive_days >= 3 and (metric_14["avg_rank"] or 99) <= 2.8 and metric_14["avg_score"] >= 78:
        return "持续强势", "strong"
    if consecutive_days >= 2 and metric_7["score_trend"] >= 3 and metric_7["x_trend"] >= 2:
        return "持续升温", "up"
    if is_new:
        return "新晋热门", "new"
    return "持续强势", "strong"


def _build_stock_trends(frame: pd.DataFrame, dates: list[str], today: pd.DataFrame, previous: pd.DataFrame) -> list[dict[str, Any]]:
    today_codes = set(today["stock_code"].tolist())
    previous_codes = set(previous["stock_code"].tolist())
    stock_codes = set(frame["stock_code"].tolist())
    rows: list[dict[str, Any]] = []
    latest_by_code = frame.sort_values(["trade_date", "rank"]).groupby("stock_code").tail(1)
    latest_lookup = {row.stock_code: row for row in latest_by_code.itertuples(index=False)}

    for code in stock_codes:
        latest = latest_lookup[code]
        metric_7 = _metric_for_window(frame, dates, code, 7)
        metric_14 = _metric_for_window(frame, dates, code, 14)
        metric_30 = _metric_for_window(frame, dates, code, 30)
        consecutive_days = _consecutive_selected_days(frame, dates, code)
        tag, tag_class = _tag_stock(
            is_new=code in today_codes and code not in previous_codes,
            is_dropped=code in previous_codes and code not in today_codes,
            consecutive_days=consecutive_days,
            latest_score=float(latest.score),
            latest_x=float(latest.x_heat_score),
            latest_sentiment=float(latest.sentiment_score),
            metric_7=metric_7,
            metric_14=metric_14,
        )
        rows.append(
            {
                "stock_code": code,
                "stock_name": latest.stock_name,
                "sector": latest.sector,
                "tag": tag,
                "tag_class": tag_class,
                "latest_rank": int(latest.rank) if latest.trade_date == dates[-1] else None,
                "latest_score": round(float(latest.score), 2),
                "consecutive_days": consecutive_days,
                "selected_7": metric_7["selected_count"],
                "selected_14": metric_14["selected_count"],
                "selected_30": metric_30["selected_count"],
                "avg_rank_14": metric_14["avg_rank"],
                "score_trend_7": metric_7["score_trend"],
                "x_trend_7": metric_7["x_trend"],
                "sentiment_trend_7": metric_7["sentiment_trend"],
            }
        )
    rows.sort(
        key=lambda item: (
            item["latest_rank"] is None,
            item["latest_rank"] or 99,
            -item["consecutive_days"],
            -item["selected_30"],
        )
    )
    return rows


def _path_text(values: list[Any], *, signed: bool = False) -> str:
    if not values:
        return "-"
    formatted = []
    for value in values:
        if value is None:
            formatted.append("·")
        elif isinstance(value, float):
            formatted.append(f"{value:+.1f}" if signed else f"{value:.1f}")
        else:
            formatted.append(str(value))
    return " → ".join(formatted)


def _selected_count(frame: pd.DataFrame, dates: list[str], stock_code: str, size: int) -> int:
    window_dates = _date_window(dates, size)
    if not window_dates:
        return 0
    rows = frame[
        (frame["stock_code"] == stock_code)
        & (frame["trade_date"].isin(window_dates))
    ]
    return int(len(rows))


def _build_today_decision_rows(frame: pd.DataFrame, dates: list[str], today: pd.DataFrame, previous: pd.DataFrame) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    previous_codes = set(previous["stock_code"].astype(str).tolist()) if not previous.empty else set()

    for current in today.sort_values("rank").itertuples(index=False):
        code = str(current.stock_code)
        source = str(getattr(current, "source", "") or "")
        comparable_frame = frame[frame["source"] == source].copy() if "source" in frame.columns else frame.copy()
        comparable_dates = sorted(comparable_frame["trade_date"].unique().tolist())
        window_dates = _date_window(comparable_dates, 7)
        stock_rows = comparable_frame[
            (comparable_frame["stock_code"] == code)
            & (comparable_frame["trade_date"].isin(window_dates))
        ].sort_values("trade_date")
        by_date = {row.trade_date: row for row in stock_rows.itertuples(index=False)}
        stock_records = list(stock_rows.itertuples(index=False))
        previous_row = stock_records[-2] if len(stock_records) >= 2 else None
        consecutive_days = _consecutive_selected_days(comparable_frame, comparable_dates, code)
        rank_delta = int(previous_row.rank) - int(current.rank) if previous_row is not None else None
        score_delta = round(float(current.score) - float(previous_row.score), 2) if previous_row is not None else None
        x_delta = round(float(current.x_heat_score) - float(previous_row.x_heat_score), 2) if previous_row is not None else None
        real_history_days = len(comparable_dates) if source == "actual" else 0

        rank_line = [int(by_date[item].rank) if item in by_date else None for item in window_dates]
        score_line = [round(float(by_date[item].score), 1) if item in by_date else None for item in window_dates]
        x_line = [round(float(by_date[item].x_heat_score), 1) if item in by_date else None for item in window_dates]
        selected_7 = len(stock_rows)
        selected_14 = _selected_count(comparable_frame, comparable_dates, code, 14)
        selected_30 = _selected_count(comparable_frame, comparable_dates, code, 30)
        listed_yesterday = code in previous_codes

        continuity_score = 0.0
        action = "只看当日，不进延续池"
        signal_bucket = "avoid"
        signal_bucket_label = "不进池"
        if source != "actual" or real_history_days < 2:
            decision = "待确认，不判延续"
            decision_class = "wait"
            reason = "真实 Top5 历史还不足两期，无法证明不是一日游；等下一次真实运行后再判断是否延续。"
            rank_delta = None
            score_delta = None
            x_delta = None
        else:
            continuity_score += min(25.0, selected_7 * 5.0)
            continuity_score += min(25.0, consecutive_days * 8.0)
            continuity_score += max(0.0, (6 - int(current.rank)) * 3.0)
            continuity_score += max(-18.0, min(18.0, (score_delta or 0) * 1.8))
            continuity_score += max(-12.0, min(12.0, (x_delta or 0) * 1.2))
            if rank_delta is not None and rank_delta > 0:
                continuity_score += min(8.0, rank_delta * 2.0)
            elif rank_delta is not None and rank_delta < 0:
                continuity_score += max(-8.0, rank_delta * 2.0)
            continuity_score = round(max(0.0, min(100.0, continuity_score)), 2)

            score_weak = score_delta is not None and score_delta <= -4
            x_weak = x_delta is not None and x_delta <= -4
            rank_weak = rank_delta is not None and rank_delta <= -2
            is_overheated = (
                float(current.score) >= 88
                and float(current.x_heat_score) >= 84
                and consecutive_days >= 2
            )
            is_pool = (
                consecutive_days >= 3
                and continuity_score >= 72
                and not score_weak
                and not x_weak
            )
            is_confirmed = (
                consecutive_days >= 2
                and continuity_score >= 58
                and not score_weak
                and not x_weak
            )
            is_recurrent = (
                selected_7 >= 3
                and continuity_score >= 58
                and not score_weak
                and not x_weak
            )

            if is_overheated:
                decision = "高位过热"
                decision_class = "danger"
                action = "不追高，只看回踩承接"
                signal_bucket = "risk"
                signal_bucket_label = "风险"
                reason = "分数和 X 热度都处在高位，延续可能有，但更容易出现冲高回落；只看回踩后是否还能承接。"
            elif is_pool:
                decision = "连续关注池"
                decision_class = "strong"
                action = "列入，只等盘中买点"
                signal_bucket = "pool"
                signal_bucket_label = "入池"
                reason = "至少连续 3 期在 Top5 内，且评分和 X 热度没有明显走坏，优先当作可能有延续性的票。"
            elif is_confirmed:
                decision = "延续确认"
                decision_class = "up"
                action = "次日优先复核"
                signal_bucket = "confirm"
                signal_bucket_label = "确认"
                reason = "至少连续两期进入 Top5，且排名、综合分、X 热度没有明显同步转弱。"
            elif is_recurrent:
                decision = "反复活跃"
                decision_class = "flat"
                action = "放入复核名单"
                signal_bucket = "confirm"
                signal_bucket_label = "复核"
                reason = "近 7 期多次入选，但连续性还不够强；需要看下一期能否重新连上。"
            elif (score_weak and x_weak) or (rank_weak and score_weak):
                decision = "热度衰退"
                decision_class = "down"
                action = "不追，等重新转强"
                signal_bucket = "avoid"
                signal_bucket_label = "回避"
                reason = "综合分、X 热度或排名开始同步走弱，即使仍在 Top5 内也先防掉榜。"
            elif not listed_yesterday or consecutive_days <= 1:
                decision = "新上榜观察"
                decision_class = "new"
                action = "不直接买，等第二次上榜"
                signal_bucket = "observe"
                signal_bucket_label = "观察"
                reason = "首次或断档后重新出现，还不能证明延续性；第二次仍在榜才升级判断。"
            else:
                decision = "延续不足"
                decision_class = "flat"
                action = "只观察，不进池"
                signal_bucket = "observe"
                signal_bucket_label = "观察"
                reason = "有历史入选记录，但连续天数、评分或 X 热度还没有形成足够强的延续证据。"

        rows.append(
            {
                "stock_code": code,
                "stock_name": current.stock_name,
                "sector": current.sector,
                "rank": int(current.rank),
                "score": round(float(current.score), 2),
                "x_heat_score": round(float(current.x_heat_score), 2),
                "consecutive_days": consecutive_days,
                "selected_7": selected_7,
                "selected_14": selected_14,
                "selected_30": selected_30,
                "rank_delta": rank_delta,
                "score_delta": score_delta,
                "x_delta": x_delta,
                "continuity_score": continuity_score,
                "rank_line": _path_text(rank_line),
                "score_line": _path_text(score_line),
                "x_line": _path_text(x_line),
                "decision": decision,
                "decision_class": decision_class,
                "action": action,
                "reason": reason,
                "signal_bucket": signal_bucket,
                "signal_bucket_label": signal_bucket_label,
            }
        )
    return rows


def _build_one_day_risk_rows(frame: pd.DataFrame, dates: list[str], today: pd.DataFrame, previous: pd.DataFrame) -> list[dict[str, Any]]:
    if previous.empty:
        return []
    today_codes = set(today["stock_code"].astype(str).tolist())
    previous_date = str(previous.iloc[0]["trade_date"])
    previous_index = dates.index(previous_date) if previous_date in dates else len(dates) - 1
    previous_dates = dates[: previous_index + 1]
    rows: list[dict[str, Any]] = []
    for before in previous.sort_values("rank").itertuples(index=False):
        code = str(before.stock_code)
        if code in today_codes:
            continue
        selected_7 = _selected_count(frame, previous_dates, code, 7)
        selected_14 = _selected_count(frame, previous_dates, code, 14)
        risk = "一日游过滤" if selected_7 <= 1 else "掉榜降权"
        action = "剔出连续关注池" if selected_7 <= 1 else "降权观察，等重新进榜"
        reason = (
            "上一期刚进 Top5，本期直接掉榜，说明延续性没有被确认。"
            if selected_7 <= 1
            else "近期有过多次入选，但本期掉出 Top5，先从强延续名单降权。"
        )
        rows.append(
            {
                "stock_code": code,
                "stock_name": before.stock_name,
                "sector": before.sector,
                "previous_rank": int(before.rank),
                "previous_score": round(float(before.score), 2),
                "selected_7": selected_7,
                "selected_14": selected_14,
                "risk": risk,
                "risk_class": "danger" if selected_7 <= 1 else "down",
                "action": action,
                "reason": reason,
            }
        )
    return rows


def _build_signal_summary(decision_rows: list[dict[str, Any]], risk_rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "pool_count": sum(1 for row in decision_rows if row["signal_bucket"] == "pool"),
        "confirm_count": sum(1 for row in decision_rows if row["signal_bucket"] == "confirm"),
        "observe_count": sum(1 for row in decision_rows if row["signal_bucket"] == "observe"),
        "avoid_count": sum(1 for row in decision_rows if row["signal_bucket"] in {"avoid", "risk"}),
        "one_day_risk_count": sum(1 for row in risk_rows if row["risk"] == "一日游过滤"),
    }


def _build_stability(frame: pd.DataFrame, dates: list[str]) -> list[dict[str, Any]]:
    rows = []
    for size in (7, 14, 30):
        window_dates = _date_window(dates, size)
        if len(window_dates) < 2:
            rows.append(
                {
                    "window": f"{size}天",
                    "stable_rate": 0.0,
                    "switch_rate": 0.0,
                    "avg_overlap": 0.0,
                    "unique_stock_count": int(frame[frame["trade_date"].isin(window_dates)]["stock_code"].nunique()),
                }
            )
            continue
        overlaps = []
        for previous_date, current_date in zip(window_dates, window_dates[1:]):
            prev_codes = set(frame.loc[frame["trade_date"] == previous_date, "stock_code"].tolist())
            curr_codes = set(frame.loc[frame["trade_date"] == current_date, "stock_code"].tolist())
            overlaps.append(len(prev_codes & curr_codes) / max(len(curr_codes), 1))
        avg_overlap = sum(overlaps) / len(overlaps)
        rows.append(
            {
                "window": f"{size}天",
                "stable_rate": round(avg_overlap * 100, 1),
                "switch_rate": round((1 - avg_overlap) * 100, 1),
                "avg_overlap": round(avg_overlap * 5, 2),
                "unique_stock_count": int(frame[frame["trade_date"].isin(window_dates)]["stock_code"].nunique()),
            }
        )
    return rows


def _build_stock_chart(frame: pd.DataFrame, dates: list[str], stock_code: str) -> dict[str, Any]:
    window_dates = _date_window(dates, 30)
    rows = frame[(frame["stock_code"] == stock_code) & (frame["trade_date"].isin(window_dates))].copy()
    rows = rows.sort_values("trade_date")
    if rows.empty:
        return {"labels": [], "score": [], "x_heat": [], "sentiment": []}
    return {
        "labels": rows["trade_date"].tolist(),
        "score": [round(float(value), 2) for value in rows["score"].tolist()],
        "x_heat": [round(float(value), 2) for value in rows["x_heat_score"].tolist()],
        "sentiment": [round(float(value), 2) for value in rows["sentiment_score"].tolist()],
    }


def _build_history_trend_chart(frame: pd.DataFrame, dates: list[str]) -> dict[str, Any]:
    window_dates = _date_window(dates, 30)
    rows = frame[frame["trade_date"].isin(window_dates)].copy()
    rows = rows.sort_values(["trade_date", "rank"])
    if rows.empty:
        return {
            "labels": [],
            "avg_score": [],
            "avg_x_heat": [],
            "avg_sentiment": [],
            "switch_rate": [],
            "new_count": [],
        }

    labels: list[str] = []
    avg_score: list[float] = []
    avg_x_heat: list[float] = []
    avg_sentiment: list[float] = []
    switch_rate: list[float] = []
    new_count: list[int] = []
    previous_codes: set[str] | None = None

    for trade_date, group in rows.groupby("trade_date", sort=True):
        current_codes = set(group["stock_code"].tolist())
        overlap = len(current_codes & previous_codes) if previous_codes is not None else len(current_codes)
        switched = max(len(current_codes) - overlap, 0)
        labels.append(str(trade_date))
        avg_score.append(round(float(group["score"].mean()), 2))
        avg_x_heat.append(round(float(group["x_heat_score"].mean()), 2))
        avg_sentiment.append(round(float(group["sentiment_score"].mean()), 2))
        switch_rate.append(round(switched / max(len(current_codes), 1) * 100, 1))
        new_count.append(switched)
        previous_codes = current_codes

    return {
        "labels": labels,
        "avg_score": avg_score,
        "avg_x_heat": avg_x_heat,
        "avg_sentiment": avg_sentiment,
        "switch_rate": switch_rate,
        "new_count": new_count,
    }


def build_trend_dashboard(
    db_path: Path,
    *,
    trade_date: str | date | None = None,
    today_candidates: list[dict[str, Any]] | None = None,
    seed_mock: bool = True,
) -> dict[str, Any]:
    if seed_mock:
        seed_mock_recommendation_history(db_path, trade_date, days=35)
    backfill_actual_top5_from_daily_rank(db_path, lookback_days=60)
    if trade_date and today_candidates:
        save_daily_top5_recommendations(db_path, trade_date, today_candidates, source="actual")

    frame = load_recommendation_history(db_path)
    if not frame.empty and "source" in frame.columns and (frame["source"] == "actual").any():
        frame = frame[frame["source"] == "actual"].copy()
    if frame.empty:
        return {
            "trade_date": None,
            "previous_trade_date": None,
            "today_rows": [],
            "change_rows": [],
            "change_summary": {},
            "today_decision_rows": [],
            "continuation_pool_rows": [],
            "one_day_risk_rows": [],
            "signal_summary": {},
            "stock_trends": [],
            "history_rows": [],
            "stability": [],
            "selected_stock": None,
            "stock_chart": {"labels": [], "score": [], "x_heat": [], "sentiment": []},
            "history_trend_chart": {
                "labels": [],
                "avg_score": [],
                "avg_x_heat": [],
                "avg_sentiment": [],
                "switch_rate": [],
                "new_count": [],
            },
        }

    dates = sorted(frame["trade_date"].unique().tolist())
    latest_date = str(trade_date)[:10] if trade_date and str(trade_date)[:10] in dates else dates[-1]
    latest_index = dates.index(latest_date)
    today = frame[frame["trade_date"] == latest_date].sort_values("rank")
    today_source = str(today.iloc[0]["source"]) if not today.empty and "source" in today.columns else ""
    comparable_dates = sorted(
        frame.loc[
            (frame["source"] == today_source) & (frame["trade_date"] <= latest_date),
            "trade_date",
        ].unique().tolist()
    ) if today_source else dates[: latest_index + 1]
    previous_date = comparable_dates[-2] if len(comparable_dates) >= 2 else None
    previous = (
        frame[(frame["trade_date"] == previous_date) & (frame["source"] == today_source)].sort_values("rank")
        if previous_date and today_source
        else frame.iloc[0:0]
    )
    change_rows, change_summary = _build_change_rows(today, previous)
    stock_trends = _build_stock_trends(frame[frame["trade_date"] <= latest_date], dates[: latest_index + 1], today, previous)
    decision_rows = _build_today_decision_rows(frame[frame["trade_date"] <= latest_date], dates[: latest_index + 1], today, previous)
    one_day_risk_rows = _build_one_day_risk_rows(frame[frame["trade_date"] <= latest_date], dates[: latest_index + 1], today, previous)
    continuation_pool_rows = [
        row for row in decision_rows
        if row["signal_bucket"] in {"pool", "confirm"}
    ]
    selected_stock = today.iloc[0].to_dict() if not today.empty else None
    selected_code = str(selected_stock["stock_code"]) if selected_stock else ""

    return {
        "trade_date": latest_date,
        "previous_trade_date": previous_date,
        "today_rows": _to_records(today),
        "change_rows": change_rows,
        "change_summary": change_summary,
        "today_decision_rows": decision_rows,
        "continuation_pool_rows": continuation_pool_rows,
        "one_day_risk_rows": one_day_risk_rows,
        "signal_summary": _build_signal_summary(decision_rows, one_day_risk_rows),
        "stock_trends": stock_trends,
        "history_rows": _to_records(frame[frame["trade_date"] <= latest_date].sort_values(["trade_date", "rank"], ascending=[False, True]).head(120)),
        "stability": _build_stability(frame[frame["trade_date"] <= latest_date], dates[: latest_index + 1]),
        "selected_stock": selected_stock,
        "stock_chart": _build_stock_chart(frame[frame["trade_date"] <= latest_date], dates[: latest_index + 1], selected_code),
        "history_trend_chart": _build_history_trend_chart(frame[frame["trade_date"] <= latest_date], dates[: latest_index + 1]),
    }
