from __future__ import annotations

from typing import Any

from .config import Settings
from .data_sources import build_data_provider
from .factors import (
    compute_capital_factors,
    compute_fundamental_factors,
    compute_sector_factors,
    compute_technical_factors,
)
from .ranking import compute_daily_rank, compute_stock_scores, current_top_rows
from .storage import SQLiteStore
from .transforms import (
    attach_sector_data,
    clean_stock_capital,
    clean_stock_price,
    latest_fundamental_by_stock,
)
from .utils import write_csv, write_json


class RankingPipeline:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def run(self) -> dict[str, Any]:
        provider = build_data_provider(self.settings)
        ods = provider.load()

        dwd_stock_price = clean_stock_price(ods.ods_stock_price)
        dwd_stock_capital = clean_stock_capital(ods.ods_stock_capital, dwd_stock_price)
        dwd_stock_with_sector = attach_sector_data(
            dwd_stock_price,
            ods.ods_stock_sector,
            ods.ods_sector_metrics,
        )
        stock_names = {
            row["stock_code"]: row["stock_name"]
            for row in dwd_stock_price
        }
        normalized_fundamental = latest_fundamental_by_stock(
            ods.ods_stock_fundamental,
            stock_names,
        )

        dws_capital_factor = compute_capital_factors(
            dwd_stock_capital,
            dwd_stock_price,
        )
        dws_sector_factor = compute_sector_factors(ods.ods_sector_metrics)
        dws_fundamental_factor = compute_fundamental_factors(normalized_fundamental)
        dws_technical_factor = compute_technical_factors(dwd_stock_price)

        ads_stock_score = compute_stock_scores(
            dwd_stock_with_sector,
            dws_capital_factor,
            dws_sector_factor,
            dws_fundamental_factor,
            dws_technical_factor,
        )
        daily_rank = compute_daily_rank(
            ads_stock_score,
            self.settings.top_n,
        )

        tables = {
            **ods.as_dict(),
            "dwd_stock_price": dwd_stock_price,
            "dwd_stock_capital": dwd_stock_capital,
            "dwd_stock_with_sector": dwd_stock_with_sector,
            "dws_capital_factor": dws_capital_factor,
            "dws_sector_factor": dws_sector_factor,
            "dws_fundamental_factor": dws_fundamental_factor,
            "dws_technical_factor": dws_technical_factor,
            "ads_stock_score": ads_stock_score,
            "daily_rank": daily_rank,
        }
        archive_summary = SQLiteStore(self.settings.db_path).write_tables(tables)

        top_rows = current_top_rows(daily_rank)
        trade_date = top_rows[0]["dt"] if top_rows else ""
        csv_path = self.settings.output_dir / f"strong_sample_{trade_date}.csv"
        write_csv(top_rows, csv_path)

        summary = {
            "trade_date": trade_date,
            "top_count": len(top_rows),
            "db_path": str(self.settings.db_path),
            "csv_path": str(csv_path),
            "tables": {name: len(rows) for name, rows in tables.items()},
            "sample_mode": self.settings.use_sample_data or not self.settings.tushare_token,
            "archived_trade_date": archive_summary["archived_trade_date"],
            "archived_row_count": archive_summary["archived_row_count"],
        }
        write_json(summary, self.settings.output_dir / "run_summary.json")
        return summary
