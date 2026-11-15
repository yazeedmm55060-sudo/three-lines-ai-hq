"""Preflight check for THREE LINES AI HQ. Read-only: it changes nothing.

    backend\\.venv\\Scripts\\python.exe scripts\\doctor.py            (from the ai-hq folder)
    backend\\.venv\\Scripts\\python.exe scripts\\doctor.py --test-key  also checks the API key with one
                                                                     free call (lists models; no tokens used)

Secrets are never printed: only whether they are set and look well-formed."""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
OK, WARN, FAIL = "OK  ", "WARN", "FAIL"
results: list[tuple[str, str, str]] = []


def report(status: str, item: str, detail: str = "") -> None:
    results.append((status, item, detail))
    print(f"[{status}] {item}" + (f"  - {detail}" if detail else ""))


def run(cmd: list[str], timeout: int = 20) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return 127, type(exc).__name__
    out = (p.stdout + p.stderr).decode("utf-8", "replace").replace("\x00", "")
    return p.returncode, out.strip()


def read_env() -> dict[str, str]:
    env: dict[str, str] = {}
    path = ROOT / ".env"
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def port_owner(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def free_ram_gb() -> float | None:
    if os.name != "nt":
        return None

    class MS(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    m = MS()
    m.dwLength = ctypes.sizeof(MS)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.ullAvailPhys / 1024**3


def check_platform() -> None:
    print("\n== Platform ==")
    code, out = run(["wsl.exe", "--status"])
    if code == 0 and out:
        report(OK, "WSL installed", out.splitlines()[0][:80])
    else:
        report(FAIL, "WSL 2 not installed", "Run in an Administrator PowerShell: wsl --install --no-distribution, then restart")
    wslconfig = Path.home() / ".wslconfig"
    if wslconfig.exists() and re.search(r"(?im)^\s*memory\s*=", wslconfig.read_text(encoding="utf-8", errors="replace")):
        report(OK, "Docker memory limit set in .wslconfig")
    else:
        report(WARN, "No memory limit in %USERPROFILE%\\.wslconfig", "WSL may take up to half the RAM; add [wsl2] memory=2GB")
    if not shutil.which("docker"):
        report(FAIL, "Docker not installed", "Install Docker Desktop, then start it")
        return
    code, out = run(["docker", "info", "--format", "{{.ServerVersion}}"])
    if code != 0:
        report(FAIL, "Docker installed but the engine is not running", "Start Docker Desktop and wait for 'Engine running'")
        return
    report(OK, "Docker engine running", f"server {out}")
    code, out = run(["docker", "compose", "version", "--short"])
    report(OK if code == 0 else FAIL, "Docker Compose v2", out if code == 0 else "missing")
    code, out = run(["docker", "compose", "-f", str(ROOT / "docker-compose.yml"), "ps", "--format", "{{.Name}} {{.State}} {{.Health}}"])
    if code == 0 and "aihq-postgres" in out:
        report(OK if "running" in out else WARN, "Container aihq-postgres", out.splitlines()[0])
    else:
        report(WARN, "Container aihq-postgres not created yet", "Phase 2 starts it: docker compose up -d --wait")


def check_env() -> dict[str, str]:
    print("\n== Configuration (ai-hq/.env; values are never shown) ==")
    env = read_env()
    if not env:
        report(FAIL, ".env missing", "Run: python scripts/setup_env.py")
        return env
    for key in ("SECRET_KEY", "POSTGRES_PASSWORD", "DATABASE_URL"):
        report(OK if env.get(key) else FAIL, f"{key} set" if env.get(key) else f"{key} empty")
    if len(env.get("SECRET_KEY", "")) < 32:
        report(FAIL, "SECRET_KEY shorter than 32 characters")
    url = env.get("DATABASE_URL", "")
    if url.startswith("postgresql") and env.get("POSTGRES_PASSWORD") and env["POSTGRES_PASSWORD"] not in url:
        report(FAIL, "DATABASE_URL password differs from POSTGRES_PASSWORD", "The backend could not log in to PostgreSQL")
    key = env.get("ANTHROPIC_API_KEY", "")
    if not key:
        report(FAIL, "ANTHROPIC_API_KEY empty", "Agents cannot run. Add your key to ai-hq/.env (never paste it in a chat)")
    elif not key.startswith("sk-ant-"):
        report(WARN, "ANTHROPIC_API_KEY set but does not start with sk-ant-", "Check for a copy/paste mistake or extra quotes")
    elif key != key.strip().strip('"').strip("'"):
        report(WARN, "ANTHROPIC_API_KEY has quotes or spaces around it", "Remove them")
    else:
        report(OK, "ANTHROPIC_API_KEY set", f"length {len(key)}")
    report(OK if env.get("OPENAI_API_KEY") else WARN, "OPENAI_API_KEY " + ("set" if env.get("OPENAI_API_KEY") else "empty (optional)"))
    mode = env.get("ODOO_MODE", "mock")
    report(OK, f"ODOO_MODE={mode}", "demo data" if mode == "mock" else "live server")
    if env.get("ODOO_ALLOW_WRITE", "false").lower() == "true":
        report(WARN, "ODOO_ALLOW_WRITE=true", "Approved changes will be written to Odoo")
    return env


async def check_database(env: dict[str, str]) -> None:
    print("\n== Database ==")
    url = env.get("DATABASE_URL", "")
    if not url.startswith("postgresql"):
        report(WARN, "DATABASE_URL is not PostgreSQL", url.split("://")[0])
        return
    if not port_owner(5432):
        report(FAIL, "Nothing listens on localhost:5432", "Start PostgreSQL: docker compose up -d --wait")
        return
    try:
        import asyncpg
    except ImportError:
        report(FAIL, "asyncpg not installed in the backend venv")
        return
    dsn = url.replace("postgresql+asyncpg://", "postgresql://")
    try:
        conn = await asyncio.wait_for(asyncpg.connect(dsn), timeout=8)
    except Exception as exc:  # noqa: BLE001 - report any connection failure plainly
        report(FAIL, "Cannot log in to PostgreSQL", type(exc).__name__)
        return
    try:
        version = await conn.fetchval("SHOW server_version")
        report(OK, "PostgreSQL reachable", f"version {version}")
        ext = await conn.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        report(OK if ext else FAIL, "pgvector extension " + (f"installed ({ext})" if ext else "missing"))
        has_alembic = await conn.fetchval("SELECT to_regclass('public.alembic_version') IS NOT NULL")
        rev = await conn.fetchval("SELECT version_num FROM alembic_version") if has_alembic else None
        report(OK if rev else WARN, "Migrations " + (f"applied (revision {rev})" if rev else "not applied yet"),
               "" if rev else "Phase 2 runs: alembic upgrade head")
    finally:
        await conn.close()


def check_local() -> None:
    print("\n== Local installation ==")
    py = BACKEND / ".venv" / "Scripts" / "python.exe"
    report(OK if py.exists() else FAIL, "Backend virtual environment", str(py.relative_to(ROOT)))
    nm = ROOT / "frontend" / "node_modules"
    report(OK if nm.exists() else FAIL, "Frontend packages installed" if nm.exists() else "Run: cd frontend && npm install")
    for port, name in ((3000, "interface"), (8000, "backend"), (5432, "PostgreSQL")):
        busy = port_owner(port)
        report(OK, f"Port {port} ({name})", "in use (running?)" if busy else "free")
    ram = free_ram_gb()
    if ram is not None:
        report(OK if ram >= 2.5 else WARN, f"Free RAM {ram:.1f} GB", "" if ram >= 2.5 else
               "Close other programs: Docker + backend + interface + the local model need about 2.5 GB")


async def test_key(env: dict[str, str]) -> None:
    print("\n== API key test (one free call) ==")
    if not env.get("ANTHROPIC_API_KEY"):
        report(FAIL, "Skipped: ANTHROPIC_API_KEY is empty")
        return
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=env["ANTHROPIC_API_KEY"], max_retries=1, timeout=20)
    try:
        ids = [m.id async for m in client.models.list(limit=50)]
    except anthropic.AuthenticationError:
        report(FAIL, "Anthropic rejected the key", "Create a new key in console.anthropic.com")
        return
    except anthropic.PermissionDeniedError:
        report(FAIL, "The key has no permission to list models")
        return
    except anthropic.APIConnectionError:
        report(FAIL, "Cannot reach api.anthropic.com", "Check the internet connection or proxy")
        return
    except anthropic.APIStatusError as exc:
        report(FAIL, f"Anthropic API error {exc.status_code}")
        return
    wanted = env.get("ANTHROPIC_DEFAULT_MODEL", "claude-opus-5-5")
    report(OK, f"Key accepted, {len(ids)} models visible")
    report(OK if wanted in ids else WARN, f"Default model {wanted} " + ("available" if wanted in ids else "not in the list"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only preflight check.")
    parser.add_argument("--test-key", action="store_true", help="validate the Anthropic key with a free models.list call")
    args = parser.parse_args()
    check_platform()
    env = check_env()
    check_local()
    asyncio.run(check_database(env))
    if args.test_key:
        asyncio.run(test_key(env))
    fails = sum(1 for s, _, _ in results if s == FAIL)
    warns = sum(1 for s, _, _ in results if s == WARN)
    print(f"\n{fails} blocking problem(s), {warns} warning(s).")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
