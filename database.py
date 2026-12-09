import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).parent / "expenses.db"


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(get_connection()) as conn:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    expense_date TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_expenses_user_date
                ON expenses (user_id, expense_date)
                """
            )


def add_expense(
    user_id: int,
    amount: float,
    category: str,
    description: str = "",
    expense_date: Optional[date] = None,
) -> int:
    target_date = (expense_date or date.today()).isoformat()
    now_iso = datetime.now().isoformat(timespec="seconds")
    with closing(get_connection()) as conn:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO expenses (user_id, amount, category, description, expense_date, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, round(amount, 2), category, description.strip(), target_date, now_iso),
            )
            return int(cursor.lastrowid)


def update_expense_category(expense_id: int, user_id: int, new_category: str) -> bool:
    with closing(get_connection()) as conn:
