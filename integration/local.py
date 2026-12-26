"""Isolated Compose bootstrap. Only the migration job uses the database owner."""
import os
import secrets
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import URL, create_engine

from backend.api import create_app

OWNER = Path("/owner/password")
RUNTIME = Path("/runtime/password")
KEY = Path("/signing/private.pem")
PUBLIC = Path("/runtime/public.pem")
ISSUER = "endpoint-monitor-local"
AUDIENCE = "monitor-api"


def write_file(path, data, uid):
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(data)
    os.chmod(temporary, 0o400)
    os.chown(temporary, uid, -1)
    temporary.replace(path)


def setup():
    os.umask(0o077)
    for path, uid in [(OWNER, 0), (RUNTIME, 10001)]:
        if not path.exists():
            write_file(path, secrets.token_hex(32).encode(), uid)
    if not KEY.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        write_file(KEY, key.private_bytes(serialization.Encoding.PEM,
                                         serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()), 0)
    key = serialization.load_pem_private_key(KEY.read_bytes(), password=None)
    write_file(PUBLIC, key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo), 10001)


def database(owner=False):
    role, password = ("postgres", OWNER) if owner else ("monitor_app", RUNTIME)
    return create_engine(URL.create("postgresql+psycopg", username=role,
                                    password=password.read_text(), host="db", database="monitor"),
                         pool_pre_ping=True)


def migrate():
    engine = database(owner=True)
    with engine.begin() as conn:
        config = Config("alembic.ini")
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        if not conn.exec_driver_sql("SELECT 1 FROM pg_roles WHERE rolname='monitor_app'").scalar():
            from psycopg import sql

            conn.connection.driver_connection.execute(
                sql.SQL("CREATE ROLE monitor_app LOGIN PASSWORD {}").format(sql.Literal(RUNTIME.read_text()))
            )
        conn.exec_driver_sql(Path("backend/grants.sql").read_text())
    with database().connect() as conn:
        conn.exec_driver_sql("SELECT id FROM companies LIMIT 1")


def application():
    return create_app(database(), PUBLIC.read_text(), ISSUER, AUDIENCE)


if __name__ == "__main__":
    {"setup": setup, "migrate": migrate}[sys.argv[1]]()
