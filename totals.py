"""Per-user aggregate counts. No task text or credentials are persisted."""

import sqlite3


class Totals:
    """Track successful renders independently from acknowledged uploads."""

    def __init__(self, path):
        """Open the per-user SQLite database at path and initialize its single row."""
        self.db = sqlite3.connect(path)
        with self.db:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS totals (id INTEGER PRIMARY KEY, created INTEGER, sent INTEGER)"
            )
            self.db.execute("INSERT OR IGNORE INTO totals VALUES (1,0,0)")

    def read(self):
        """Return lifetime counts in (created, sent) order."""
        return self.db.execute("SELECT created,sent FROM totals WHERE id=1").fetchone()

    def add(self, event):
        """Increment one counter for a created or sent event in a transaction."""
        if event not in ("created", "sent"):
            raise ValueError(event)
        with self.db:
            self.db.execute(
                "UPDATE totals SET created=created+?,sent=sent+? WHERE id=1",
                (event == "created", event == "sent"),
            )

    def close(self):
        """Release the database connection on the thread that opened it."""
        self.db.close()
