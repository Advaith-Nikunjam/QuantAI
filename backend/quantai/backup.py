"""Consistent SQLite backup, no overwrite. Restore only to an unused path."""
import argparse,sqlite3,os
from pathlib import Path
from .config import Config

def copy_database(source,dest):
    source=Path(source);dest=Path(dest)
    if not source.is_file():raise ValueError("Source database missing")
    if source.resolve()==dest.resolve():raise ValueError("Paths must differ")
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
    try:
        with sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True) as src, sqlite3.connect(dest) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0]!="ok":raise ValueError("Integrity check failed")
            if not dst.execute("SELECT 1 FROM sqlite_master WHERE name='ledger'").fetchone():raise ValueError("Not a QuantAI database")
    except Exception:
        dest.unlink(missing_ok=True);raise
    return dest

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["backup","restore"]);p.add_argument("path");p.add_argument("--destination")
    a=p.parse_args()
    if a.action=="backup":print(copy_database(Config().db,a.path))
    else:
        if not a.destination:p.error("Restore requires --destination pointing to a new database")
        print(copy_database(a.path,a.destination))
