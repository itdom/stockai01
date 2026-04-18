from pathlib import Path

from src.stock_ranker.config import Settings
from src.stock_ranker.pipeline import RankingPipeline


def main() -> None:
    settings = Settings.from_env(project_root=Path(__file__).resolve().parent)
    summary = RankingPipeline(settings).run()
    print("Pipeline finished")
    print(f"trade_date={summary['trade_date']}")
    print(f"top_count={summary['top_count']}")
    print(f"db_path={summary['db_path']}")
    print(f"csv_path={summary['csv_path']}")


if __name__ == "__main__":
    main()
