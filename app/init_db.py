"""Initialize a fresh Railway PostgreSQL database before starting the web service."""
from pathlib import Path

from app.store import connect


if __name__ == "__main__":
    with connect() as db:
        for schema in ("postgres", "marketplace"):
            db.execute(Path(f"sql/{schema}.sql").read_text(encoding="utf-8"))
