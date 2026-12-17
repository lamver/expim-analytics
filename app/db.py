"""Подключение к SQLite, создание схемы и заполнение данными."""
import os
import re
import sqlite3
from pathlib import Path

from .seed import DATASETS, rub, seed  # noqa: F401  (rub используется в API)

APP_DIR = Path(__file__).parent
DB_PATH = os.environ.get("DB_PATH", str(APP_DIR.parent / "data.db"))
DEFAULT_DATASET = os.environ.get("DATASET", "task")


def connect(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def load_queries() -> dict[str, str]:
    text = (APP_DIR / "reports.sql").read_text(encoding="utf-8")
    parts = re.split(r"^-- name: (\w+)\s*$", text, flags=re.M)
    return {parts[i]: parts[i + 1].strip().rstrip(";") for i in range(1, len(parts), 2)}


QUERIES = load_queries()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript((APP_DIR / "schema.sql").read_text(encoding="utf-8"))
    conn.execute("CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


def current_dataset(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM app_meta WHERE key = 'dataset'").fetchone()
    return row[0] if row else DEFAULT_DATASET


def reset(conn: sqlite3.Connection, dataset: str | None = None) -> None:
    from .fifo import recalc_fifo

    dataset = dataset if dataset in DATASETS else current_dataset(conn)
    for t in ["fifo_allocations", "expenses", "sales", "purchases", "marketplace_listings",
              "products", "marketplaces", "raw_events"]:
        conn.execute(f"DROP TABLE IF EXISTS {t}")
    init_schema(conn)
    seed(conn, dataset)
    recalc_fifo(conn)
    conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES ('dataset', ?)", (dataset,))
    conn.commit()


def ensure_db(conn: sqlite3.Connection) -> None:
    init_schema(conn)
    if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
        reset(conn, DEFAULT_DATASET)
