from __future__ import annotations

import json
import os
import sys
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from flask import Flask, abort, flash, redirect, render_template, url_for

from src.stock_ranker.config import Settings
from src.stock_ranker.early_heating import (
    SECTOR_DEFINITIONS,
    STATE_HINTS,
    STATE_LABELS,
    run_early_heating_detection,
    summarize_x_collection,
)
from src.stock_ranker.pipeline import RankingPipeline
from src.stock_ranker.startup_refresh import load_startup_refresh_status
from src.stock_ranker.trend_board import build_trend_dashboard
from src.stock_ranker.web_repository import RepositoryError, RepositoryPaths, WebRepository


def _resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent


def _runtime_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _pluck(rows: list[dict[str, object]], key: str) -> list[object]:
    return [row.get(key) for row in rows]


SECTOR_MARKET_MAP = {
    "元器件": ("元器件",),
    "PCB材料": ("元器件",),
    "光模块": ("通信设备",),
    "存储芯片": ("半导体", "元器件"),
    "算力硬件": ("通信设备",),
    "机器人": ("专用机械", "通用机械", "机械基件"),
    "商业航天": ("通信设备", "航空", "元器件"),
    "军工": ("通信设备", "航空", "元器件"),
    "固态电池": ("电气设备", "元器件"),
    "可控核聚变": ("电气设备", "专用机械"),
    "低空经济": ("航空", "运输设备", "通信设备"),
    "有色金属": ("有色金属", "小金属"),
    "化工涨价": ("化工", "化工原料"),
}

NATIVE_MARKET_CONFIRM_SECTORS = {"元器件", "有色金属", "化工涨价"}

HISTORY_LIMIT = 80
TREND_LOOKBACK = 5
ACTION_WEIGHTS = {
    "过热回避": -3,
    "观察": 0,
    "X先升温，等资金确认": 1,
    "单股驱动，待扩散": 2,
    "资金已动，X热度不足": 2,
    "重点跟踪": 4,
}
CANDIDATE_ENTRY_WEIGHTS = {
    "突破可介入": 42.0,
    "主升早期": 36.0,
    "小仓试错": 22.0,
    "强势观察": 10.0,
    "数据不足": -4.0,
    "等回踩": -12.0,
    "过热不追": -32.0,
    "不介入": -45.0,
}
CANDIDATE_STATE_WEIGHTS = {
    "EARLY_BREAKOUT": 26.0,
    "EARLY_HEATING": 20.0,
    "ROTATION_CANDIDATE": 13.0,
    "PRE_HEATING": 10.0,
    "ACTIVE_HOT": -14.0,
    "OVERHEATED": -28.0,
    "COOLING_OFF": -12.0,
}
CANDIDATE_ACTION_WEIGHTS = {
    "重点跟踪": 18.0,
    "X先升温，等资金确认": 12.0,
    "资金已动，X热度不足": 1.0,
    "观察": 0.0,
    "单股驱动，待扩散": -7.0,
    "过热回避": -26.0,
}


def _load_early_heating_payload(output_dir: Path) -> dict[str, object]:
    path = output_dir / "early_heating.json"
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
    else:
        payload = {
            "generated_at": None,
            "method": {},
            "upcoming_top10": [],
            "breakout_top10": [],
            "rotation_top10": [],
            "overheated_top10": [],
            "all_sectors": [],
        }
    payload["x_collection_summary"] = _load_x_collection_summary(output_dir, payload)
    return payload


def _load_x_collection_summary(output_dir: Path, payload: dict[str, object] | None = None) -> dict[str, object]:
    summary = dict((payload or {}).get("x_collection_summary") or {})
    raw_path = output_dir / "early_heating_raw.json"
    if raw_path.exists():
        try:
            raw = json.loads(raw_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raw = {}
        tweets = raw.get("tweets", raw) if isinstance(raw, dict) else raw
        if isinstance(tweets, list):
            raw_summary = summarize_x_collection(tweets)
            if isinstance(raw, dict) and isinstance(raw.get("summary"), dict):
                raw_summary["query_count"] = raw["summary"].get("query_count")
            summary.update({key: value for key, value in raw_summary.items() if value is not None})
    summary.setdefault("query_count", None)
    summary.setdefault("post_count", 0)
    summary.setdefault("article_count", 0)
    summary.setdefault("unique_author_count", 0)
    summary.setdefault("high_influence_author_count", 0)
    summary.setdefault("verified_author_count", 0)
    summary.setdefault("total_view_count", 0)
    summary.setdefault("total_like_count", 0)
    summary.setdefault("total_repost_count", 0)
    return summary


def _state_label(value: object) -> str:
    return STATE_LABELS.get(str(value or ""), str(value or "-"))


def _state_hint(value: object) -> str:
    return STATE_HINTS.get(str(value or ""), "样本不足，先观察。")


def _friendly_text(value: object) -> str:
    text = str(value or "")
    for state, label in STATE_LABELS.items():
        text = text.replace(state, label)
    return text


def _clamp_number(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _build_today_bullish_candidates(
    market_regime: dict[str, object] | None,
    top_rankings: list[dict[str, object]],
    combined_recommendations: list[dict[str, object]],
    early_payload: dict[str, object],
    limit: int = 5,
) -> list[dict[str, object]]:
    if not top_rankings:
        return []

    recommendation_by_sector = {
        str(row.get("sector")): row
        for row in combined_recommendations
        if row.get("sector")
    }
    topic_rows = [
        row for row in early_payload.get("all_sectors", []) or []
        if isinstance(row, dict) and row.get("sector")
    ]
    market_score = _as_float((market_regime or {}).get("score"))
    can_trade = bool((market_regime or {}).get("can_trade"))
    scored: list[dict[str, object]] = []

    for row in top_rankings:
        rank = _as_int(row.get("rank")) or 99
        stock_score = _as_float(row.get("score"))
        capital_score = _as_float(row.get("capital_score"))
        technical_score = _as_float(row.get("technical_score"))
        rank_change = _as_int(row.get("rank_change"))
        capital_days = _as_int(row.get("capital_days"))
        in_days = _as_int(row.get("in_days"))
        entry_state = str(row.get("entry_state") or "")
        entry_class = str(row.get("entry_class") or "")
        dist_ma20 = _as_float(row.get("dist_ma20"))
        ret20 = _as_float(row.get("ret20"))
        vol_ratio = _as_float(row.get("vol_ratio"))

        score = 0.0
        score += max(0, 24 - rank) * 1.25
        score += stock_score * 32.0
        score += capital_score * 7.0
        score += technical_score * 10.0
        score += CANDIDATE_ENTRY_WEIGHTS.get(entry_state, 0.0)
        score += min(max(rank_change, 0), 8) * 1.6
        score += min(capital_days, 5) * 1.8
        if 1 <= in_days <= 5:
            score += 5.0
        if entry_class == "danger":
            score -= 18.0
        elif entry_class == "wait":
            score -= 8.0
        if dist_ma20 > 15:
            score -= (dist_ma20 - 15) * 1.1
        if ret20 > 45:
            score -= (ret20 - 45) * 0.7
        if vol_ratio > 4:
            score -= (vol_ratio - 4) * 6.0
        score += (market_score - 50.0) * 0.18
        if not can_trade:
            score -= 20.0

        matched_topics: list[str] = []
        topic_reasons: list[str] = []
        max_x_heat = 0.0
        max_overheat = 0.0
        sentiment_adjustment = 0.0
        for topic_row in topic_rows:
            sector_name = str(topic_row.get("sector") or "")
            aliases = _stock_aliases_for(sector_name, topic_row)
            recommendation = recommendation_by_sector.get(sector_name, {})
            best_stocks = str(recommendation.get("best_stocks") or "")
            is_direct_match = _matches_topic_stock(row, aliases)
            is_best_stock = str(row.get("stock_name") or "") in best_stocks
            if not is_direct_match and not is_best_stock:
                continue

            state = str(topic_row.get("state") or "")
            action = str(recommendation.get("action") or "")
            combined_score = _as_float(recommendation.get("combined_score"))
            early_score = _as_float(topic_row.get("early_heating_score"))
            overheat = _as_float(topic_row.get("overheat_penalty"))
            max_x_heat = max(max_x_heat, early_score)
            max_overheat = max(max_overheat, overheat)
            sentiment_adjustment += CANDIDATE_STATE_WEIGHTS.get(state, 0.0) * 0.22
            sentiment_adjustment += CANDIDATE_ACTION_WEIGHTS.get(action, 0.0) * 0.35
            topic_bonus = (
                CANDIDATE_STATE_WEIGHTS.get(state, 0.0)
                + CANDIDATE_ACTION_WEIGHTS.get(action, 0.0)
                + combined_score * 0.18
                + early_score * 0.18
                - overheat * 0.32
                + (4.0 if is_best_stock else 0.0)
            )
            score += topic_bonus
            matched_topics.append(f"{sector_name}（{_state_label(state)}）")
            if action:
                topic_reasons.append(action)

        reasons = [
            f"强势样本第 {rank} 名",
            f"买点状态：{entry_state or '观察'}",
        ]
        if rank_change > 0:
            reasons.append(f"排名上升 {rank_change} 位")
        if capital_days:
            reasons.append(f"资金连续性 {capital_days} 天")
        if matched_topics:
            reasons.append("命中升温题材：" + "、".join(matched_topics[:2]))
        if topic_reasons:
            reasons.append("题材动作：" + "、".join(dict.fromkeys(topic_reasons[:2])))
        if not can_trade:
            reasons.append("大环境不强，只能按更小仓位观察")

        scored.append(
            {
                "stock_code": row.get("stock_code"),
                "stock_name": row.get("stock_name"),
                "sector": row.get("sector"),
                "rank": rank,
                "score": round(_clamp_number(score / 2.0), 2),
                "raw_score": round(score, 2),
                "x_heat_score": round(_clamp_number(max_x_heat), 2),
                "sentiment_score": round(
                    _clamp_number(
                        50.0
                        + max_x_heat * 0.32
                        + sentiment_adjustment
                        - max_overheat * 0.18
                    ),
                    2,
                ),
                "entry_state": entry_state or "观察",
                "entry_class": entry_class or "neutral",
                "risk_label": row.get("risk_label") or "观察",
                "latest_close": row.get("latest_close"),
                "dist_ma20": row.get("dist_ma20"),
                "ret20": row.get("ret20"),
                "vol_ratio": row.get("vol_ratio"),
                "topics": "、".join(matched_topics[:3]) or "-",
                "reason": "；".join(reasons),
            }
        )

    scored.sort(key=lambda item: float(item["raw_score"]), reverse=True)
    return scored[:limit]


def _attach_today_bullish_candidate(
    market_regime: dict[str, object] | None,
    top_rankings: list[dict[str, object]],
    combined_recommendations: list[dict[str, object]],
    early_payload: dict[str, object],
) -> dict[str, object] | None:
    if not market_regime:
        return market_regime
    candidates = _build_today_bullish_candidates(
        market_regime,
        top_rankings,
        combined_recommendations,
        early_payload,
    )
    market_regime["bullish_candidates"] = candidates
    market_regime["bullish_candidate"] = candidates[0] if candidates else None
    return market_regime


def _stock_code_key(value: object) -> str:
    return str(value or "").split(".")[0].strip().lower()


def _stock_aliases_for(sector_name: str, sector_row: dict[str, object]) -> set[str]:
    definition = {sector.name: sector for sector in SECTOR_DEFINITIONS}.get(sector_name)
    aliases = set(definition.tickers if definition else ())
    aliases.update(str(item) for item in sector_row.get("top_tickers", []) or [])
    return {alias.strip() for alias in aliases if str(alias).strip()}


def _matches_topic_stock(stock: dict[str, object], aliases: set[str]) -> bool:
    code = _stock_code_key(stock.get("stock_code"))
    name = str(stock.get("stock_name") or "").strip()
    code_aliases = {_stock_code_key(alias) for alias in aliases if _stock_code_key(alias).isdigit()}
    name_aliases = {alias for alias in aliases if not _stock_code_key(alias).isdigit()}
    return code in code_aliases or name in name_aliases


def _build_combined_recommendations(
    payload: dict[str, object],
    sector_stats: list[dict[str, object]],
    top_rankings: list[dict[str, object]],
) -> list[dict[str, object]]:
    market_by_sector = {str(row["sector"]): row for row in sector_stats}
    max_top_score = max((float(row["score"]) for row in top_rankings), default=1.0)
    prepared_sectors = []
    stock_sector_counts: dict[str, int] = {}
    for sector_row in payload.get("all_sectors", []) or []:
        sector_name = str(sector_row["sector"])
        aliases = _stock_aliases_for(sector_name, sector_row)
        mapped_names = SECTOR_MARKET_MAP.get(sector_name, (sector_name,))
        direct_matches = [
            stock for stock in top_rankings
            if _matches_topic_stock(stock, aliases)
            or (
                sector_name in NATIVE_MARKET_CONFIRM_SECTORS
                and str(stock.get("sector")) in mapped_names
            )
        ]
        for stock in direct_matches:
            stock_key = _stock_code_key(stock.get("stock_code"))
            stock_sector_counts[stock_key] = stock_sector_counts.get(stock_key, 0) + 1
        prepared_sectors.append((sector_row, sector_name, mapped_names, direct_matches))

    rows = []
    for sector_row, sector_name, mapped_names, direct_matches in prepared_sectors:
        industry_matches = [market_by_sector[name] for name in mapped_names if name in market_by_sector]
        direct_count = len(direct_matches)
        direct_avg = (
            sum(float(stock["score"]) for stock in direct_matches) / direct_count
            if direct_count else 0.0
        )
        direct_count_score = min(100.0, direct_count * 38.0)
        direct_strength_score = min(100.0, 100.0 * direct_avg / max(max_top_score, 0.000001))
        direct_score = (
            0.62 * direct_count_score + 0.38 * direct_strength_score
            if direct_matches else 0.0
        )

        industry_count = sum(int(row["stock_count"]) for row in industry_matches)
        industry_avg = (
            sum(float(row["avg_score"]) * int(row["stock_count"]) for row in industry_matches) / industry_count
            if industry_count else 0.0
        )
        industry_strength = min(100.0, 100.0 * industry_avg / max(max_top_score, 0.000001))
        industry_weak_score = min(25.0, industry_strength * 0.25) if industry_matches else 0.0
        market_score = min(100.0, direct_score + (industry_weak_score * 0.35 if direct_matches else industry_weak_score))

        direct_stock_keys = [_stock_code_key(stock.get("stock_code")) for stock in direct_matches]
        max_reuse_count = max((stock_sector_counts.get(key, 0) for key in direct_stock_keys), default=0)
        has_sector_spread = bool(sector_row.get("has_sector_spread"))
        ticker_count = int(sector_row.get("ticker_count") or 0)
        single_stock_penalty = 0.0
        if direct_count == 1:
            if max_reuse_count > 1:
                single_stock_penalty += 14.0
            if not has_sector_spread and ticker_count < 2:
                single_stock_penalty += 10.0
        market_score = max(0.0, market_score - single_stock_penalty)

        best_stocks = [
            str(stock["stock_name"])
            for stock in sorted(direct_matches, key=lambda item: float(item["score"]), reverse=True)
        ][:5]
        x_score = float(sector_row.get("early_heating_score") or 0.0)
        rotation_score = float(sector_row.get("rotation_score") or 0.0)
        overheat = float(sector_row.get("overheat_penalty") or 0.0)
        combined_score = max(
            0.0,
            0.70 * x_score
            + 0.20 * market_score
            + 0.10 * rotation_score
            - 0.35 * overheat
            - 0.20 * single_stock_penalty,
        )
        state = str(sector_row.get("state") or "")
        if state in {"OVERHEATED", "ACTIVE_HOT"} or overheat >= 60:
            action = "过热回避"
        elif direct_count == 1 and single_stock_penalty >= 20:
            action = "单股驱动，待扩散"
        elif combined_score >= 65 and direct_count >= 1:
            action = "重点跟踪"
        elif x_score >= 45 and direct_count == 0:
            action = "X先升温，等资金确认"
        elif market_score >= 45 and x_score < 35:
            action = "资金已动，X热度不足"
        else:
            action = "观察"
        evidence_text = (
            f"直接成分股命中 {direct_count} 只"
            if direct_count
            else f"未命中题材成分股，仅有行业弱确认 {industry_weak_score:.1f}"
        )
        if single_stock_penalty:
            evidence_text += f"，单股/跨题材惩罚 {single_stock_penalty:.1f}"
        rows.append(
            {
                "sector": sector_name,
                "state": state,
                "combined_score": round(combined_score, 2),
                "early_heating_score": round(x_score, 2),
                "market_score": round(market_score, 2),
                "rotation_score": round(rotation_score, 2),
                "overheat_penalty": round(overheat, 2),
                "strong_sample_count": direct_count,
                "market_sectors": ", ".join(str(row["sector"]) for row in industry_matches) or "-",
                "best_stocks": ", ".join(best_stocks) or "-",
                "action": action,
                "explanation": (
                    f"X阶段 {_state_label(state)}，热度分 {x_score:.1f}；"
                    f"{evidence_text}，资金/强势确认分 {market_score:.1f}；"
                    f"过热惩罚 {overheat:.1f}。"
                ),
            }
        )
    rows.sort(key=lambda item: float(item["combined_score"]), reverse=True)
    return rows


def _snapshot_key(generated_at: object, trade_date: object) -> str:
    return f"{trade_date or '-'}|{generated_at or date.today().isoformat()}"


def _history_path(output_dir: Path) -> Path:
    return output_dir / "early_heating_recommendation_history.json"


def _load_recommendation_history(output_dir: Path) -> dict[str, object]:
    path = _history_path(output_dir)
    if not path.exists():
        return {"snapshots": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"snapshots": []}
    if not isinstance(payload, dict) or not isinstance(payload.get("snapshots"), list):
        return {"snapshots": []}
    return payload


def _split_stock_names(value: object) -> list[str]:
    text = str(value or "").strip()
    if not text or text == "-":
        return []
    return [item.strip() for item in text.split(",") if item.strip() and item.strip() != "-"]


def _build_heating_stock_history(
    current_rows: list[dict[str, object]],
    history: dict[str, object],
    top_rankings: list[dict[str, object]],
    *,
    limit: int = 30,
) -> list[dict[str, object]]:
    stock_lookup = {str(row.get("stock_name") or ""): row for row in top_rankings}
    historical: dict[str, list[dict[str, object]]] = {}
    for snapshot in history.get("snapshots", []) or []:
        if not isinstance(snapshot, dict):
            continue
        snapshot_date = snapshot.get("trade_date") or snapshot.get("generated_at") or snapshot.get("archived_at")
        for sector_row in snapshot.get("sectors", []) or []:
            if not isinstance(sector_row, dict):
                continue
            for stock_name in _split_stock_names(sector_row.get("best_stocks")):
                historical.setdefault(stock_name, []).append(
                    {
                        "date": snapshot_date,
                        "sector": sector_row.get("sector"),
                        "action": sector_row.get("action"),
                        "state": sector_row.get("state"),
                        "combined_score": _as_float(sector_row.get("combined_score")),
                        "early_heating_score": _as_float(sector_row.get("early_heating_score")),
                        "market_score": _as_float(sector_row.get("market_score")),
                        "rank": _as_int(sector_row.get("rank")),
                    }
                )

    current_by_stock: dict[str, dict[str, object]] = {}
    for sector_row in current_rows:
        stock_names = _split_stock_names(sector_row.get("best_stocks"))
        for stock_name in stock_names:
            item = current_by_stock.setdefault(
                stock_name,
                {
                    "stock_name": stock_name,
                    "stock_code": stock_lookup.get(stock_name, {}).get("stock_code"),
                    "current_sectors": [],
                    "current_actions": [],
                    "current_states": [],
                    "current_score": 0.0,
                    "x_score": 0.0,
                    "market_score": 0.0,
                    "overheat_penalty": 0.0,
                    "strong_sample_rank": stock_lookup.get(stock_name, {}).get("rank"),
                    "entry_state": stock_lookup.get(stock_name, {}).get("entry_state") or "-",
                    "entry_class": stock_lookup.get(stock_name, {}).get("entry_class") or "neutral",
                },
            )
            item["current_sectors"].append(str(sector_row.get("sector") or "-"))
            item["current_actions"].append(str(sector_row.get("action") or "-"))
            item["current_states"].append(_state_label(sector_row.get("state")))
            item["current_score"] = max(_as_float(item.get("current_score")), _as_float(sector_row.get("combined_score")))
            item["x_score"] = max(_as_float(item.get("x_score")), _as_float(sector_row.get("early_heating_score")))
            item["market_score"] = max(_as_float(item.get("market_score")), _as_float(sector_row.get("market_score")))
            item["overheat_penalty"] = max(_as_float(item.get("overheat_penalty")), _as_float(sector_row.get("overheat_penalty")))

    if not current_by_stock:
        latest_seen: dict[str, dict[str, object]] = {}
        for stock_name, records in historical.items():
            if not records:
                continue
            latest = records[-1]
            latest_seen[stock_name] = {
                "stock_name": stock_name,
                "stock_code": stock_lookup.get(stock_name, {}).get("stock_code"),
                "current_sectors": [str(latest.get("sector") or "-")],
                "current_actions": [str(latest.get("action") or "-")],
                "current_states": [_state_label(latest.get("state"))],
                "current_score": _as_float(latest.get("combined_score")),
                "x_score": _as_float(latest.get("early_heating_score")),
                "market_score": _as_float(latest.get("market_score")),
                "overheat_penalty": 0.0,
                "strong_sample_rank": stock_lookup.get(stock_name, {}).get("rank"),
                "entry_state": stock_lookup.get(stock_name, {}).get("entry_state") or "-",
                "entry_class": stock_lookup.get(stock_name, {}).get("entry_class") or "neutral",
            }
        current_by_stock = latest_seen

    rows = []
    for stock_name, item in current_by_stock.items():
        records = historical.get(stock_name, [])
        previous_score = _as_float(records[-1].get("combined_score")) if records else 0.0
        current_score = _as_float(item.get("current_score"))
        delta = current_score - previous_score if records else current_score
        avg_score = (
            sum(_as_float(record.get("combined_score")) for record in records) / len(records)
            if records else 0.0
        )
        first_seen = records[0].get("date") if records else "NEW"
        last_seen = records[-1].get("date") if records else "NEW"
        if not records:
            trend_label = "新进入"
            trend_class = "up"
        elif delta >= 8:
            trend_label = "明显增强"
            trend_class = "up"
        elif delta >= 2:
            trend_label = "继续升温"
            trend_class = "up"
        elif delta <= -8:
            trend_label = "明显降温"
            trend_class = "down"
        elif delta <= -2:
            trend_label = "小幅回落"
            trend_class = "down"
        else:
            trend_label = "基本持平"
            trend_class = "flat"

        sectors = list(dict.fromkeys(item.get("current_sectors", [])))
        actions = list(dict.fromkeys(item.get("current_actions", [])))
        states = list(dict.fromkeys(item.get("current_states", [])))
        reason_parts = [
            f"当前关联题材：{'、'.join(sectors[:3])}",
            f"动作：{'、'.join(actions[:2])}",
            f"阶段：{'、'.join(states[:2])}",
        ]
        if records:
            reason_parts.append(f"历史出现 {len(records)} 次，上次 {last_seen}")
        else:
            reason_parts.append("历史快照中尚未出现")

        rows.append(
            {
                **item,
                "current_sectors_text": "、".join(sectors[:3]),
                "current_actions_text": "、".join(actions[:3]),
                "current_states_text": "、".join(states[:3]),
                "current_score": round(current_score, 2),
                "previous_score": round(previous_score, 2),
                "delta_score": round(delta, 2),
                "avg_score": round(avg_score, 2),
                "x_score": round(_as_float(item.get("x_score")), 2),
                "market_score": round(_as_float(item.get("market_score")), 2),
                "overheat_penalty": round(_as_float(item.get("overheat_penalty")), 2),
                "history_seen": len(records),
                "first_seen": first_seen,
                "last_seen": last_seen,
                "trend_label": trend_label,
                "trend_class": trend_class,
                "trend_reason": "；".join(reason_parts),
            }
        )

    rows.sort(
        key=lambda item: (
            _as_float(item.get("current_score")),
            _as_float(item.get("delta_score")),
            _as_int(item.get("history_seen")),
        ),
        reverse=True,
    )
    return rows[:limit]


def _store_recommendation_snapshot(
    output_dir: Path,
    *,
    generated_at: object,
    trade_date: object,
    recommendations: list[dict[str, object]],
) -> dict[str, object]:
    history = _load_recommendation_history(output_dir)
    key = _snapshot_key(generated_at, trade_date)
    sectors = []
    for rank, row in enumerate(recommendations, start=1):
        sectors.append(
            {
                "rank": rank,
                "sector": row.get("sector"),
                "action": row.get("action"),
                "state": row.get("state"),
                "combined_score": row.get("combined_score"),
                "early_heating_score": row.get("early_heating_score"),
                "market_score": row.get("market_score"),
                "rotation_score": row.get("rotation_score"),
                "overheat_penalty": row.get("overheat_penalty"),
                "strong_sample_count": row.get("strong_sample_count"),
                "best_stocks": row.get("best_stocks"),
            }
        )
    snapshot = {
        "key": key,
        "generated_at": generated_at,
        "trade_date": trade_date,
        "archived_at": datetime.now().isoformat(timespec="seconds"),
        "sectors": sectors,
    }
    snapshots = [
        item for item in history.get("snapshots", [])
        if isinstance(item, dict) and item.get("key") != key
    ]
    snapshots.append(snapshot)
    history["snapshots"] = snapshots[-HISTORY_LIMIT:]
    output_dir.mkdir(parents=True, exist_ok=True)
    _history_path(output_dir).write_text(
        json.dumps(history, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return history


def _as_float(value: object) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _as_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _build_focus_recommendations(
    current_rows: list[dict[str, object]],
    history: dict[str, object],
    *,
    generated_at: object,
    trade_date: object,
) -> list[dict[str, object]]:
    current_key = _snapshot_key(generated_at, trade_date)
    snapshots = [
        item for item in history.get("snapshots", [])
        if isinstance(item, dict) and item.get("key") != current_key
    ][-TREND_LOOKBACK:]
    history_count = len(snapshots)
    prior_by_sector: dict[str, list[dict[str, object]]] = {}
    for snapshot in snapshots:
        for row in snapshot.get("sectors", []) or []:
            if isinstance(row, dict) and row.get("sector"):
                prior_by_sector.setdefault(str(row["sector"]), []).append(row)

    rows = []
    for rank, row in enumerate(current_rows, start=1):
        sector = str(row.get("sector") or "")
        prior_rows = prior_by_sector.get(sector, [])
        latest_prior = prior_rows[-1] if prior_rows else {}
        prior_avg_combined = (
            sum(_as_float(item.get("combined_score")) for item in prior_rows) / len(prior_rows)
            if prior_rows else 0.0
        )
        combined = _as_float(row.get("combined_score"))
        x_score = _as_float(row.get("early_heating_score"))
        market_score = _as_float(row.get("market_score"))
        overheat = _as_float(row.get("overheat_penalty"))
        previous_combined = _as_float(latest_prior.get("combined_score"))
        previous_x = _as_float(latest_prior.get("early_heating_score"))
        previous_market = _as_float(latest_prior.get("market_score"))
        previous_rank = _as_int(latest_prior.get("rank")) or None
        current_action = str(row.get("action") or "")
        previous_action = str(latest_prior.get("action") or "")
        action_upgrade = ACTION_WEIGHTS.get(current_action, 0) - ACTION_WEIGHTS.get(previous_action, 0)
        rank_improvement = (previous_rank - rank) if previous_rank else 0
        delta_vs_avg = combined - prior_avg_combined if prior_rows else 0.0
        delta_combined = combined - previous_combined if prior_rows else 0.0
        delta_x = x_score - previous_x if prior_rows else 0.0
        delta_market = market_score - previous_market if prior_rows else 0.0
        seen_count = len(prior_rows)
        is_new = not prior_rows

        if history_count:
            focus_score = (
                combined * 0.46
                + max(delta_vs_avg, -20) * 0.78
                + max(delta_x, -20) * 0.42
                + max(delta_market, -20) * 0.16
                + rank_improvement * 2.4
                + action_upgrade * 6.0
                + (8.0 if is_new and combined >= 45 else 0.0)
                + (4.0 if seen_count >= 2 and delta_combined >= 0 else 0.0)
                - overheat * 0.40
            )
        else:
            focus_score = combined * 0.82 - overheat * 0.35

        state = str(row.get("state") or "")
        if state in {"OVERHEATED", "ACTIVE_HOT"} or current_action == "过热回避":
            focus_score -= 18.0
        if current_action == "单股驱动，待扩散":
            focus_score -= 5.0
        if seen_count >= TREND_LOOKBACK and delta_combined <= 0:
            focus_score -= 6.0

        reasons = []
        if history_count == 0:
            reasons.append("历史样本不足，暂按当前综合分和过热惩罚排序")
        elif is_new:
            reasons.append("最近历史未出现，属于新进入观察池")
        else:
            reasons.append(f"综合分较上次变化 {delta_combined:+.1f}，较历史均值 {delta_vs_avg:+.1f}")
        if rank_improvement > 0:
            reasons.append(f"排名上升 {rank_improvement} 位")
        if action_upgrade > 0:
            reasons.append(f"动作从 {previous_action or '无'} 升级到 {current_action}")
        if delta_market > 0:
            reasons.append(f"资金确认增强 {delta_market:+.1f}")
        if delta_x > 0:
            reasons.append(f"X升温增强 {delta_x:+.1f}")
        if overheat >= 45:
            reasons.append(f"过热惩罚 {overheat:.1f}，降低追踪优先级")

        rows.append(
            {
                **row,
                "focus_score": round(max(0.0, min(100.0, focus_score)), 2),
                "trend_delta": round(delta_combined, 2),
                "delta_vs_avg": round(delta_vs_avg, 2),
                "x_delta": round(delta_x, 2),
                "market_delta": round(delta_market, 2),
                "rank_change": rank_improvement,
                "history_seen": seen_count,
                "is_new_focus": is_new,
                "trend_reason": "；".join(reasons),
            }
        )
    rows.sort(key=lambda item: float(item["focus_score"]), reverse=True)
    return rows[:10]


def create_app() -> Flask:
    project_root = _runtime_root()
    resource_root = _resource_root()
    settings = Settings.from_env(project_root=project_root)

    app = Flask(
        __name__,
        template_folder=str(resource_root / "templates"),
        static_folder=str(resource_root / "static"),
    )
    app.config["SECRET_KEY"] = "stock-ranker-local"
    repository = WebRepository(
        RepositoryPaths(
            db_path=settings.db_path,
            summary_path=settings.output_dir / "run_summary.json",
        )
    )

    @app.context_processor
    def inject_globals() -> dict[str, object]:
        return {
            "nav_links": [
                {"label": "趋势研判", "endpoint": "index"},
                {"label": "早期升温", "endpoint": "early_heating"},
                {"label": "板块统计", "endpoint": "sectors"},
                {"label": "运行结果", "endpoint": "runs"},
            ],
            "startup_refresh_status": load_startup_refresh_status(settings.output_dir),
        }

    @app.template_filter("state_label")
    def state_label(value: object) -> str:
        return _state_label(value)

    @app.template_filter("state_hint")
    def state_hint(value: object) -> str:
        return _state_hint(value)

    @app.template_filter("friendly_text")
    def friendly_text(value: object) -> str:
        return _friendly_text(value)

    @app.template_filter("rank_change_label")
    def rank_change_label(value: int | None) -> str:
        if value is None:
            return "NEW"
        if value > 0:
            return f"↑{value}"
        if value < 0:
            return f"↓{abs(value)}"
        return "→0"

    @app.route("/")
    def index() -> str:
        try:
            metrics = repository.get_dashboard_metrics()
            rankings = repository.get_latest_rankings(limit=settings.top_n)
            sector_stats = repository.get_sector_stats()
            market_regime = repository.get_market_regime()
        except RepositoryError as exc:
            return render_template("error.html", message=str(exc)), 500
        early_payload = _load_early_heating_payload(settings.output_dir)
        combined_recommendations = _build_combined_recommendations(
            early_payload,
            sector_stats,
            rankings,
        )
        market_regime = _attach_today_bullish_candidate(
            market_regime,
            rankings,
            combined_recommendations,
            early_payload,
        )
        trade_date = repository.get_latest_trade_date()
        trend_dashboard = build_trend_dashboard(
            settings.db_path,
            trade_date=trade_date,
            today_candidates=(market_regime or {}).get("bullish_candidates", []),
            seed_mock=True,
        )
        return render_template(
            "index.html",
            metrics=metrics,
            trend_dashboard=trend_dashboard,
            x_summary=early_payload.get("x_collection_summary", {}),
            market_regime=market_regime,
        )

    @app.route("/stock/<stock_code>")
    def stock_detail(stock_code: str) -> str:
        try:
            detail = repository.get_stock_detail(stock_code=stock_code, days=20)
        except RepositoryError as exc:
            return render_template("error.html", message=str(exc)), 500
        if detail is None:
            abort(404)
        return render_template(
            "stock_detail.html",
            detail=detail,
            stock_code=stock_code,
            score_chart={
                "labels": _pluck(detail["history"], "dt"),
                "series": _pluck(detail["history"], "score"),
            },
            rank_chart={
                "labels": _pluck(detail["history"], "dt"),
                "series": _pluck(detail["history"], "rank"),
            },
            price_chart={
                "labels": _pluck(detail["price_history"], "dt"),
                "series": _pluck(detail["price_history"], "close"),
            },
        )

    @app.route("/sectors")
    def sectors() -> str:
        try:
            sector_stats = repository.get_sector_stats()
            metrics = repository.get_dashboard_metrics()
        except RepositoryError as exc:
            return render_template("error.html", message=str(exc)), 500
        return render_template(
            "sectors.html",
            sector_stats=sector_stats,
            metrics=metrics,
            sector_chart={
                "labels": _pluck(sector_stats, "sector"),
                "series": _pluck(sector_stats, "stock_count"),
            },
        )

    @app.route("/early-heating")
    def early_heating() -> str:
        payload = _load_early_heating_payload(settings.output_dir)
        try:
            sector_stats = repository.get_sector_stats()
            top_rankings = repository.get_latest_rankings(limit=settings.top_n)
            trade_date = repository.get_latest_trade_date()
            market_regime = repository.get_market_regime()
        except RepositoryError:
            sector_stats = []
            top_rankings = []
            trade_date = None
            market_regime = None
        payload["combined_recommendations"] = _build_combined_recommendations(
            payload,
            sector_stats,
            top_rankings,
        )
        history = _store_recommendation_snapshot(
            settings.output_dir,
            generated_at=payload.get("generated_at"),
            trade_date=trade_date,
            recommendations=payload["combined_recommendations"],
        )
        payload["focus_recommendations"] = _build_focus_recommendations(
            payload["combined_recommendations"],
            history,
            generated_at=payload.get("generated_at"),
            trade_date=trade_date,
        )
        payload["history_snapshot_count"] = len(history.get("snapshots", []))
        payload["history_trade_date"] = trade_date
        market_regime = _attach_today_bullish_candidate(
            market_regime,
            top_rankings,
            payload["combined_recommendations"],
            payload,
        )
        return render_template(
            "early_heating.html",
            payload=payload,
            x_summary=payload.get("x_collection_summary", {}),
            market_regime=market_regime,
        )

    @app.route("/runs")
    def runs() -> str:
        try:
            summary = repository.get_run_summary()
        except RepositoryError as exc:
            return render_template("error.html", message=str(exc)), 500
        return render_template("runs.html", summary=summary)

    @app.post("/actions/run-early-heating")
    def run_early_heating() -> str:
        try:
            run_early_heating_detection(
                output_dir=settings.output_dir,
                api_key=os.getenv("TWITTERAPI_KEY") or os.getenv("TWITTERAPI_IO_KEY"),
                days=14,
                pages_per_query=1,
            )
        except Exception as exc:
            flash(f"X 早期升温数据刷新失败：{exc}", "error")
        else:
            flash("X 早期升温数据已刷新。", "success")
        return redirect(url_for("early_heating"))

    @app.post("/actions/run-today")
    def run_today_pipeline() -> str:
        try:
            runtime_settings = replace(
                Settings.from_env(project_root=project_root),
                end_date=date.today(),
            )
            summary = RankingPipeline(runtime_settings).run()
        except Exception as exc:
            flash(f"今日数据采集失败：{exc}", "error")
        else:
            flash(
                "已完成今日数据采集与重算。"
                f" 最新交易日 {summary['trade_date'] or '-'}，"
                f" 已将上一交易日 {summary.get('archived_trade_date') or '-'} "
                f"的强势样本和板块快照写入 dashboard_snapshot_archive，"
                f"共 {summary.get('archived_row_count', 0)} 行。",
                "success",
            )
        return redirect(url_for("runs"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
