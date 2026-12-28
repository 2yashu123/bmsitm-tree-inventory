"""Database, Persistent Storage, and Schema Migration Layer for EcoCanopy.

Supports:
  - SQLite 3 (default local dev or Render Persistent Disk via DATA_DIR env var)
  - PostgreSQL (optional, via DATABASE_URL env var — e.g., Render Postgres / Supabase / Neon)
  - Optional Cloudinary persistent image storage (for Render Free Tier without disks)
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

import requests
from PIL import Image
from werkzeug.utils import secure_filename

# Optional PostgreSQL driver (imported only when DATABASE_URL is configured).
try:
    import psycopg  # type: ignore
    from psycopg.rows import dict_row  # type: ignore
except ImportError:
    psycopg = None
    dict_row = None

ALLOWED_PHOTO_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}


def is_postgres_url(database_url: str | None) -> bool:
    if not database_url:
        return False
    lower = database_url.strip().lower()
    return lower.startswith("postgres://") or lower.startswith("postgresql://")


def normalize_postgres_url(database_url: str) -> str:
    url = database_url.strip()
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def _translate_sql_for_postgres(sql: str) -> str:
    """Convert SQLite '?' placeholders to psycopg '%s' placeholders safely."""
    out: list[str] = []
    in_single = False
    i = 0
    length = len(sql)
    while i < length:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < length and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class _CompatCursor:
    """Minimal cursor wrapper giving uniform .fetchone(), .fetchall(), .lastrowid."""

    def __init__(self, cursor: Any, lastrowid: int | None = None) -> None:
        self._cursor = cursor
        self.lastrowid = lastrowid if lastrowid is not None else getattr(cursor, "lastrowid", None)

    def fetchone(self) -> Any:
        return self._cursor.fetchone()

    def fetchall(self) -> list[Any]:
        return self._cursor.fetchall()


class _CompatConnection:
    """Uniform DB wrapper around sqlite3.Connection or psycopg.Connection."""

    def __init__(self, raw_conn: Any, backend: str) -> None:
        self._conn = raw_conn
        self.backend = backend

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> _CompatCursor:
        if self.backend == "postgres":
            translated = _translate_sql_for_postgres(sql)
            stripped = translated.lstrip().rstrip().rstrip(";")
            is_insert = stripped.upper().startswith("INSERT ")
            has_returning = " RETURNING " in stripped.upper()
            cur = self._conn.cursor()
            if is_insert and not has_returning:
                cur.execute(stripped + " RETURNING id", params or ())
                row = cur.fetchone()
                new_id = int(row["id"]) if row and "id" in row else None
                return _CompatCursor(cur, lastrowid=new_id)
            cur.execute(translated, params or ())
            return _CompatCursor(cur)
        cur = self._conn.execute(sql, params or ())
        return _CompatCursor(cur)

    def executescript(self, script: str) -> None:
        if self.backend == "postgres":
            cur = self._conn.cursor()
            for stmt in script.split(";"):
                cleaned = stmt.strip()
                if cleaned:
                    cur.execute(cleaned)
        else:
            self._conn.executescript(script)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def get_storage_backend_info(db_path: str, database_url: str | None) -> dict[str, Any]:
    """Return transparent metadata about active database and photo storage backends."""
    db_type = "PostgreSQL" if (is_postgres_url(database_url) and psycopg is not None) else "SQLite 3"
    db_location = (
        "Managed PostgreSQL (DATABASE_URL)"
        if db_type == "PostgreSQL"
        else db_path
    )
    cloudinary_configured = is_cloudinary_configured()
    data_dir = (os.environ.get("DATA_DIR") or "").strip()
    if cloudinary_configured:
        photo_storage = "Cloudinary CDN (Persistent Cloud Storage)"
    elif data_dir:
        photo_storage = f"Persistent Disk ({os.path.join(data_dir, 'uploads')})"
    else:
        photo_storage = "Local Filesystem (static/uploads — ephemeral on Render Free Tier)"
    return {
        "db_type": db_type,
        "db_location": db_location,
        "db_persistent": db_type == "PostgreSQL" or bool(data_dir),
        "photo_storage": photo_storage,
        "photo_persistent": cloudinary_configured or bool(data_dir),
        "cloudinary_configured": cloudinary_configured,
    }


@contextmanager
def open_connection(db_path: str, database_url: str | None = None) -> Iterator[_CompatConnection]:
    """Yield a wrapped SQLite or PostgreSQL connection with commit/rollback/close."""
    if is_postgres_url(database_url) and psycopg is not None:
        raw = psycopg.connect(normalize_postgres_url(database_url or ""), row_factory=dict_row)
        conn = _CompatConnection(raw, backend="postgres")
    else:
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        raw = sqlite3.connect(db_path, timeout=20)
        raw.row_factory = sqlite3.Row
        raw.execute("PRAGMA foreign_keys = ON;")
        conn = _CompatConnection(raw, backend="sqlite")

    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# New columns added safely via idempotent migrations so existing DBs are never lost.
TREE_MIGRATION_COLUMNS: list[tuple[str, str]] = [
    ("family_name", "TEXT DEFAULT ''"),
    ("characteristics", "TEXT DEFAULT ''"),
    ("medicinal_uses", "TEXT DEFAULT ''"),
    ("environmental_benefits", "TEXT DEFAULT ''"),
    ("record_source", "TEXT DEFAULT 'verified'"),
    ("ai_identified", "INTEGER DEFAULT 0"),
    ("ai_confidence", "REAL"),
    ("ai_provider", "TEXT DEFAULT ''"),
    ("botanical_source_url", "TEXT DEFAULT ''"),
    ("gbif_usage_key", "TEXT DEFAULT ''"),
    ("updated_at", "TEXT DEFAULT ''"),
    ("created_by", "TEXT DEFAULT ''"),
]


def init_schema(db_path: str, database_url: str | None = None) -> None:
    """Create all tables and safely migrate legacy SQLite/Postgres databases."""
    with open_connection(db_path, database_url) as conn:
        if conn.backend == "postgres":
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS trees (
                    id SERIAL PRIMARY KEY,
                    tree_code TEXT UNIQUE NOT NULL,
                    common_name TEXT NOT NULL,
                    scientific_name TEXT NOT NULL,
                    kannada_name TEXT DEFAULT '',
                    species_category TEXT NOT NULL,
                    family_name TEXT DEFAULT '',
                    girth_cm DOUBLE PRECISION NOT NULL DEFAULT 0,
                    height_m DOUBLE PRECISION NOT NULL DEFAULT 0,
                    health_status TEXT NOT NULL,
                    loss_reason TEXT,
                    loss_date TEXT,
                    latitude DOUBLE PRECISION NOT NULL,
                    longitude DOUBLE PRECISION NOT NULL,
                    zone_name TEXT DEFAULT '',
                    micro_environment TEXT NOT NULL,
                    characteristics TEXT DEFAULT '',
                    ecological_uses TEXT DEFAULT '',
                    medicinal_uses TEXT DEFAULT '',
                    environmental_benefits TEXT DEFAULT '',
                    photo_path TEXT DEFAULT '',
                    qr_path TEXT DEFAULT '',
                    record_source TEXT DEFAULT 'verified',
                    ai_identified INTEGER DEFAULT 0,
                    ai_confidence DOUBLE PRECISION,
                    ai_provider TEXT DEFAULT '',
                    botanical_source_url TEXT DEFAULT '',
                    gbif_usage_key TEXT DEFAULT '',
                    created_by TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS inspections (
                    id SERIAL PRIMARY KEY,
                    tree_id INTEGER NOT NULL REFERENCES trees(id) ON DELETE CASCADE,
                    inspection_date TEXT NOT NULL,
                    health_status TEXT NOT NULL,
                    girth_cm DOUBLE PRECISION NOT NULL DEFAULT 0,
                    notes TEXT DEFAULT '',
                    photo_path TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS citizen_reports (
                    id SERIAL PRIMARY KEY,
                    tree_id INTEGER NOT NULL REFERENCES trees(id) ON DELETE CASCADE,
                    issue_type TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    reported_at TEXT NOT NULL,
                    status TEXT DEFAULT 'Pending'
                );

                CREATE TABLE IF NOT EXISTS planting_zones (
                    id SERIAL PRIMARY KEY,
                    zone_name TEXT NOT NULL,
                    latitude DOUBLE PRECISION NOT NULL,
                    longitude DOUBLE PRECISION NOT NULL,
                    micro_environment TEXT NOT NULL,
                    air_quality_context TEXT NOT NULL,
                    origin_type TEXT NOT NULL,
                    previous_tree_code TEXT,
                    recommended_species TEXT NOT NULL,
                    priority TEXT NOT NULL DEFAULT 'Medium',
                    notes TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'surveyor',
                    created_at TEXT NOT NULL
                );
                """
            )
            for col_name, col_def in TREE_MIGRATION_COLUMNS:
                pg_def = col_def.replace("REAL", "DOUBLE PRECISION")
                conn.execute(f"ALTER TABLE trees ADD COLUMN IF NOT EXISTS {col_name} {pg_def}")
            conn.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_trees_status ON trees(health_status);
                CREATE INDEX IF NOT EXISTS idx_trees_zone ON trees(zone_name);
                CREATE INDEX IF NOT EXISTS idx_trees_source ON trees(record_source);
                CREATE INDEX IF NOT EXISTS idx_inspections_tree ON inspections(tree_id, inspection_date);
                CREATE INDEX IF NOT EXISTS idx_reports_status ON citizen_reports(status);
                CREATE INDEX IF NOT EXISTS idx_zones_prev_code ON planting_zones(previous_tree_code);
                """
            )
        else:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS trees (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tree_code TEXT UNIQUE NOT NULL,
                    common_name TEXT NOT NULL,
                    scientific_name TEXT NOT NULL,
                    kannada_name TEXT DEFAULT '',
                    species_category TEXT NOT NULL,
                    girth_cm REAL NOT NULL DEFAULT 0,
                    height_m REAL NOT NULL DEFAULT 0,
                    health_status TEXT NOT NULL,
                    loss_reason TEXT,
                    loss_date TEXT,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    zone_name TEXT DEFAULT '',
                    micro_environment TEXT NOT NULL,
                    ecological_uses TEXT DEFAULT '',
                    photo_path TEXT DEFAULT '',
                    qr_path TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS inspections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tree_id INTEGER NOT NULL,
                    inspection_date TEXT NOT NULL,
                    health_status TEXT NOT NULL,
                    girth_cm REAL NOT NULL DEFAULT 0,
                    notes TEXT DEFAULT '',
                    photo_path TEXT DEFAULT '',
                    FOREIGN KEY (tree_id) REFERENCES trees(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS citizen_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tree_id INTEGER NOT NULL,
                    issue_type TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    reported_at TEXT NOT NULL,
                    status TEXT DEFAULT 'Pending',
                    FOREIGN KEY (tree_id) REFERENCES trees(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS planting_zones (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    zone_name TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    micro_environment TEXT NOT NULL,
                    air_quality_context TEXT NOT NULL,
                    origin_type TEXT NOT NULL,
                    previous_tree_code TEXT,
                    recommended_species TEXT NOT NULL,
                    priority TEXT NOT NULL DEFAULT 'Medium',
                    notes TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'surveyor',
                    created_at TEXT NOT NULL
                );
                """
            )

            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(trees)").fetchall()
            }
            for col_name, col_def in TREE_MIGRATION_COLUMNS:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE trees ADD COLUMN {col_name} {col_def}")

            conn.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_trees_status ON trees(health_status);
                CREATE INDEX IF NOT EXISTS idx_trees_zone ON trees(zone_name);
                CREATE INDEX IF NOT EXISTS idx_trees_source ON trees(record_source);
                CREATE INDEX IF NOT EXISTS idx_inspections_tree ON inspections(tree_id, inspection_date);
                CREATE INDEX IF NOT EXISTS idx_reports_status ON citizen_reports(status);
                CREATE INDEX IF NOT EXISTS idx_zones_prev_code ON planting_zones(previous_tree_code);
                """
            )

        # Backfill updated_at for legacy rows where empty.
        conn.execute(
            "UPDATE trees SET updated_at = created_at WHERE updated_at IS NULL OR updated_at = ''"
        )
        # Mark any legacy BMS-T001..008 or TREE-001..008 sample_photos rows as 'sample'.
        conn.execute(
            "UPDATE trees SET record_source = 'sample' WHERE photo_path LIKE 'sample_photos/%'"
        )


# ---------------------------------------------------------------------------
# Persistent Photo Storage (Original Bytes Preserved)
# ---------------------------------------------------------------------------


def is_cloudinary_configured() -> bool:
    return bool(
        (os.environ.get("CLOUDINARY_CLOUD_NAME") or "").strip()
        and (os.environ.get("CLOUDINARY_API_KEY") or "").strip()
        and (os.environ.get("CLOUDINARY_API_SECRET") or "").strip()
    )


def validate_original_image(file_storage: Any) -> tuple[bytes, str]:
    """Validate JPG/JPEG/PNG/WEBP upload and return exact untouched original bytes."""
    if not file_storage or not getattr(file_storage, "filename", ""):
        return b"", ""

    raw_name = str(file_storage.filename)
    if "." not in raw_name:
        raise ValueError("Unsupported image format. Please upload JPG, JPEG, PNG, or WEBP.")
    ext = raw_name.rsplit(".", 1)[1].lower()
    if ext not in ALLOWED_PHOTO_EXTENSIONS:
        raise ValueError("Unsupported image format. Allowed formats: JPG, JPEG, PNG, WEBP.")

    data = file_storage.read()
    if not data:
        raise ValueError("Uploaded image file is empty.")

    # Reset stream so callers can re-read if ever needed.
    try:
        file_storage.stream.seek(0)
    except Exception:
        pass

    # Verify genuine image header & integrity with Pillow (without altering bytes!).
    import io

    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
            detected = (img.format or "").upper()
    except Exception as exc:
        raise ValueError("The uploaded file is not a valid image.") from exc

    if detected not in {"JPEG", "PNG", "WEBP"}:
        raise ValueError(
            f"Detected image type '{detected or 'unknown'}' is not supported. Use JPG, JPEG, PNG, or WEBP."
        )

    return data, raw_name


def _upload_to_cloudinary(data: bytes, filename: str, tree_code: str = "") -> str:
    """Upload original untouched bytes to Cloudinary and return secure HTTPS URL."""
    cloud = os.environ["CLOUDINARY_CLOUD_NAME"].strip()
    api_key = os.environ["CLOUDINARY_API_KEY"].strip()
    api_secret = os.environ["CLOUDINARY_API_SECRET"].strip()

    timestamp = str(int(time.time()))
    folder = "ecocanopy_trees"
    public_id = f"{tree_code.lower()}_{uuid.uuid4().hex[:8]}" if tree_code else f"tree_{uuid.uuid4().hex[:10]}"

    # Cloudinary SHA-1 signature over sorted params
    sign_str = f"folder={folder}&public_id={public_id}&timestamp={timestamp}{api_secret}"
    signature = hashlib.sha1(sign_str.encode("utf-8")).hexdigest()

    url = f"https://api.cloudinary.com/v1_1/{cloud}/image/upload"
    resp = requests.post(
        url,
        data={
            "api_key": api_key,
            "timestamp": timestamp,
            "folder": folder,
            "public_id": public_id,
            "signature": signature,
        },
        files={"file": (filename, data)},
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    secure_url = payload.get("secure_url") or ""
    if not secure_url:
        raise RuntimeError("Cloudinary upload did not return a secure image URL.")
    return secure_url


def save_original_photo(
    file_storage: Any,
    upload_folder: str,
    tree_code: str = "",
) -> str:
    """Validate and save original untouched photo bytes to Cloudinary or local/persistent disk."""
    data, raw_name = validate_original_image(file_storage)
    if not data:
        return ""

    cleaned = secure_filename(raw_name) or "tree_photo.jpg"
    prefix = f"{secure_filename(tree_code)}_" if tree_code else ""
    timestamp = time.strftime("%Y%m%d%H%M%S")
    unique = uuid.uuid4().hex[:6]
    filename = f"{prefix}{timestamp}_{unique}_{cleaned}"

    if is_cloudinary_configured():
        return _upload_to_cloudinary(data, filename, tree_code=tree_code)

    os.makedirs(upload_folder, exist_ok=True)
    full_path = os.path.join(upload_folder, filename)
    with open(full_path, "wb") as fh:
        fh.write(data)
    return f"uploads/{filename}"
