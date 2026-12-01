import os
from pathlib import Path

import duckdb

DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / ".data" / "store.duckdb"


def connect(path: Path | str | None = None, *, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    db_path = Path(path or os.environ.get("ANALYTICS_DB_PATH") or DEFAULT_DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path), read_only=read_only)
