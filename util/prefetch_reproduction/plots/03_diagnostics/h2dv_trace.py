"""Read live SQLite DUCB windows; retain read support for archived CSV runs."""
import csv
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3


@contextmanager
def connect(run):
    conn = sqlite3.connect((Path(run) / 'h2dv.sqlite').resolve().as_uri() + '?mode=ro',
                           uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def read_windows(run):
    run = Path(run)
    if (run / 'h2dv.sqlite').exists():
        with connect(run) as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='windows'").fetchone():
                return []
            return [dict(r) for r in conn.execute('SELECT * FROM windows ORDER BY window')]
    path = run / 'h2dv-windows.csv'
    if path.exists():
        with path.open() as stream:
            return list(csv.DictReader(stream))
    return []


def read_summary(run):
    run = Path(run)
    if (run / 'h2dv.sqlite').exists():
        with connect(run) as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='summary'").fetchone():
                return None
            row = conn.execute('SELECT json FROM summary WHERE id=1').fetchone()
            return json.loads(row[0]) if row else None
    path = run / 'h2dv-summary.json'
    return json.loads(path.read_text()) if path.exists() else None
