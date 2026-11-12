"""Start the backend on http://localhost:8000 for local development.

    python scripts/dev_backend.py            PostgreSQL from ai-hq/.env (run `docker compose up -d` first);
                                             applies pending Alembic migrations, then starts the API.
    python scripts/dev_backend.py --sqlite   No-Docker preview: stores everything in ai-hq/data/dev.sqlite3.
                                             Same code and features; vectors are compared in Python instead
                                             of pgvector. Meant for trying the system, not for real use.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sqlite", action="store_true", help="use a local SQLite file instead of PostgreSQL")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if not (ROOT / ".env").exists():
        sys.exit("ai-hq/.env is missing. Run:  python scripts/setup_env.py")

    if args.sqlite:
        data = ROOT / "data"
        data.mkdir(exist_ok=True)
        os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{(data / 'dev.sqlite3').as_posix()}"
        print("[dev] SQLite preview mode: ai-hq/data/dev.sqlite3 (PostgreSQL is not used)")
    else:
        print("[dev] applying database migrations (alembic upgrade head)")
        result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND)
        if result.returncode != 0:
            sys.exit(
                "Could not migrate the database. Is PostgreSQL running (docker compose up -d)?\n"
                "To try the system without Docker:  python scripts/dev_backend.py --sqlite"
            )

    import uvicorn

    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    uvicorn.run("app.main:app", host="127.0.0.1", port=args.port, log_level="info")


if __name__ == "__main__":
    main()
