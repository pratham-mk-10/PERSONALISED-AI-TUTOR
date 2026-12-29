import os
import threading
import time
from pathlib import Path

import psycopg2
from psycopg2 import OperationalError
from dotenv import load_dotenv

# Load env files explicitly so config works whether server is started from
# repository root or from backend/.
BASE_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BASE_DIR.parent
load_dotenv(ROOT_DIR / ".env")
load_dotenv(BASE_DIR / ".env")

CFG_DB_HOST = "localhost"
CFG_DB_PORT = 5432
CFG_DB_NAME = "question_bank"
CFG_DB_USER = "postgres"
CFG_DB_PASSWORD = None

_DB_CONNECT_RETRIES = 5
_DB_CONNECT_DELAY_SECONDS = 2


def _connect_with_retry(*args, **kwargs):
    last_error = None
    for attempt in range(1, _DB_CONNECT_RETRIES + 1):
        try:
            return psycopg2.connect(*args, **kwargs)
        except OperationalError as exc:
            last_error = exc
            message = str(exc).lower()
            if "starting up" not in message and "connection refused" not in message:
                raise
            if attempt < _DB_CONNECT_RETRIES:
                time.sleep(_DB_CONNECT_DELAY_SECONDS * attempt)

    raise RuntimeError(
        "Unable to connect to the PostgreSQL database after several retries. "
        "Railway may still be starting up or the DATABASE_URL may be incorrect."
    ) from last_error


# Keepalive settings stop idle TCP sessions from being dropped silently by the
# host. Opening a connection to the remote database costs ~0.8 s, so idle
# connections are reused instead of reopened for every query.
_KEEPALIVE = dict(keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3)
_MAX_IDLE_CONNECTIONS = 4
_IDLE_TTL_SECONDS = 30  # discard idle connections older than this; they may have been closed server-side

_POOL_LOCK = threading.Lock()
_IDLE = []  # list of (connection, returned_at)


def _open_new_connection():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        # Accept both postgres:// and postgresql:// URL schemes.
        normalized_url = database_url.replace("postgres://", "postgresql://", 1)
        sslmode = os.getenv("DB_SSLMODE")
        if sslmode:
            return _connect_with_retry(normalized_url, sslmode=sslmode, connect_timeout=5, **_KEEPALIVE)
        return _connect_with_retry(normalized_url, connect_timeout=5, **_KEEPALIVE)

    db_password = os.getenv("DB_PASSWORD", CFG_DB_PASSWORD)
    if not db_password or db_password in {"your_password", "change_me", "CHANGE_ME"}:
        raise RuntimeError(
            "Set DATABASE_URL or configure DB_HOST/DB_NAME/DB_USER/DB_PASSWORD in environment variables or local .env file."
        )

    return _connect_with_retry(
        host=os.getenv("DB_HOST", CFG_DB_HOST),
        database=os.getenv("DB_NAME", CFG_DB_NAME),
        user=os.getenv("DB_USER", CFG_DB_USER),
        password=db_password,
        port=int(os.getenv("DB_PORT", str(CFG_DB_PORT))),
        connect_timeout=5,
        **_KEEPALIVE,
    )


def _safe_close(conn):
    try:
        conn.close()
    except Exception:
        pass


def _acquire_connection():
    while True:
        with _POOL_LOCK:
            entry = _IDLE.pop() if _IDLE else None
        if entry is None:
            return _open_new_connection()
        conn, returned_at = entry
        if conn.closed or time.monotonic() - returned_at > _IDLE_TTL_SECONDS:
            _safe_close(conn)
            continue
        return conn


def _release_connection(conn):
    try:
        if conn.closed:
            return
        # Ends any open transaction so the next user starts clean. Sends nothing
        # when no transaction is open.
        conn.rollback()
    except Exception:
        _safe_close(conn)
        return
    with _POOL_LOCK:
        if len(_IDLE) < _MAX_IDLE_CONNECTIONS:
            _IDLE.append((conn, time.monotonic()))
            return
    _safe_close(conn)


class PooledConnection:
    """Wraps a psycopg2 connection. close() returns it to the pool instead of
    closing the socket, so existing `conn = get_connection(); ...; conn.close()`
    call sites get reuse without changes."""

    def __init__(self, conn):
        self._conn = conn
        self._released = False

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        if self._released:
            return
        self._released = True
        _release_connection(self._conn)


def get_connection():
    return PooledConnection(_acquire_connection())