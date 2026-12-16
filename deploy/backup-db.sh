#!/usr/bin/env bash
# Host-side online snapshot of the live SQLite file mounted by velvet at /data.
set -euo pipefail
umask 077
python3 - <<'PY'
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

source = Path(os.environ.get("TIPSY_DB_PATH", "/opt/velvet/data/tipsy_rp.db")).resolve(strict=True)
directory = source.parent / "backups"
directory.mkdir(mode=0o700, exist_ok=True)
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
snapshot = directory / f"tipsy_rp_{stamp}.db"
temp = snapshot.with_suffix(".partial")
try:
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as live:
        with closing(sqlite3.connect(temp)) as backup:
            live.backup(backup, pages=256, sleep=0.1)
            backup.execute("PRAGMA journal_mode=DELETE")
            if backup.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("SQLite snapshot failed quick_check")
    temp.replace(snapshot)
finally:
    temp.unlink(missing_ok=True)

cutoff = time.time() - 14 * 86400
for old in directory.glob("tipsy_rp_*.db"):
    if old.is_file() and old.stat().st_mtime < cutoff:
        old.unlink()
print(snapshot)
PY
