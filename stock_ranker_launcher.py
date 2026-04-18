from __future__ import annotations

import json
import os
import socket
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from werkzeug.serving import make_server


DEFAULT_PORT = 5000
LOCAL_HOST = "127.0.0.1"


def _runtime_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _load_runtime_settings(root: Path) -> None:
    config_path = root / "runtime_settings.json"
    values: dict[str, str] = {}
    if config_path.exists():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
            source = raw.get("env", raw) if isinstance(raw, dict) else {}
            values = {str(key): str(value) for key, value in source.items() if value}
        except json.JSONDecodeError:
            print(f"runtime_settings.json is not valid JSON: {config_path}")

    for key in ("TUSHARE_TOKEN", "TWITTERAPI_KEY", "TWITTERAPI_IO_KEY"):
        if not os.getenv(key) and values.get(key):
            os.environ[key] = values[key]

    data_dir = root / "data"
    output_dir = root / "output"
    data_dir.mkdir(exist_ok=True)
    output_dir.mkdir(exist_ok=True)
    os.environ.setdefault("STOCK_RANK_DB_PATH", str(data_dir / "stock_rank.db"))
    os.environ.setdefault("STOCK_RANK_OUTPUT_DIR", str(output_dir))


def _port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((LOCAL_HOST, port)) != 0


def _find_port(start: int = DEFAULT_PORT) -> int:
    for port in range(start, start + 20):
        if _port_is_free(port):
            return port
    raise RuntimeError("No free local port found in 5000-5019.")


def _existing_server_url(port: int = DEFAULT_PORT) -> str | None:
    url = f"http://{LOCAL_HOST}:{port}/"
    try:
        with urllib.request.urlopen(url, timeout=1.5) as response:
            if 200 <= response.status < 500:
                return url
    except Exception:
        return None
    return None


def main() -> None:
    root = _runtime_root()
    os.chdir(root)
    _load_runtime_settings(root)

    if os.getenv("STOCK_RANK_SKIP_STARTUP_REFRESH", "").strip().lower() not in {"1", "true", "yes", "on"}:
        from src.stock_ranker.startup_refresh import run_startup_refresh_if_needed

        print("启动自检：检查 A 股交易日数据和 X 早期升温数据...")
        status = run_startup_refresh_if_needed(root)
        market = status.get("market", {})
        x_data = status.get("x", {})
        print(
            "A股数据："
            f"{market.get('current_trade_date') or '-'} / 应为 {market.get('expected_trade_date') or '-'}"
        )
        print(
            "X 数据："
            f"{x_data.get('current_generated_date') or '-'} / 应为 {x_data.get('expected_generated_date') or '-'}"
        )

    existing_url = _existing_server_url()
    if existing_url:
        webbrowser.open(existing_url)
        return

    from app import create_app

    port = _find_port()
    url = f"http://{LOCAL_HOST}:{port}/"
    app = create_app()
    server = make_server(LOCAL_HOST, port, app, threaded=True)
    print(f"A股强势榜已启动：{url}")
    print("关闭此窗口即可停止服务。")
    webbrowser.open(url)
    time.sleep(0.2)
    server.serve_forever()


if __name__ == "__main__":
    main()
