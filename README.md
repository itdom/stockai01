# A-share Strong Stock Ranker

This project implements the pipeline described in `docs/tasks.md`.

By default it reads real A-share market data from Tushare when
`TUSHARE_TOKEN` is configured. You can still switch back to deterministic
offline sample mode with `STOCK_RANK_USE_SAMPLE=1`.

## Run

Set Tushare token for real market mode:

```bash
set TUSHARE_TOKEN=your_token
```

If you want to force offline sample mode:

```bash
set STOCK_RANK_USE_SAMPLE=1
```

Run pipeline:

```bash
python run_pipeline.py
```

## Web UI

Install dependency:

```bash
python -m pip install -r requirements.txt
```

Start the Flask app:

```bash
python app.py
```

Pages:

- `http://127.0.0.1:5000/` 趋势研判
- `http://127.0.0.1:5000/stock/600009.SH` 个股详情页示例
- `http://127.0.0.1:5000/sectors` 板块统计
- `http://127.0.0.1:5000/runs` 运行摘要

## Outputs

- SQLite database: `data/stock_rank.db`
- Current strong sample CSV: `output/strong_sample_<date>.csv`
- Run summary JSON: `output/run_summary.json`
- Top5 trend history table: `top5_recommendation_history`

Optional Streamlit demo:

```bash
streamlit run trend_dashboard_streamlit.py
```
