"""Run the SQL pipeline: raw CSV -> DuckDB warehouse -> exported marts."""
from __future__ import annotations

import os
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
SQL_FILES = ["sql/01_staging.sql", "sql/02_marts.sql"]
EXPORT = ROOT / "outputs" / "marts"


def main() -> duckdb.DuckDBPyConnection:
    os.chdir(ROOT)  # SQL uses project-relative paths
    EXPORT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(ROOT / "warehouse.duckdb"))
    for f in SQL_FILES:
        con.execute((ROOT / f).read_text())
        print(f"ran {f}")

    tables = con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='marts' ORDER BY 1"
    ).fetchall()
    for (t,) in tables:
        if t == "fct_session_funnel":
            continue  # row-level fact, kept in the warehouse only
        con.execute(f"COPY marts.{t} TO '{EXPORT / (t + '.csv')}' (HEADER)")
        print(f"\n=== marts.{t} ===")
        print(con.execute(f"SELECT * FROM marts.{t} LIMIT 20").df().to_string(index=False))
    return con


if __name__ == "__main__":
    main()
