"""Nightly backup (AC-18): python scripts/backup.py [--out DIR]. Schedule it with cron or Task Scheduler."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.backup import run_cli  # noqa: E402

if __name__ == "__main__":
    run_cli("backup")
