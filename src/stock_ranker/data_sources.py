from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .config import Settings
from .utils import stable_int, to_iso, trading_days


@dataclass
class SourceTables:
    ods_stock_price: list[dict[str, Any]]
    ods_stock_capital: list[dict[str, Any]]
    ods_stock_sector: list[dict[str, Any]]
    ods_sector_metrics: list[dict[str, Any]]
    ods_stock_fundamental: list[dict[str, Any]]

    def as_dict(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "ods_stock_price": self.ods_stock_price,
            "ods_stock_capital": self.ods_stock_capital,
            "ods_stock_sector": self.ods_stock_sector,
            "ods_sector_metrics": self.ods_sector_metrics,
            "ods_stock_fundamental": self.ods_stock_fundamental,
        }


class SampleDataProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.days = trading_days(settings.start_date, settings.end_date)

    def load(self) -> SourceTables:
        universe = self._build_universe()
        sector_metrics = self._build_sector_metrics(universe)
        stock_price = self._build_price_rows(universe, sector_metrics)
        stock_capital = self._build_capital_rows(stock_price, universe)
        stock_sector = self._build_stock_sector_rows(universe)
        stock_fundamental = self._build_fundamental_rows(universe)
        return SourceTables(
            ods_stock_price=stock_price,
            ods_stock_capital=stock_capital,
            ods_stock_sector=stock_sector,
            ods_sector_metrics=sector_metrics,
            ods_stock_fundamental=stock_fundamental,
        )

    def _build_universe(self) -> list[dict[str, Any]]:
        sector_names = [
            "人工智能基础设施",
            "新能源样本",
            "生物技术样本",
            "半导体样本",
            "先进制造样本",
            "消费电子样本",
        ]
        universe: list[dict[str, Any]] = []
        for index in range(self.settings.sample_universe_size):
            sector = sector_names[index % len(sector_names)]
            code = f"SIM{index + 1:04d}"
            name = f"样本股{index + 1:03d}"
            quality = 0.001 + (index % 10) * 0.0007
            universe.append(
                {
                    "stock_code": code,
                    "stock_name": name,
                    "sector": sector,
                    "quality": quality,
                }
            )
        return universe

    def _build_sector_metrics(
        self,
        universe: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        sectors = sorted({row["sector"] for row in universe})
        metrics: list[dict[str, Any]] = []
        for sector_index, sector in enumerate(sectors):
            rng = random.Random(self.settings.sample_seed + stable_int(sector))
            base_turnover = 3.0e9 + sector_index * 6.0e8
            for day_index, day in enumerate(self.days):
                wave = math.sin((day_index + 3) * (sector_index + 1) / 7.0)
                pulse = math.cos((day_index + 2) / (sector_index + 2))
                pct_chg = round(
                    0.5 + 0.45 * wave + 0.25 * pulse + rng.uniform(-0.35, 0.35),
                    4,
                )
                turnover = round(
                    base_turnover
                    * (
                        0.82
                        + 0.12 * max(pct_chg, -1.0)
                        + 0.05 * (sector_index + 1)
                        + rng.uniform(0.0, 0.12)
                    ),
                    2,
                )
                limit_up_count = max(
                    0,
                    int(round(2 + pct_chg * 1.8 + rng.uniform(-1.0, 1.8))),
                )
                metrics.append(
                    {
                        "dt": to_iso(day),
                        "sector": sector,
                        "sector_pct_chg": pct_chg,
                        "sector_turnover": turnover,
                        "limit_up_count": limit_up_count,
                    }
                )
        return metrics

    def _build_price_rows(
        self,
        universe: list[dict[str, Any]],
        sector_metrics: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        metric_index = {
            (row["dt"], row["sector"]): row for row in sector_metrics
        }
        rows: list[dict[str, Any]] = []
        for stock_index, stock in enumerate(universe):
            rng = random.Random(self.settings.sample_seed + stable_int(stock["stock_code"]))
            previous_close = 8.0 + stock_index * 0.35
            for day_index, day in enumerate(self.days):
                dt = to_iso(day)
                sector_row = metric_index[(dt, stock["sector"])]
                sector_return = sector_row["sector_pct_chg"] / 100.0
                noise = rng.uniform(-0.018, 0.018)
                daily_return = sector_return * 0.62 + stock["quality"] + noise
                open_price = previous_close * (1 + rng.uniform(-0.012, 0.012))
                close_price = max(1.0, previous_close * (1 + daily_return))
                high_price = max(open_price, close_price) * (1 + abs(rng.uniform(0.0, 0.018)))
                low_price = min(open_price, close_price) * (1 - abs(rng.uniform(0.0, 0.018)))
                volume = round(
                    2.0e6
                    * (
                        0.8
                        + day_index * 0.002
                        + stock["quality"] * 90
                        + abs(sector_return) * 8
                        + rng.uniform(0.0, 0.55)
                    )
                )
                turnover_rate: float | None = round(
                    1.2 + stock["quality"] * 1200 + abs(daily_return) * 110 + rng.uniform(0.0, 1.8),
                    4,
                )
                if (stable_int(stock["stock_code"]) + day_index) % 37 == 0:
                    turnover_rate = None
                row = {
                    "dt": dt,
                    "stock_code": stock["stock_code"],
                    "stock_name": stock["stock_name"],
                    "open": round(open_price, 4),
                    "high": round(high_price, 4),
                    "low": round(low_price, 4),
                    "close": round(close_price, 4),
                    "volume": float(volume),
                    "turnover_rate": turnover_rate,
                }
                rows.append(row)
                if stock_index < 3 and day_index == 0:
                    rows.append(dict(row))
                previous_close = close_price
        return rows

    def _build_capital_rows(
        self,
        price_rows: list[dict[str, Any]],
        universe: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        name_map = {row["stock_code"]: row["stock_name"] for row in universe}
        sector_map = {row["stock_code"]: row["sector"] for row in universe}
        rows: list[dict[str, Any]] = []
        for index, price_row in enumerate(price_rows):
            if index % 61 == 0:
                continue
            rng = random.Random(self.settings.sample_seed + index + stable_int(price_row["stock_code"]))
            intraday_strength = (price_row["close"] - price_row["open"]) / max(price_row["open"], 1)
            flow = (
                intraday_strength * 2.4e8
                + price_row["close"] * price_row["volume"] * 0.012
                + stable_int(sector_map[price_row["stock_code"]]) * 120.0
                + rng.uniform(-2.2e7, 2.2e7)
            )
            rows.append(
                {
                    "dt": price_row["dt"],
                    "stock_code": price_row["stock_code"],
                    "stock_name": name_map[price_row["stock_code"]],
                    "net_inflow": round(flow, 2),
                }
            )
        return rows

    def _build_stock_sector_rows(
        self,
        universe: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        return [
            {
                "stock_code": row["stock_code"],
                "stock_name": row["stock_name"],
                "sector": row["sector"],
            }
            for row in universe
        ]

    def _build_fundamental_rows(
        self,
        universe: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        report_date = to_iso(self.settings.end_date)
        for index, row in enumerate(universe):
            rng = random.Random(self.settings.sample_seed + stable_int(row["stock_code"]) * 3)
            profit_yoy = round(-12 + (index % 11) * 8.5 + rng.uniform(-6.0, 20.0), 4)
            if index % 17 == 0:
                profit_yoy = None
            rows.append(
                {
                    "report_date": report_date,
                    "stock_code": row["stock_code"],
                    "stock_name": row["stock_name"],
                    "profit_yoy": profit_yoy,
                }
            )
        return rows


class TushareDataProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        if not settings.tushare_token:
            raise RuntimeError(
                "TUSHARE_TOKEN is required for real market mode. "
                "Set the environment variable or enable STOCK_RANK_USE_SAMPLE=1."
            )
        try:
            import tushare as ts
        except ImportError as exc:
            raise RuntimeError(
                "Tushare provider requires the tushare package. "
                "Set STOCK_RANK_USE_SAMPLE=1 for offline execution."
            ) from exc
        ts.set_token(settings.tushare_token)
        self.pro = ts.pro_api()

    def load(self) -> SourceTables:
        stock_basics = self._fetch_stock_basic()
        trade_dates = self._fetch_trade_dates()
        price_rows, capital_rows = self._fetch_market_rows(stock_basics, trade_dates)
        sector_rows = self._build_stock_sector_rows(stock_basics)
        sector_metrics = self._build_sector_metrics(price_rows, sector_rows)
        fundamental_rows = self._fetch_fundamental_rows(stock_basics)
        return SourceTables(
            ods_stock_price=price_rows,
            ods_stock_capital=capital_rows,
            ods_stock_sector=sector_rows,
            ods_sector_metrics=sector_metrics,
            ods_stock_fundamental=fundamental_rows,
        )

    def _fetch_stock_basic(self) -> list[dict[str, Any]]:
        frame = self.pro.stock_basic(
            exchange="",
            list_status="L",
            fields="ts_code,name,industry,list_date",
        )
        rows = frame.to_dict("records")
        results = []
        for row in rows:
            results.append(
                {
                    "stock_code": row["ts_code"],
                    "stock_name": row["name"],
                    "sector": row.get("industry") or "其他行业",
                    "list_date": row.get("list_date") or "",
                }
            )
        return results

    def _fetch_trade_dates(self) -> list[str]:
        frame = self.pro.trade_cal(
            exchange="SSE",
            start_date=self.settings.start_date.strftime("%Y%m%d"),
            end_date=self.settings.end_date.strftime("%Y%m%d"),
            is_open="1",
            fields="cal_date",
        )
        dates = sorted(row["cal_date"] for row in frame.to_dict("records"))
        if dates:
            return dates
        return [
            day.strftime("%Y%m%d")
            for day in trading_days(self.settings.start_date, self.settings.end_date)
        ]

    def _fetch_market_rows(
        self,
        stock_basics: list[dict[str, Any]],
        trade_dates: list[str],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        basics_index = {row["stock_code"]: row for row in stock_basics}
        price_rows: list[dict[str, Any]] = []
        capital_rows: list[dict[str, Any]] = []

        for trade_date in trade_dates:
            daily_frame = self.pro.daily(
                trade_date=trade_date,
                fields="ts_code,trade_date,open,high,low,close,pct_chg,vol,amount",
            )
            daily_basic_frame = self.pro.daily_basic(
                trade_date=trade_date,
                fields="ts_code,trade_date,turnover_rate",
            )
            moneyflow_frame = self.pro.moneyflow(
                trade_date=trade_date,
                fields="ts_code,trade_date,net_mf_amount",
            )

            daily_rows = daily_frame.to_dict("records")
            basic_index = {
                row["ts_code"]: row for row in daily_basic_frame.to_dict("records")
            }
            moneyflow_index = {
                row["ts_code"]: row for row in moneyflow_frame.to_dict("records")
            }

            for row in daily_rows:
                stock_code = row["ts_code"]
                basic = basics_index.get(stock_code)
                if not basic:
                    continue
                if basic["list_date"] and trade_date < basic["list_date"]:
                    continue
                dt = self._trade_date_to_iso(trade_date)
                turnover_rate = basic_index.get(stock_code, {}).get("turnover_rate")
                price_rows.append(
                    {
                        "dt": dt,
                        "stock_code": stock_code,
                        "stock_name": basic["stock_name"],
                        "open": self._safe_float(row.get("open")),
                        "high": self._safe_float(row.get("high")),
                        "low": self._safe_float(row.get("low")),
                        "close": self._safe_float(row.get("close")),
                        "pct_chg": self._safe_float(row.get("pct_chg")),
                        "volume": self._safe_float(row.get("vol")),
                        "amount": self._safe_float(row.get("amount")),
                        "turnover_rate": self._safe_float(turnover_rate),
                    }
                )
                capital_rows.append(
                    {
                        "dt": dt,
                        "stock_code": stock_code,
                        "stock_name": basic["stock_name"],
                        "net_inflow": self._safe_float(
                            moneyflow_index.get(stock_code, {}).get("net_mf_amount")
                        ),
                    }
                )
        return price_rows, capital_rows

    def _build_stock_sector_rows(
        self,
        stock_basics: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        return [
            {
                "stock_code": row["stock_code"],
                "stock_name": row["stock_name"],
                "sector": row["sector"],
            }
            for row in stock_basics
        ]

    def _build_sector_metrics(
        self,
        price_rows: list[dict[str, Any]],
        sector_rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        sector_index = {row["stock_code"]: row["sector"] for row in sector_rows}
        aggregated: dict[tuple[str, str], dict[str, Any]] = {}
        for row in price_rows:
            sector = sector_index.get(row["stock_code"], "其他行业")
            key = (row["dt"], sector)
            bucket = aggregated.setdefault(
                key,
                {
                    "dt": row["dt"],
                    "sector": sector,
                    "pct_total": 0.0,
                    "count": 0,
                    "turnover": 0.0,
                    "limit_up_count": 0,
                },
            )
            pct_chg = self._safe_float(row.get("pct_chg"))
            turnover = self._safe_float(row.get("amount"))
            bucket["pct_total"] += pct_chg
            bucket["count"] += 1
            bucket["turnover"] += turnover
            if pct_chg >= 9.5:
                bucket["limit_up_count"] += 1

        sector_metrics: list[dict[str, Any]] = []
        for bucket in aggregated.values():
            sector_metrics.append(
                {
                    "dt": bucket["dt"],
                    "sector": bucket["sector"],
                    "sector_pct_chg": round(bucket["pct_total"] / max(bucket["count"], 1), 4),
                    "sector_turnover": round(bucket["turnover"], 4),
                    "limit_up_count": int(bucket["limit_up_count"]),
                }
            )
        sector_metrics.sort(key=lambda item: (item["dt"], item["sector"]))
        return sector_metrics

    def _fetch_fundamental_rows(
        self,
        stock_basics: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        report_period = self._latest_report_period(self.settings.end_date)
        profit_index: dict[str, float | None] = {}
        report_date_index: dict[str, str] = {}
        latest_row_index: dict[str, dict[str, Any]] = {}

        try:
            offset = 0
            while True:
                frame = self.pro.express(
                    end_date=report_period,
                    offset=offset,
                    limit=2000,
                    fields="ts_code,ann_date,end_date,n_income,yoy_net_profit",
                )
                rows = frame.to_dict("records")
                if not rows:
                    break
                for row in rows:
                    stock_code = row["ts_code"]
                    end_date = row.get("end_date") or ""
                    ann_date = row.get("ann_date") or ""
                    current = latest_row_index.get(stock_code)
                    if current is None or (end_date, ann_date) > (
                        current.get("end_date") or "",
                        current.get("ann_date") or "",
                    ):
                        latest_row_index[stock_code] = row
                if len(rows) < 2000:
                    break
                offset += 2000
        except Exception:
            latest_row_index = {}

        for stock_code, row in latest_row_index.items():
            current_profit = self._safe_optional_float(row.get("n_income"))
            yoy_delta = self._safe_optional_float(row.get("yoy_net_profit"))
            profit_yoy = None
            if current_profit is not None and yoy_delta is not None:
                previous_profit = current_profit - yoy_delta
                if previous_profit not in (None, 0):
                    profit_yoy = round((yoy_delta / abs(previous_profit)) * 100, 4)
            profit_index[stock_code] = profit_yoy
            report_date_index[stock_code] = row.get("end_date") or report_period

        return [
            {
                "report_date": self._report_date_to_iso(
                    report_date_index.get(row["stock_code"], report_period)
                ),
                "stock_code": row["stock_code"],
                "stock_name": row["stock_name"],
                "profit_yoy": profit_index.get(row["stock_code"]),
            }
            for row in stock_basics
        ]

    @staticmethod
    def _latest_report_period(target_date: date) -> str:
        year = target_date.year
        month = target_date.month
        if month >= 10:
            return f"{year}0930"
        if month >= 7:
            return f"{year}0630"
        if month >= 4:
            return f"{year}0331"
        return f"{year - 1}1231"

    @staticmethod
    def _trade_date_to_iso(value: str) -> str:
        return datetime.strptime(value, "%Y%m%d").date().isoformat()

    @staticmethod
    def _report_date_to_iso(value: str) -> str:
        if not value:
            return ""
        return datetime.strptime(value, "%Y%m%d").date().isoformat()

    @staticmethod
    def _safe_float(value: Any) -> float:
        if value is None:
            return 0.0
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return 0.0
        if not math.isfinite(parsed):
            return 0.0
        return parsed

    @staticmethod
    def _safe_optional_float(value: Any) -> float | None:
        if value is None or value == "":
            return None
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(parsed):
            return None
        return parsed

def build_data_provider(settings: Settings) -> SampleDataProvider | TushareDataProvider:
    if settings.use_sample_data:
        return SampleDataProvider(settings)
    return TushareDataProvider(settings)
