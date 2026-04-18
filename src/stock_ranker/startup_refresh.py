from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .config import Settings
from .early_heating import run_early_heating_detection
from .pipeline import RankingPipeline
from .utils import write_json
from .web_repository import RepositoryError, RepositoryPaths, WebRepository


STATUS_FILENAME = "startup_refresh_status.json"


def status_path(output_dir: Path) -> Path:
    return output_dir / STATUS_FILENAME


def load_startup_refresh_status(output_dir: Path) -> dict[str, Any] | None:
    path = status_path(output_dir)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def run_startup_refresh_if_needed(project_root: Path) -> dict[str, Any]:
    _load_runtime_settings_env(project_root)
    settings = Settings.from_env(project_root=project_root)
    status: dict[str, Any] = {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "market": {"refreshed": False},
        "x": {"refreshed": False},
    }
    write_json(status, status_path(settings.output_dir))

    expected_trade_date = _expected_latest_trade_date(settings)
    current_trade_date = _current_market_trade_date(settings)
    market_stale = (
        expected_trade_date is not None
        and (current_trade_date is None or current_trade_date < expected_trade_date.isoformat())
    )
    status["market"].update(
        {
            "current_trade_date": current_trade_date,
            "expected_trade_date": expected_trade_date.isoformat() if expected_trade_date else None,
            "is_latest": not market_stale,
        }
    )
    write_json(status, status_path(settings.output_dir))

    if market_stale:
        try:
            refreshed_settings = replace(settings, end_date=expected_trade_date)
            summary = RankingPipeline(refreshed_settings).run()
            status["market"].update(
                {
                    "refreshed": True,
                    "is_latest": summary.get("trade_date") == expected_trade_date.isoformat(),
                    "current_trade_date": summary.get("trade_date"),
                    "message": (
                        "A股数据已自动刷新。"
                        if summary.get("trade_date") == expected_trade_date.isoformat()
                        else "已尝试刷新，但数据源尚未返回应有交易日。"
                    ),
                }
            )
        except Exception as exc:
            status["market"].update(
                {
                    "is_latest": False,
                    "message": f"A股数据自动刷新失败：{exc}",
                }
            )
        write_json(status, status_path(settings.output_dir))

    x_current_date = _current_x_generated_date(settings.output_dir)
    x_expected_date = datetime.now().astimezone().date()
    x_stale = x_current_date is None or x_current_date < x_expected_date
    status["x"].update(
        {
            "current_generated_date": x_current_date.isoformat() if x_current_date else None,
            "expected_generated_date": x_expected_date.isoformat(),
            "is_latest": not x_stale,
        }
    )
    write_json(status, status_path(settings.output_dir))

    if x_stale:
        token = os.getenv("TWITTERAPI_KEY") or os.getenv("TWITTERAPI_IO_KEY")
        if not token:
            status["x"].update(
                {
                    "is_latest": False,
                    "message": "X 数据需要 TWITTERAPI_KEY 或 TWITTERAPI_IO_KEY，未自动刷新。",
                }
            )
        else:
            try:
                payload = run_early_heating_detection(
                    output_dir=settings.output_dir,
                    api_key=token,
                    days=14,
                    pages_per_query=1,
                )
                refreshed_date = _date_from_iso_datetime(payload.get("generated_at"))
                status["x"].update(
                    {
                        "refreshed": True,
                        "is_latest": refreshed_date == x_expected_date,
                        "current_generated_date": refreshed_date.isoformat() if refreshed_date else None,
                        "message": "X 早期升温数据已自动刷新。",
                    }
                )
            except Exception as exc:
                status["x"].update(
                    {
                        "is_latest": False,
                        "message": f"X 早期升温数据自动刷新失败：{exc}",
                    }
                )
        write_json(status, status_path(settings.output_dir))

    status["finished_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    write_json(status, status_path(settings.output_dir))
    return status


def _load_runtime_settings_env(project_root: Path) -> None:
    config_path = project_root / "runtime_settings.json"
    if not config_path.exists():
        return
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return
    source = raw.get("env", raw) if isinstance(raw, dict) else {}
    if not isinstance(source, dict):
        return
    for key in ("TUSHARE_TOKEN", "TWITTERAPI_KEY", "TWITTERAPI_IO_KEY"):
        value = source.get(key)
        if value and not os.getenv(key):
            os.environ[key] = str(value)


def _current_market_trade_date(settings: Settings) -> str | None:
    try:
        return WebRepository(
            RepositoryPaths(
                db_path=settings.db_path,
                summary_path=settings.output_dir / "run_summary.json",
            )
        ).get_latest_trade_date()
    except RepositoryError:
        return None


def _expected_latest_trade_date(settings: Settings) -> date | None:
    today = date.today()
    if settings.use_sample_data or not settings.tushare_token:
        return _latest_weekday(today)
    try:
        import tushare as ts

        ts.set_token(settings.tushare_token)
        pro = ts.pro_api()
        frame = pro.trade_cal(
            exchange="SSE",
            start_date=(today - timedelta(days=21)).strftime("%Y%m%d"),
            end_date=today.strftime("%Y%m%d"),
            is_open="1",
            fields="cal_date",
        )
        dates = sorted(str(row["cal_date"]) for row in frame.to_dict("records"))
        if dates:
            return datetime.strptime(dates[-1], "%Y%m%d").date()
    except Exception:
        return _latest_weekday(today)
    return _latest_weekday(today)


def _latest_weekday(day: date) -> date:
    current = day
    while current.weekday() >= 5:
        current -= timedelta(days=1)
    return current


def _current_x_generated_date(output_dir: Path) -> date | None:
    path = output_dir / "early_heating.json"
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return _date_from_iso_datetime(payload.get("generated_at") or payload.get("as_of"))


def _date_from_iso_datetime(value: object) -> date | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.date()
    return parsed.astimezone().date()
