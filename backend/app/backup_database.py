"""Consistent SQLite backup; does not copy credentials or change source data."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from sqlalchemy.engine import make_url
from app.config import get_settings


def backup(source: Path, target: Path):
    if source.resolve() == target.resolve():
        raise ValueError('Backup destination must differ from source')
    if not source.is_file() or target.exists():
        raise ValueError('Source must exist and destination must be new')
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as original:
        with sqlite3.connect(target) as copy:
            original.backup(copy)
            if copy.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup integrity check failed')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    url = make_url(get_settings().database_url)
    if url.get_backend_name() != 'sqlite':
        parser.error('This helper supports SQLite only')
    target = args.output or Path('../backups') / f'console-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.sqlite3'
    print(backup(Path(url.database), target).resolve())
