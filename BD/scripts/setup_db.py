import hashlib
import os
import uuid
from contextlib import contextmanager

import psycopg
from psycopg import sql

from app.db import SQL, connect

COMMENT_ONLY_REVISIONS = {
    1: ("4ba4d063b33aa2ae1af598c004dbd7cb378cb2a1769a10eb7c6ca58ade568b5f",
        "1a6606696e7d7a2eb68bfcb4c38dedb1dd17f2a184758da831386442827c0ce9"),
    2: ("c9c25b545ed9c83b9d402dbc883c12d2c132b4f81aaf523d9944ff6fc81103dd",
        "86f20a3d1035cb33c1aca1df5a27ea7315b226df62cc4aec222a102799388c7a"),
    3: ("0734bc028fb3fdae1b9568fb2527c823e5e66796c4efcb3d485f774e028c6040",
        "07d1175126e1556dab8fc48467961e8569b6ae5b35ab9e1e871554409aa4c1e4"),
    5: ("c9f259d95dae5e71bf51302338ae8b118068db9b2f17b569e44c6c5d2a670727",
        "1439de51717a2394ef2e032423cf0b5c73d54543011800739875eba4b222e3da"),
}


def admin(name=None, **options):
    return psycopg.connect(
        dbname=name or os.environ["PGDATABASE"],
        user=os.getenv("DB_ADMIN", "postgres"), password=os.environ["ADMIN_PASSWORD"],
        connect_timeout=8, options="-c timezone=Europe/Moscow -c search_path=rental,pg_catalog",
        **options,
    )


def bootstrap(name):
    with admin("postgres", autocommit=True) as db:
        db.execute("SELECT pg_advisory_lock(91350424)")
        for role, flags in [("virazh_owner", "NOLOGIN"), ("virazh_app", "LOGIN")]:
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                command = sql.SQL("CREATE ROLE {} " + flags + " NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
                    sql.Identifier(role))
                if role == "virazh_app":
                    command += sql.SQL(" PASSWORD {}").format(sql.Literal(os.environ["APP_PASSWORD"]))
                db.execute(command)
        if not db.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    with admin(name) as db:
        identifier = sql.Identifier(name)
        db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(identifier))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO virazh_app").format(identifier))
        db.execute(sql.SQL("GRANT TEMPORARY ON DATABASE {} TO virazh_owner").format(identifier))
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        db.execute("CREATE SCHEMA IF NOT EXISTS rental AUTHORIZATION virazh_owner")
        db.execute("CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public")


def migrate(name, seed=True, limit=999, anchor=None, before_rules=None):
    with admin(name, autocommit=True) as db:
        db.execute("SELECT pg_advisory_lock(91350425)")
        db.execute("SET ROLE virazh_owner")
        db.execute("SET search_path=rental,public")
        db.execute("ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC")
        db.execute("""CREATE TABLE IF NOT EXISTS schema_versions (
            version int PRIMARY KEY, checksum text NOT NULL, installed_at timestamptz NOT NULL DEFAULT now())""")
        for path in sorted((SQL / "migrations").glob("*.sql")):
            version = int(path.name.split("_")[0])
            if version > limit:
                break
            script = path.read_text(encoding="utf-8")
            digest = hashlib.sha256(script.encode()).hexdigest()
            row = db.execute("SELECT checksum FROM schema_versions WHERE version=%s", (version,)).fetchone()
            if row:
                if row[0] != digest and (row[0],digest) != COMMENT_ONLY_REVISIONS.get(version):
                    raise RuntimeError(f"Изменилась применённая миграция {path.name}. Добавьте новую.")
                continue
            with db.transaction():
                db.execute(script)
                if seed and version == 1:
                    if anchor:
                        db.execute("SELECT set_config('virazh.anchor', %s, true)", (anchor,))
                    db.execute((SQL / "seed.sql").read_text(encoding="utf-8"))
                if version == 2 and before_rules:
                    before_rules(db)
                db.execute("INSERT INTO schema_versions(version,checksum) VALUES (%s,%s)", (version, digest))
            print("Применена", path.name)


@contextmanager
def temporary_db():
    name = "virazh_check_" + uuid.uuid4().hex
    bootstrap(name)
    try:
        yield name
    finally:
        with admin("postgres", autocommit=True) as db:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def main():
    name = os.environ["PGDATABASE"]
    if name in ("postgres", "template0", "template1"):
        raise ValueError("Нужна отдельная база проекта")
    bootstrap(name)
    migrate(name, os.getenv("SEED_DEMO", "1") == "1", anchor=os.getenv("SEED_ANCHOR"))
    with connect(name) as db:
        print("Подключение приложения:", db.execute(
            "SELECT current_user, count(*) AS bookings FROM bookings").fetchone())


if __name__ == "__main__":
    main()
