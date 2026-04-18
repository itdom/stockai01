from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path


def _parse_date(value: str | None, default: date) -> date:
    if not value:
        return default
    return datetime.strptime(value, "%Y-%m-%d").date()


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class Settings:
    project_root: Path
    db_path: Path
    output_dir: Path
    start_date: date
    end_date: date
    top_n: int
    sample_universe_size: int
    sample_seed: int
    use_sample_data: bool
    tushare_token: str | None

    @classmethod
    def from_env(cls, project_root: Path) -> "Settings":
        end_date = _parse_date(os.getenv("STOCK_RANK_END_DATE"), date.today())
        start_date = _parse_date(
            os.getenv("STOCK_RANK_START_DATE"),
            end_date - timedelta(days=120),
        )
        db_path = Path(
            os.getenv(
                "STOCK_RANK_DB_PATH",
                str(project_root / "data" / "stock_rank.db"),
            )
        )
        output_dir = Path(
            os.getenv("STOCK_RANK_OUTPUT_DIR", str(project_root / "output"))
        )
        return cls(
            project_root=project_root,
            db_path=db_path,
            output_dir=output_dir,
            start_date=start_date,
            end_date=end_date,
            top_n=int(os.getenv("STOCK_RANK_TOP_N", "20")),
            sample_universe_size=int(os.getenv("STOCK_RANK_UNIVERSE_SIZE", "60")),
            sample_seed=int(os.getenv("STOCK_RANK_SAMPLE_SEED", "20260414")),
            use_sample_data=_parse_bool(os.getenv("STOCK_RANK_USE_SAMPLE"), False),
            tushare_token=os.getenv("TUSHARE_TOKEN"),
        )
