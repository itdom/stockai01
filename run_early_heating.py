from __future__ import annotations

import argparse
from pathlib import Path

from src.stock_ranker.early_heating import run_early_heating_detection


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh X early-heating sector detector cache.")
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--pages-per-query", type=int, default=1)
    parser.add_argument("--tweets-json", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "output")
    args = parser.parse_args()

    payload = run_early_heating_detection(
        output_dir=args.output_dir,
        tweets_path=args.tweets_json,
        days=args.days,
        pages_per_query=args.pages_per_query,
    )
    print("Early heating detection finished")
    print(f"generated_at={payload['generated_at']}")
    print(f"all_sectors={len(payload['all_sectors'])}")
    print(f"upcoming_top10={len(payload['upcoming_top10'])}")
    print(f"breakout_top10={len(payload['breakout_top10'])}")
    print(f"rotation_top10={len(payload['rotation_top10'])}")
    print(f"overheated_top10={len(payload['overheated_top10'])}")


if __name__ == "__main__":
    main()
