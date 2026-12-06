"""Restore test (AC-18): python scripts/restore_verify.py backups/<folder> [--target-url postgresql+asyncpg://.../scratch]."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.backup import run_cli  # noqa: E402

if __name__ == "__main__":
    run_cli("restore")
