"""Connection to the class SQLite database.

Searches, reports, and other reads use a read-only connection.
Routes that create or update records use a writable transaction.
The schema is left as supplied. Foreign keys are checked on every connection.
"""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

# The database file sits next to app.py unless LAST_RESORT_DB points at a copy.
DEFAULT_DATABASE_PATH = Path(__file__).resolve().parent / "last_resort_v3.db"


def database_path():
    """Return the SQLite file this process should open."""
    override = os.environ.get("LAST_RESORT_DB", "").strip()
    if override:
        return Path(override)
    return DEFAULT_DATABASE_PATH


def get_connection():
    """Open the database for reading and turn foreign key checks on.

    mode=ro and query_only refuse writes. Close the connection when finished.
    """
    path = database_path().resolve().as_posix()
    uri = "file:" + quote(path, safe="/:") + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA query_only = ON")
    return connection


@contextmanager
def transaction():
    """Open a writable transaction and commit it only if the block finishes.

    The write lock is taken immediately so a later availability check and the
    inserts that follow it cannot be split by another save. Any error rolls
    the whole transaction back and the connection is closed.
    """
    connection = sqlite3.connect(database_path())
    connection.row_factory = sqlite3.Row
    connection.isolation_level = None
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.execute("COMMIT")
    except Exception:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        connection.close()


def check_connection():
    """Read two facts so we can tell the file opened correctly.

    This runs a SELECT only. It does not insert, update, or delete.
    """
    connection = get_connection()
    try:
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        hotels = connection.execute(
            "SELECT hotelName FROM Hotel ORDER BY hotelID"
        ).fetchall()
        table_count = connection.execute(
            """
            SELECT COUNT(*)
            FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            """
        ).fetchone()[0]
    finally:
        connection.close()

    return {
        "path": str(database_path()),
        "foreign_keys": foreign_keys,
        "tables": table_count,
        "hotels": [row["hotelName"] for row in hotels],
    }
