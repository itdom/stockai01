from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class RepositoryError(RuntimeError):
    pass


@dataclass(frozen=True)
class RepositoryPaths:
    db_path: Path
    summary_path: Path


class WebRepository:
    def __init__(self, paths: RepositoryPaths) -> None:
        self.paths = paths

    def get_latest_trade_date(self) -> str | None:
        row = self._fetch_one(
            """
            SELECT MAX(dt) AS trade_date
            FROM daily_rank
            WHERE rank IS NOT NULL
            """
        )
        return row["trade_date"] if row and row["trade_date"] else None

    def get_latest_rankings(self, limit: int = 20) -> list[dict[str, Any]]:
        trade_date = self.get_latest_trade_date()
        if not trade_date:
            return []
        rows = self._fetch_all(
            """
            SELECT
                dr.dt,
                dr.rank,
                dr.stock_code,
                dr.stock_name,
                dr.score,
                dr.rank_change,
                dr.in_days,
                dr.capital_days,
                dr.sector,
                dr.status,
                ads.capital_score,
                ads.sector_score,
                ads.fundamental_score,
                ads.technical_score
            FROM daily_rank dr
            LEFT JOIN ads_stock_score ads
              ON ads.dt = dr.dt
             AND ads.stock_code = dr.stock_code
            WHERE dr.dt = ?
              AND dr.rank IS NOT NULL
            ORDER BY dr.score DESC, dr.rank ASC
            LIMIT ?
            """,
            (trade_date, limit),
        )
        for row in rows:
            row.update(self._build_entry_timing(trade_date, row["stock_code"]))
        return rows

    def _build_entry_timing(self, trade_date: str, stock_code: str) -> dict[str, Any]:
        prices = self._fetch_all(
            """
            SELECT
                dt,
                high,
                close,
                volume
            FROM dwd_stock_price
            WHERE stock_code = ?
              AND dt <= ?
            ORDER BY dt DESC
            LIMIT 130
            """,
            (stock_code, trade_date),
        )
        prices.reverse()
        if len(prices) < 60:
            return {
                "dist_ma20": None,
                "ret20": None,
                "ret60": None,
                "vol_ratio": None,
                "break60": False,
                "break_days": None,
                "entry_state": "数据不足",
                "entry_class": "neutral",
                "risk_label": "观察",
            }

        latest = prices[-1]
        closes = [float(row["close"]) for row in prices]
        highs = [float(row["high"]) for row in prices]
        volumes = [float(row["volume"]) for row in prices]
        close = closes[-1]
        ma20 = sum(closes[-20:]) / 20
        ma60 = sum(closes[-60:]) / 60
        vol_ma20 = sum(volumes[-20:]) / 20 if sum(volumes[-20:]) else 0.0
        prev60_high = max(highs[-61:-1]) if len(highs) >= 61 else max(highs[:-1])

        dist_ma20 = close / ma20 - 1 if ma20 else 0.0
        ret20 = close / closes[-21] - 1 if len(closes) >= 21 and closes[-21] else 0.0
        ret60 = close / closes[-61] - 1 if len(closes) >= 61 and closes[-61] else 0.0
        vol_ratio = volumes[-1] / vol_ma20 if vol_ma20 else 0.0
        break60 = close > prev60_high
        break_days = self._days_since_recent_breakout(prices)

        entry_state, entry_class, risk_label = self._classify_entry(
            dist_ma20=dist_ma20,
            ret20=ret20,
            vol_ratio=vol_ratio,
            break60=break60,
            break_days=break_days,
            close=close,
            ma20=ma20,
            ma60=ma60,
        )
        return {
            "latest_close": round(close, 4),
            "dist_ma20": round(dist_ma20 * 100, 2),
            "ret20": round(ret20 * 100, 2),
            "ret60": round(ret60 * 100, 2),
            "vol_ratio": round(vol_ratio, 2),
            "break60": break60,
            "break_days": break_days,
            "entry_state": entry_state,
            "entry_class": entry_class,
            "risk_label": risk_label,
        }

    @staticmethod
    def _days_since_recent_breakout(prices: list[dict[str, Any]]) -> int | None:
        breakout_indexes: list[int] = []
        for index in range(60, len(prices)):
            previous_high = max(float(row["high"]) for row in prices[index - 60:index])
            if float(prices[index]["close"]) > previous_high:
                breakout_indexes.append(index)
        if not breakout_indexes:
            return None

        latest_breakout = breakout_indexes[-1]
        for index in reversed(breakout_indexes):
            previous_breakouts = [
                item for item in breakout_indexes
                if index - 10 <= item < index
            ]
            if not previous_breakouts:
                latest_breakout = index
                break
        return len(prices) - latest_breakout

    @staticmethod
    def _classify_entry(
        *,
        dist_ma20: float,
        ret20: float,
        vol_ratio: float,
        break60: bool,
        break_days: int | None,
        close: float,
        ma20: float,
        ma60: float,
    ) -> tuple[str, str, str]:
        if dist_ma20 > 0.25 or ret20 > 0.70 or vol_ratio > 4.0:
            return ("过热不追", "danger", "高")
        if dist_ma20 > 0.15 or ret20 > 0.45:
            return ("等回踩", "wait", "中高")
        if (
            break60
            and close > ma20 > ma60
            and 1.3 <= vol_ratio <= 3.5
            and ret20 <= 0.40
            and dist_ma20 <= 0.15
        ):
            return ("突破可介入", "buy", "中")
        if (
            break_days is not None
            and break_days <= 10
            and close > ma20
            and dist_ma20 <= 0.12
            and ret20 <= 0.35
        ):
            return ("主升早期", "buy", "中")
        if close >= ma20 and dist_ma20 <= 0.10 and ret20 <= 0.25:
            return ("小仓试错", "trial", "中低")
        if close >= ma20:
            return ("强势观察", "neutral", "中")
        return ("不介入", "danger", "高")

    def get_dashboard_metrics(self) -> dict[str, Any]:
        rows = self.get_latest_rankings()
        trade_date = rows[0]["dt"] if rows else None
        sector_count = len({row["sector"] for row in rows})
        avg_score = round(sum(float(row["score"]) for row in rows) / len(rows), 4) if rows else 0.0
        strongest = rows[0] if rows else None
        return {
            "trade_date": trade_date,
            "top_count": len(rows),
            "sector_count": sector_count,
            "avg_score": avg_score,
            "strongest": strongest,
        }

    def get_market_regime(self) -> dict[str, Any]:
        trade_date = self.get_latest_trade_date()
        if not trade_date:
            return {
                "trade_date": None,
                "status": "数据不足",
                "score": 0.0,
                "position": "0%",
                "can_trade": False,
                "summary": "没有可用交易日数据，暂不判断市场环境。",
                "metrics": {},
                "supporting": [],
                "warnings": ["缺少市场数据"],
            }

        daily_rows = self._fetch_all(
            """
            WITH with_prev AS (
                SELECT
                    dt,
                    stock_code,
                    stock_name,
                    close,
                    volume,
                    LAG(close) OVER (
                        PARTITION BY stock_code
                        ORDER BY dt
                    ) AS prev_close,
                    AVG(volume) OVER (
                        PARTITION BY stock_code
                        ORDER BY dt
                        ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING
                    ) AS vol_ma20
                FROM dwd_stock_price
                WHERE dt <= ?
            )
            SELECT
                dt,
                stock_code,
                stock_name,
                close,
                volume,
                prev_close,
                vol_ma20
            FROM with_prev
            WHERE dt = ?
              AND prev_close IS NOT NULL
            """,
            (trade_date, trade_date),
        )
        technical = self._fetch_one(
            """
            SELECT
                COUNT(*) AS stock_count,
                SUM(CASE WHEN above_ma20 = 1 THEN 1 ELSE 0 END) AS above_ma20_count,
                SUM(CASE WHEN breakout_prev_high = 1 THEN 1 ELSE 0 END) AS breakout_count
            FROM dws_technical_factor
            WHERE dt = ?
            """,
            (trade_date,),
        ) or {}
        market_returns = self._fetch_all(
            """
            WITH with_prev AS (
                SELECT
                    dt,
                    stock_code,
                    close,
                    LAG(close) OVER (
                        PARTITION BY stock_code
                        ORDER BY dt
                    ) AS prev_close
                FROM dwd_stock_price
                WHERE dt <= ?
            )
            SELECT
                dt,
                AVG((close - prev_close) / NULLIF(prev_close, 0)) AS avg_return
            FROM with_prev
            WHERE prev_close IS NOT NULL
            GROUP BY dt
            ORDER BY dt DESC
            LIMIT 25
            """,
            (trade_date,),
        )
        top_rows = self.get_latest_rankings(limit=20)
        sector_rows = self.get_sector_stats()

        total = len(daily_rows)
        up_count = sum(
            1 for row in daily_rows
            if float(row["close"]) > float(row["prev_close"])
        )
        avg_return = (
            sum(
                (float(row["close"]) - float(row["prev_close"]))
                / max(float(row["prev_close"]), 0.000001)
                for row in daily_rows
            ) / total
            if total else 0.0
        )
        volume_ratios = [
            float(row["volume"]) / float(row["vol_ma20"])
            for row in daily_rows
            if row.get("vol_ma20") and float(row["vol_ma20"]) > 0
        ]
        volume_ratio = sum(volume_ratios) / len(volume_ratios) if volume_ratios else 1.0
        returns = [float(row["avg_return"] or 0.0) for row in reversed(market_returns)]
        ret5 = self._compound_return(returns[-5:])
        ret20 = self._compound_return(returns[-20:])
        above_ma20_ratio = (
            int(technical.get("above_ma20_count") or 0)
            / max(int(technical.get("stock_count") or 0), 1)
        )
        breakout_ratio = (
            int(technical.get("breakout_count") or 0)
            / max(int(technical.get("stock_count") or 0), 1)
        )
        top_avg_score = (
            sum(float(row["score"]) for row in top_rows) / len(top_rows)
            if top_rows else 0.0
        )
        sector_count = len({row["sector"] for row in top_rows})
        danger_count = sum(1 for row in top_rows if row.get("entry_class") == "danger")
        wait_count = sum(1 for row in top_rows if row.get("entry_class") == "wait")
        overheat_ratio = (danger_count + wait_count * 0.5) / max(len(top_rows), 1)

        trend_score = self._clamp(50 + ret5 * 650 + ret20 * 260)
        breadth_score = self._clamp(100 * up_count / max(total, 1))
        ma_score = self._clamp(100 * above_ma20_ratio)
        volume_score = self._clamp(50 + (volume_ratio - 1.0) * 75)
        top_score = self._clamp((top_avg_score - 0.52) / 0.18 * 100)
        sector_diffusion_score = self._clamp(sector_count / 8 * 100)
        breakout_score = self._clamp(100 * breakout_ratio * 5)
        overheat_penalty = self._clamp(overheat_ratio * 100)

        score = self._clamp(
            trend_score * 0.20
            + breadth_score * 0.22
            + ma_score * 0.18
            + volume_score * 0.10
            + top_score * 0.14
            + sector_diffusion_score * 0.10
            + breakout_score * 0.06
            - overheat_penalty * 0.28
        )
        if score >= 72:
            status = "适合交易"
            position = "50%-70%"
            can_trade = True
            summary = "市场环境偏强，可做主线板块和早期升温方向，但仍需按个股买点控制追高。"
        elif score >= 58:
            status = "谨慎可交易"
            position = "30%-50%"
            can_trade = True
            summary = "环境允许交易，但不是全面进攻，只适合做确认度高、未过热的方向。"
        elif score >= 45:
            status = "轻仓试错"
            position = "10%-30%"
            can_trade = True
            summary = "市场环境一般，优先观察和小仓试错，等待资金扩散或指数修复。"
        else:
            status = "不适合主动交易"
            position = "0%-10%"
            can_trade = False
            summary = "市场环境偏弱或过热拥挤，主动开仓胜率不足，优先等待。"

        supporting: list[str] = []
        warnings: list[str] = []
        if ret5 > 0.015:
            supporting.append(f"近5日等权收益 {ret5 * 100:.2f}%")
        elif ret5 < -0.015:
            warnings.append(f"近5日等权收益 {ret5 * 100:.2f}%")
        if ret20 < 0:
            warnings.append(f"近20日等权收益仍为 {ret20 * 100:.2f}%，中期环境未完全修复")
        elif ret20 > 0.03:
            supporting.append(f"近20日等权收益 {ret20 * 100:.2f}%")
        if breadth_score >= 55:
            supporting.append(f"上涨家数占比 {breadth_score:.1f}%")
        elif breadth_score < 45:
            warnings.append(f"上涨家数占比仅 {breadth_score:.1f}%")
        if above_ma20_ratio >= 0.55:
            supporting.append(f"站上20日线股票占比 {above_ma20_ratio * 100:.1f}%")
        elif above_ma20_ratio < 0.42:
            warnings.append(f"站上20日线股票占比仅 {above_ma20_ratio * 100:.1f}%")
        if volume_ratio >= 1.08:
            supporting.append(f"成交量较20日均量放大 {volume_ratio:.2f}x")
        elif volume_ratio < 0.92:
            warnings.append(f"成交量低于20日均量 {volume_ratio:.2f}x")
        if sector_count >= 6:
            supporting.append(f"强势样本覆盖 {sector_count} 个板块，扩散尚可")
        elif sector_count <= 4:
            warnings.append(f"强势样本仅覆盖 {sector_count} 个板块，集中度偏高")
        if overheat_penalty >= 45:
            warnings.append(f"强势样本追高/等待类占比较高，过热惩罚 {overheat_penalty:.1f}")
        if top_avg_score >= 0.62:
            supporting.append(f"强势样本平均强度 {top_avg_score:.3f}")

        return {
            "trade_date": trade_date,
            "status": status,
            "score": round(score, 2),
            "position": position,
            "can_trade": can_trade,
            "summary": summary,
            "metrics": {
                "avg_return": round(avg_return * 100, 2),
                "ret5": round(ret5 * 100, 2),
                "ret20": round(ret20 * 100, 2),
                "up_ratio": round(breadth_score, 2),
                "above_ma20_ratio": round(above_ma20_ratio * 100, 2),
                "volume_ratio": round(volume_ratio, 2),
                "top_avg_score": round(top_avg_score, 4),
                "sector_count": sector_count,
                "breakout_ratio": round(breakout_ratio * 100, 2),
                "overheat_penalty": round(overheat_penalty, 2),
            },
            "supporting": supporting,
            "warnings": warnings,
        }

    @staticmethod
    def _compound_return(returns: list[float]) -> float:
        value = 1.0
        for item in returns:
            value *= 1 + item
        return value - 1

    @staticmethod
    def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
        return max(low, min(high, value))

    def get_stock_detail(self, stock_code: str, days: int = 20) -> dict[str, Any] | None:
        latest_row = self._fetch_one(
            """
            SELECT
                dr.dt,
                dr.stock_code,
                dr.stock_name,
                dr.rank,
                dr.rank_change,
                dr.in_days,
                dr.capital_days,
                dr.sector,
                dr.status,
                ads.score,
                ads.capital_score,
                ads.sector_score,
                ads.fundamental_score,
                ads.technical_score,
                price.close,
                price.turnover_rate,
                cap.net_inflow_5d,
                tech.ma20,
                tech.prev20_high,
                tech.above_ma20,
                tech.breakout_prev_high,
                fund.profit_yoy
            FROM daily_rank dr
            LEFT JOIN ads_stock_score ads
              ON ads.dt = dr.dt
             AND ads.stock_code = dr.stock_code
            LEFT JOIN dwd_stock_price price
              ON price.dt = dr.dt
             AND price.stock_code = dr.stock_code
            LEFT JOIN dws_capital_factor cap
              ON cap.dt = dr.dt
             AND cap.stock_code = dr.stock_code
            LEFT JOIN dws_technical_factor tech
              ON tech.dt = dr.dt
             AND tech.stock_code = dr.stock_code
            LEFT JOIN dws_fundamental_factor fund
              ON fund.stock_code = dr.stock_code
            WHERE dr.stock_code = ?
            ORDER BY dr.dt DESC, dr.rank ASC
            LIMIT 1
            """,
            (stock_code,),
        )
        if not latest_row:
            return None

        history = self._fetch_all(
            """
            SELECT
                dr.dt,
                dr.rank,
                dr.rank_change,
                dr.in_days,
                dr.capital_days,
                dr.status,
                dr.sector,
                ads.score,
                ads.capital_score,
                ads.sector_score,
                ads.fundamental_score,
                ads.technical_score,
                price.close,
                cap.net_inflow_5d
            FROM daily_rank dr
            LEFT JOIN ads_stock_score ads
              ON ads.dt = dr.dt
             AND ads.stock_code = dr.stock_code
            LEFT JOIN dwd_stock_price price
              ON price.dt = dr.dt
             AND price.stock_code = dr.stock_code
            LEFT JOIN dws_capital_factor cap
              ON cap.dt = dr.dt
             AND cap.stock_code = dr.stock_code
            WHERE dr.stock_code = ?
            ORDER BY dr.dt DESC, dr.rank ASC
            LIMIT ?
            """,
            (stock_code, days),
        )
        history.reverse()

        recent_prices = self._fetch_all(
            """
            SELECT
                dt,
                close
            FROM dwd_stock_price
            WHERE stock_code = ?
            ORDER BY dt DESC
            LIMIT ?
            """,
            (stock_code, days),
        )
        recent_prices.reverse()

        return {
            "latest": latest_row,
            "history": history,
            "price_history": recent_prices,
        }

    def get_sector_stats(self) -> list[dict[str, Any]]:
        trade_date = self.get_latest_trade_date()
        if not trade_date:
            return []
        rows = self._fetch_all(
            """
            WITH ranked AS (
                SELECT
                    dr.dt,
                    dr.sector,
                    dr.stock_code,
                    dr.stock_name,
                    dr.score,
                    ROW_NUMBER() OVER (
                        PARTITION BY dr.sector
                        ORDER BY dr.score DESC, dr.rank ASC
                    ) AS sector_top_rank
                FROM daily_rank dr
                WHERE dr.dt = ?
                  AND dr.rank IS NOT NULL
            )
            SELECT
                r.sector,
                COUNT(*) AS stock_count,
                ROUND(AVG(r.score), 6) AS avg_score,
                MAX(r.score) AS best_score,
                MAX(CASE WHEN r.sector_top_rank = 1 THEN r.stock_code END) AS best_stock_code,
                MAX(CASE WHEN r.sector_top_rank = 1 THEN r.stock_name END) AS best_stock_name
            FROM ranked r
            GROUP BY r.sector
            ORDER BY stock_count DESC, avg_score DESC, r.sector ASC
            """,
            (trade_date,),
        )
        return rows

    def get_run_summary(self) -> dict[str, Any]:
        if self.paths.summary_path.exists():
            try:
                return json.loads(self.paths.summary_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise RepositoryError(
                    f"Invalid run summary JSON: {self.paths.summary_path}"
                ) from exc

        metrics = self.get_dashboard_metrics()
        return {
            "trade_date": metrics["trade_date"],
            "top_count": metrics["top_count"],
            "db_path": str(self.paths.db_path),
            "csv_path": "",
            "tables": {},
            "sample_mode": None,
            "archived_trade_date": None,
            "archived_row_count": 0,
        }

    def _connect(self) -> sqlite3.Connection:
        if not self.paths.db_path.exists():
            raise RepositoryError(f"Database not found: {self.paths.db_path}")
        try:
            connection = sqlite3.connect(self.paths.db_path)
            connection.row_factory = sqlite3.Row
            return connection
        except sqlite3.Error as exc:
            raise RepositoryError(
                f"Failed to connect database: {self.paths.db_path}"
            ) from exc

    def _fetch_all(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        try:
            with self._connect() as connection:
                rows = connection.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise RepositoryError("Failed to execute query") from exc
        return [dict(row) for row in rows]

    def _fetch_one(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None:
        rows = self._fetch_all(sql, params)
        return rows[0] if rows else None
