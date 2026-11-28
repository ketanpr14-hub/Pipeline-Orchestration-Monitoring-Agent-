"""Puts the healthy Black Friday database back, whatever state it is in.

    python data/reset.py

This is the demo's "rerun": it restores a pristine copy (data/.healthy.duckdb) over
data/rivelle.duckdb in one atomic step, so the app never sees a half-built file.
It takes well under a second. The pristine copy is (re)built automatically the first time,
and whenever the generator, db.py or the SQL files change.
"""

import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402
import generate_data  # noqa: E402

SOURCES = [Path(generate_data.__file__), Path(db.__file__)] + [db.SQL_DIR / name for name in db.PIPELINE]


def snapshot_is_stale():
    if not db.SNAPSHOT_PATH.exists():
        return True
    built = db.SNAPSHOT_PATH.stat().st_mtime
    return any(source.stat().st_mtime > built for source in SOURCES)


def reset():
    if snapshot_is_stale():
        generate_data.build(db.SNAPSHOT_PATH)

    tmp = db.DB_PATH.with_name(db.DB_PATH.name + ".restoring")
    shutil.copyfile(db.SNAPSHOT_PATH, tmp)
    Path(f"{db.DB_PATH}.wal").unlink(missing_ok=True)  # never replay a broken session onto a clean file
    os.replace(tmp, db.DB_PATH)

    with db.connect(read_only=True) as con:
        return con.execute("SELECT count(*) FROM orders WHERE order_time::DATE = $d", {"d": db.TODAY}).fetchone()[0]


if __name__ == "__main__":
    started = time.perf_counter()
    rows = reset()
    print(f"Reset: healthy database restored in {time.perf_counter() - started:.1f}s. Today's orders: {rows:,}.")
