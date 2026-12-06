"""SQLite persistence for outreach records and sourced founder contacts."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "proofr_outreach.db"


def connect():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row

    conn.execute("""
        CREATE TABLE IF NOT EXISTS outreach (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            founder TEXT NOT NULL,
            company TEXT NOT NULL,
            email TEXT,
            subject TEXT,
            body TEXT,
            status TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            notes TEXT DEFAULT ''
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS founder_contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            founder TEXT NOT NULL,
            company TEXT NOT NULL,
            email TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_type TEXT NOT NULL,
            mx_status TEXT NOT NULL,
            checked_at TEXT NOT NULL,
            UNIQUE(founder, company)
        )
    """)

    conn.commit()
    return conn


def save_outreach(
    founder,
    company,
    email,
    subject,
    body,
    status,
    notes="",
):
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO outreach(
                founder, company, email, subject, body,
                status, updated_at, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                founder,
                company,
                email,
                subject,
                body,
                status,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                notes,
            ),
        )


def load_outreach():
    with connect() as conn:
        return conn.execute("""
            SELECT id, founder, company, email, subject,
                   status, updated_at, notes
            FROM outreach
            ORDER BY id DESC
        """).fetchall()


def save_founder_contact(
    founder,
    company,
    email,
    source_url,
    source_type,
    mx_status,
):
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with connect() as conn:
        conn.execute("""
            INSERT INTO founder_contacts(
                founder, company, email, source_url,
                source_type, mx_status, checked_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(founder, company) DO UPDATE SET
                email=excluded.email,
                source_url=excluded.source_url,
                source_type=excluded.source_type,
                mx_status=excluded.mx_status,
                checked_at=excluded.checked_at
        """, (
            founder,
            company,
            email,
            source_url,
            source_type,
            mx_status,
            checked_at,
        ))


def get_founder_contact(founder, company):
    with connect() as conn:
        row = conn.execute(
            """
            SELECT *
            FROM founder_contacts
            WHERE founder=? AND company=?
            """,
            (founder, company),
        ).fetchone()

        return dict(row) if row else None


def load_founder_contacts():
    with connect() as conn:
        return conn.execute("""
            SELECT founder, company, email, source_url,
                   source_type, mx_status, checked_at
            FROM founder_contacts
            ORDER BY company
        """).fetchall()


def update_outreach(rows):
    with connect() as conn:
        for row in rows:
            conn.execute(
                """
                UPDATE outreach
                SET status=?, notes=?, updated_at=?
                WHERE id=?
                """,
                (
                    row["status"],
                    row["notes"],
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    int(row["id"]),
                ),
            )