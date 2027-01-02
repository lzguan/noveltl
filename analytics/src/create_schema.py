from pathlib import Path

import duckdb

from .connection import connect

sql_file_path = Path(__file__).parent / "sql" / "create_tables.sql"


def create_schema(con: duckdb.DuckDBPyConnection):
    with open(sql_file_path, "r") as f:
        sql_script = f.read()
    con.execute(sql_script)
    con.execute("ALTER TABLE reader_feedback ADD COLUMN IF NOT EXISTS external_id TEXT")


if __name__ == "__main__":
    con = connect()
    create_schema(con)
