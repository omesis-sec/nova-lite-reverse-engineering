"""Durable, single-threaded SQLite sample storage."""

from pathlib import Path
import sqlite3

from .model import Reading


class Store:
    def __init__(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS readings ("
            "ts REAL PRIMARY KEY NOT NULL, "
            "percent INTEGER NOT NULL CHECK (percent BETWEEN 0 AND 100), "
            "charging INTEGER NOT NULL)"
        )
        self._db.commit()

    def add(self, reading: Reading) -> None:
        if not 0 <= reading.percent <= 100:
            raise ValueError("percent must be between 0 and 100")
        with self._db:
            self._db.execute(
                "INSERT INTO readings VALUES (?, ?, ?) "
                "ON CONFLICT(ts) DO UPDATE SET "
                "percent=excluded.percent, charging=excluded.charging",
                (reading.ts, reading.percent, int(reading.charging)),
            )

    def readings(
        self, since: float | None = None, until: float | None = None
    ) -> list[Reading]:
        """Read samples in timestamp order, with inclusive bounds."""
        clauses: list[str] = []
        values: list[float] = []
        if since is not None:
            clauses.append("ts >= ?")
            values.append(since)
        if until is not None:
            clauses.append("ts <= ?")
            values.append(until)
        query = "SELECT ts, percent, charging FROM readings"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY ts"
        return [Reading(ts, percent, bool(charging))
                for ts, percent, charging in self._db.execute(query, values)]

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
