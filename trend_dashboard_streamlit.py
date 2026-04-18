from __future__ import annotations

import pandas as pd
import streamlit as st

from src.stock_ranker.config import Settings
from src.stock_ranker.trend_board import build_trend_dashboard


def main() -> None:
    settings = Settings.from_env()
    board = build_trend_dashboard(settings.db_path, seed_mock=True)

    st.set_page_config(page_title="趋势研判", layout="wide")
    st.title("趋势研判")
    st.caption("mock 数据版 Top5 历史变化与趋势看板；核心数据持久化在 SQLite。")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("当前交易日", board["trade_date"] or "-")
    col2.metric("今日 Top5", len(board["today_rows"]))
    col3.metric("新上榜", board["change_summary"].get("new_count", 0))
    col4.metric("切换率", f'{board["change_summary"].get("switch_rate", 0):.1f}%')

    st.subheader("今日 Top5 总览")
    st.dataframe(pd.DataFrame(board["today_rows"]), use_container_width=True, hide_index=True)

    st.subheader("今日 vs 昨日变化摘要")
    st.dataframe(pd.DataFrame(board["change_rows"]), use_container_width=True, hide_index=True)

    st.subheader("个股历史趋势研判")
    st.dataframe(pd.DataFrame(board["stock_trends"]), use_container_width=True, hide_index=True)

    st.subheader("单只股票趋势图")
    chart = pd.DataFrame(
        {
            "日期": board["stock_chart"]["labels"],
            "综合评分": board["stock_chart"]["score"],
            "X热度": board["stock_chart"]["x_heat"],
            "情绪": board["stock_chart"]["sentiment"],
        }
    ).set_index("日期")
    st.line_chart(chart)

    st.subheader("最近 N 天稳定性 / 切换率")
    st.dataframe(pd.DataFrame(board["stability"]), use_container_width=True, hide_index=True)

    st.subheader("历史榜单表")
    st.dataframe(pd.DataFrame(board["history_rows"]), use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
