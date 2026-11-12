"""Create ai-hq/.env with freshly generated secrets.

    python scripts/setup_env.py

Nothing is printed except what was done. An existing .env is never overwritten: missing
keys are appended, existing values are left exactly as they are."""
from __future__ import annotations

import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"
EXAMPLE = ROOT / ".env.example"


def parse(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def main() -> None:
    example = EXAMPLE.read_text(encoding="utf-8")
    if not ENV.exists():
        pg_password = secrets.token_urlsafe(24)
        text = example.replace("SECRET_KEY=", f"SECRET_KEY={secrets.token_urlsafe(48)}", 1)
        text = text.replace("POSTGRES_PASSWORD=", f"POSTGRES_PASSWORD={pg_password}", 1)
        text = text.replace(
            "DATABASE_URL=", f"DATABASE_URL=postgresql+asyncpg://aihq:{pg_password}@localhost:5432/aihq", 1
        )
        ENV.write_text(text, encoding="utf-8")
        print(f"Created {ENV} with a new SECRET_KEY and database password.")
        print("Add ANTHROPIC_API_KEY and/or OPENAI_API_KEY to it yourself.")
        return
    current = parse(ENV.read_text(encoding="utf-8"))
    additions = []
    if not current.get("SECRET_KEY"):
        additions.append(f"SECRET_KEY={secrets.token_urlsafe(48)}")
    for key, value in parse(example).items():
        if key not in current and key not in ("SECRET_KEY",):
            additions.append(f"{key}={value}")
    if additions:
        with ENV.open("a", encoding="utf-8") as f:
            f.write("\n# added by setup_env.py\n" + "\n".join(additions) + "\n")
        print(f"Added {len(additions)} missing setting(s) to {ENV}. Existing values were not changed.")
    else:
        print(f"{ENV} already has every setting. Nothing changed.")


if __name__ == "__main__":
    main()
