"""Per-user aggregate counts. No task text or credentials are persisted."""
import sqlite3


class Totals:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS totals (id INTEGER PRIMARY KEY, created INTEGER, sent INTEGER)")
            self.db.execute("INSERT OR IGNORE INTO totals VALUES (1,0,0)")

    def read(self):
        return self.db.execute("SELECT created,sent FROM totals WHERE id=1").fetchone()

    def add(self, event):
        if event not in ("created","sent"):
            raise ValueError(event)
        with self.db:
            self.db.execute("UPDATE totals SET created=created+?,sent=sent+? WHERE id=1",
                            (event=="created",event=="sent"))

    def close(self):
        self.db.close()
