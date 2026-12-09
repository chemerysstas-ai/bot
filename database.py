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
        with conn:
            cursor = conn.execute(
                """
                UPDATE expenses
                SET category = ?
                WHERE id = ? AND user_id = ?
                """,
                (new_category, expense_id, user_id),
            )
            return cursor.rowcount > 0


def delete_expense(expense_id: int, user_id: int) -> bool:
    with closing(get_connection()) as conn:
        with conn:
            cursor = conn.execute(
                """
                DELETE FROM expenses
                WHERE id = ? AND user_id = ?
                """,
                (expense_id, user_id),
            )
            return cursor.rowcount > 0


def get_monthly_summary(user_id: int, year: int, month: int) -> dict:
    month_prefix = f"{year:04d}-{month:02d}"
    with closing(get_connection()) as conn:
        total_row = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt
            FROM expenses
            WHERE user_id = ? AND substr(expense_date, 1, 7) = ?
            """,
            (user_id, month_prefix),
        ).fetchone()

        categories = conn.execute(
            """
            SELECT category, SUM(amount) AS total, COUNT(*) AS cnt
            FROM expenses
            WHERE user_id = ? AND substr(expense_date, 1, 7) = ?
            GROUP BY category
            ORDER BY total DESC
            """,
            (user_id, month_prefix),
        ).fetchall()

        items = conn.execute(
            """
            SELECT id, amount, category, description, expense_date
            FROM expenses
            WHERE user_id = ? AND substr(expense_date, 1, 7) = ?
            ORDER BY expense_date DESC, id DESC
            LIMIT 15
            """,
            (user_id, month_prefix),
        ).fetchall()

    return {
        "total": float(total_row["total"]),
        "count": int(total_row["cnt"]),
        "by_category": [dict(row) for row in categories],
        "items": [dict(row) for row in items],
    }


def get_total_summary(user_id: int) -> dict:
    with closing(get_connection()) as conn:
        total_row = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt
            FROM expenses
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

        categories = conn.execute(
            """
            SELECT category, SUM(amount) AS total, COUNT(*) AS cnt
            FROM expenses
            WHERE user_id = ?
            GROUP BY category
            ORDER BY total DESC
            """,
            (user_id,),
        ).fetchall()

        months = conn.execute(
            """
            SELECT substr(expense_date, 1, 7) AS ym, SUM(amount) AS total, COUNT(*) AS cnt
            FROM expenses
            WHERE user_id = ?
            GROUP BY ym
            ORDER BY ym DESC
            """,
            (user_id,),
        ).fetchall()

    return {
        "total": float(total_row["total"]),
        "count": int(total_row["cnt"]),
        "by_category": [dict(row) for row in categories],
        "by_month": [dict(row) for row in months],
    }


def get_recent_expenses(user_id: int, limit: int = 10) -> list[dict]:
    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT id, amount, category, description, expense_date
            FROM expenses
            WHERE user_id = ?
            ORDER BY expense_date DESC, id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def get_all_expenses(user_id: int) -> list[dict]:
    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT id, expense_date, category, amount, description
            FROM expenses
            WHERE user_id = ?
            ORDER BY expense_date ASC, id ASC
            """,
            (user_id,),
        ).fetchall()
    return [dict(row) for row in rows]
