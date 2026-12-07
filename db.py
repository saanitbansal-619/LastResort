"""Connection to the class SQLite database.

The file next to app.py is opened read-only. Nothing in this project
inserts, updates, or deletes rows, and the schema is left as supplied.
"""

import sqlite3
from pathlib import Path
from urllib.parse import quote

# The database file sits next to app.py. The path is not hard-coded.
DATABASE_PATH = Path(__file__).resolve().parent / "last_resort_v3.db"


def get_connection():
    """Open last_resort_v3.db for reading and turn foreign key checks on.

    SQLite leaves foreign keys off until each connection asks for them.
    mode=ro refuses writes even if a later statement asks for one.
    Close the connection when you are finished with it.
    """
    path = DATABASE_PATH.resolve().as_posix()
    uri = "file:" + quote(path, safe="/:") + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA query_only = ON")
    return connection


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
        "path": str(DATABASE_PATH),
        "foreign_keys": foreign_keys,
        "tables": table_count,
        "hotels": [row["hotelName"] for row in hotels],
    }
