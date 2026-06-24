"""Clean the dev SQLite DB."""
import os
import sqlite3

for p in ["data/app.db", "app.db"]:
    if not os.path.exists(p):
        continue
    conn = sqlite3.connect(p)
    for tbl in (
        "model_configs",
        "model_providers",
        "health_check",
        "novel_chapters",
        "novels",
    ):
        try:
            cur = conn.execute(f"DELETE FROM {tbl}")
            print("cleared", tbl, cur.rowcount)
        except Exception as exc:  # noqa: BLE001
            print("skip", tbl, exc)
    conn.commit()
    conn.close()