from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from .utils import ensure_directory


def _infer_sql_type(values: list[Any]) -> str:
    filtered = [value for value in values if value is not None]
    if not filtered:
        return "TEXT"
    if all(isinstance(value, bool) for value in filtered):
        return "INTEGER"
    if all(isinstance(value, int) and not isinstance(value, bool) for value in filtered):
        return "INTEGER"
    if all(isinstance(value, (int, float, bool)) for value in filtered):
        return "REAL"
    return "TEXT"


class SQLiteStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        ensure_directory(db_path.parent)

    def write_tables(self, tables: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        archive_summary = {
            "archived_trade_date": None,
            "archived_row_count": 0,
        }
        with sqlite3.connect(self.db_path) as connection:
            connection.row_factory = sqlite3.Row
            for table_name, rows in tables.items():
                self._write_table(connection, table_name, rows)
            archive_summary = self._archive_previous_trade_day(connection)
            connection.commit()
        return archive_summary

    def _write_table(
        self,
        connection: sqlite3.Connection,
        table_name: str,
        rows: list[dict[str, Any]],
    ) -> None:
        connection.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        if not rows:
            connection.execute(f'CREATE TABLE "{table_name}" ("id" INTEGER)')
            return

        columns = list(rows[0].keys())
        column_types = {
            column: _infer_sql_type([row.get(column) for row in rows])
            for column in columns
        }
        ddl = ", ".join(
            f'"{column}" {column_types[column]}'
            for column in columns
        )
        connection.execute(f'CREATE TABLE "{table_name}" ({ddl})')

        placeholders = ", ".join("?" for _ in columns)
        insert_sql = (
            f'INSERT INTO "{table_name}" ('
            + ", ".join(f'"{column}"' for column in columns)
            + f") VALUES ({placeholders})"
        )
        payload = [
            [self._coerce_value(row.get(column)) for column in columns]
            for row in rows
        ]
        connection.executemany(insert_sql, payload)

    @staticmethod
    def _coerce_value(value: Any) -> Any:
        if isinstance(value, bool):
            return int(value)
        return value

    def _archive_previous_trade_day(
        self,
        connection: sqlite3.Connection,
    ) -> dict[str, Any]:
        self._ensure_archive_table(connection)

        latest_trade_date_row = connection.execute(
            """
            SELECT MAX(dt) AS latest_trade_date
            FROM daily_rank
            WHERE rank IS NOT NULL
            """
        ).fetchone()
        latest_trade_date = (
            latest_trade_date_row["latest_trade_date"]
            if latest_trade_date_row else None
        )
        if not latest_trade_date:
            return {"archived_trade_date": None, "archived_row_count": 0}

        archive_trade_date_row = connection.execute(
            """
            SELECT MAX(dt) AS archive_trade_date
            FROM daily_rank
            WHERE rank IS NOT NULL
              AND dt < ?
            """,
            (latest_trade_date,),
        ).fetchone()
        archive_trade_date = (
            archive_trade_date_row["archive_trade_date"]
            if archive_trade_date_row else None
        )
        if not archive_trade_date:
            return {"archived_trade_date": None, "archived_row_count": 0}

        top_rows = connection.execute(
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
                dr.status
            FROM daily_rank dr
            WHERE dr.dt = ?
              AND dr.rank IS NOT NULL
            ORDER BY dr.rank ASC
            """,
            (archive_trade_date,),
        ).fetchall()
        sector_rows = connection.execute(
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
            (archive_trade_date,),
        ).fetchall()

        connection.execute(
            """
            DELETE FROM dashboard_snapshot_archive
            WHERE archive_date = ?
            """,
            (archive_trade_date,),
        )

        created_at = datetime.now().isoformat(timespec="seconds")
        payload: list[tuple[Any, ...]] = []
        for row in top_rows:
            payload.append(
                (
                    archive_trade_date,
                    "strong_sample",
                    row["rank"],
                    row["stock_code"],
                    row["stock_name"],
                    row["sector"],
                    row["score"],
                    row["rank"],
                    row["rank_change"],
                    row["in_days"],
                    row["capital_days"],
                    row["status"],
                    None,
                    None,
                    None,
                    None,
                    None,
                    latest_trade_date,
                    created_at,
                )
            )

        for index, row in enumerate(sector_rows, start=1):
            payload.append(
                (
                    archive_trade_date,
                    "sector",
                    index,
                    None,
                    None,
                    row["sector"],
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    row["stock_count"],
                    row["avg_score"],
                    row["best_score"],
                    row["best_stock_code"],
                    row["best_stock_name"],
                    latest_trade_date,
                    created_at,
                )
            )

        if payload:
            connection.executemany(
                """
                INSERT INTO dashboard_snapshot_archive (
                    archive_date,
                    snapshot_type,
                    item_order,
                    stock_code,
                    stock_name,
                    sector,
                    score,
                    rank,
                    rank_change,
                    in_days,
                    capital_days,
                    status,
                    stock_count,
                    avg_score,
                    best_score,
                    best_stock_code,
                    best_stock_name,
                    source_trade_date,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                payload,
            )

        return {
            "archived_trade_date": archive_trade_date,
            "archived_row_count": len(payload),
        }

    @staticmethod
    def _ensure_archive_table(connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS dashboard_snapshot_archive (
                archive_date TEXT NOT NULL,
                snapshot_type TEXT NOT NULL,
                item_order INTEGER,
                stock_code TEXT,
                stock_name TEXT,
                sector TEXT,
                score REAL,
                rank INTEGER,
                rank_change INTEGER,
                in_days INTEGER,
                capital_days INTEGER,
                status TEXT,
                stock_count INTEGER,
                avg_score REAL,
                best_score REAL,
                best_stock_code TEXT,
                best_stock_name TEXT,
                source_trade_date TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
