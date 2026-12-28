"""Database, Persistent Storage, Schema Migration & Backup Layer.

Supports:
  - SQLite 3 (default local dev or Render Persistent Disk via DATA_DIR env var)
  - PostgreSQL (via DATABASE_URL env var — Render Postgres / Supabase / Neon)
  - Persistent original photograph storage (DATA_DIR disk or Cloudinary CDN)
  - Full photo history table (`tree_photos`) linked to `trees.id` & `inspections.id`
  - Safe additive schema migrations so existing records are never lost
  - Lossless JSON backup export (excluding password hashes) & safe restore
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

import requests
from PIL import Image
from werkzeug.utils import secure_filename

logger = logging.getLogger(__name__)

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
    pg_requested = is_postgres_url(database_url)
    pg_active = pg_requested and psycopg is not None
    if pg_requested and not pg_active:
        logger.warning(
            "DATABASE_URL is set to PostgreSQL, but psycopg is not installed; falling back to SQLite."
        )

    db_type = "PostgreSQL" if pg_active else "SQLite 3"
    db_location = "Managed PostgreSQL (DATABASE_URL)" if pg_active else db_path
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
        "db_persistent": pg_active or bool(data_dir),
        "db_warning": (
            "DATABASE_URL is configured but psycopg is missing — install psycopg[binary]."
            if (pg_requested and not pg_active)
            else ""
        ),
        "photo_storage": photo_storage,
        "photo_persistent": cloudinary_configured or bool(data_dir),
        "cloudinary_configured": cloudinary_configured,
        "data_dir_configured": bool(data_dir),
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
        raw.execute("PRAGMA journal_mode = WAL;")
        raw.execute("PRAGMA synchronous = FULL;")
        conn = _CompatConnection(raw, backend="sqlite")

    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def flush_sqlite_db(db_path: str, database_url: str | None = None) -> None:
    """Checkpoint WAL pages straight into the main SQLite file immediately after saves."""
    if is_postgres_url(database_url) or not os.path.isfile(db_path):
        return
    raw = sqlite3.connect(db_path, timeout=20)
    try:
        raw.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    except Exception as exc:
        logger.debug("SQLite WAL checkpoint skipped: %s", exc)
    finally:
        raw.close()


# Additive idempotent migrations — existing databases keep 100% of their records.
TREE_MIGRATION_COLUMNS: list[tuple[str, str]] = [
    ("family_name", "TEXT DEFAULT ''"),
    ("genus", "TEXT DEFAULT ''"),
    ("species_epithet", "TEXT DEFAULT ''"),
    ("characteristics", "TEXT DEFAULT ''"),
    ("leaf_characteristics", "TEXT DEFAULT ''"),
    ("bark_characteristics", "TEXT DEFAULT ''"),
    ("flowering_info", "TEXT DEFAULT ''"),
    ("fruit_info", "TEXT DEFAULT ''"),
    ("average_height_info", "TEXT DEFAULT ''"),
    ("growth_characteristics", "TEXT DEFAULT ''"),
    ("medicinal_uses", "TEXT DEFAULT ''"),
    ("parts_used", "TEXT DEFAULT ''"),
    ("environmental_benefits", "TEXT DEFAULT ''"),
    ("soil_conservation", "TEXT DEFAULT ''"),
    ("growing_conditions", "TEXT DEFAULT ''"),
    ("climate_suitability", "TEXT DEFAULT ''"),
    ("geographical_distribution", "TEXT DEFAULT ''"),
    ("visual_explanation", "TEXT DEFAULT ''"),
    ("botanical_sources_json", "TEXT DEFAULT ''"),
    ("identification_date", "TEXT DEFAULT ''"),
    ("field_data_status", "TEXT DEFAULT 'Complete'"),
    ("gps_verified", "INTEGER DEFAULT 1"),
    ("measurements_verified", "INTEGER DEFAULT 1"),
    ("wood_density", "REAL"),
    ("last_inspection_date", "TEXT DEFAULT ''"),
    ("record_source", "TEXT DEFAULT 'verified'"),
    ("ai_identified", "INTEGER DEFAULT 0"),
    ("ai_confidence", "REAL"),
    ("ai_provider", "TEXT DEFAULT ''"),
    ("botanical_source_url", "TEXT DEFAULT ''"),
    ("gbif_usage_key", "TEXT DEFAULT ''"),
    ("location_description", "TEXT DEFAULT ''"),
    ("dbh_cm", "REAL"),
    ("soil_requirements", "TEXT DEFAULT ''"),
    ("sunlight_requirements", "TEXT DEFAULT ''"),
    ("water_requirements", "TEXT DEFAULT ''"),
    ("climate_requirements", "TEXT DEFAULT ''"),
    ("gps_accuracy_m", "REAL"),
    ("gps_source", "TEXT DEFAULT ''"),
    ("is_verified", "INTEGER DEFAULT 1"),
    ("confirmed_by", "TEXT DEFAULT ''"),
    ("confirmed_at", "TEXT DEFAULT ''"),
    ("remarks", "TEXT DEFAULT ''"),
    ("updated_at", "TEXT DEFAULT ''"),
    ("created_by", "TEXT DEFAULT ''"),
]

INSPECTION_MIGRATION_COLUMNS: list[tuple[str, str]] = [
    ("visible_damage", "TEXT DEFAULT ''"),
    ("disease_symptoms", "TEXT DEFAULT ''"),
    ("dryness_level", "TEXT DEFAULT ''"),
    ("leaf_condition", "TEXT DEFAULT ''"),
    ("branch_damage", "TEXT DEFAULT ''"),
    ("trunk_condition", "TEXT DEFAULT ''"),
    ("inspector_name", "TEXT DEFAULT ''"),
    ("ai_health_summary", "TEXT DEFAULT ''"),
    ("ai_health_priority", "TEXT DEFAULT ''"),
    ("ai_health_confidence", "REAL"),
]

ZONE_MIGRATION_COLUMNS: list[tuple[str, str]] = [
    ("selected_species", "TEXT DEFAULT ''"),
    ("plantation_status", "TEXT DEFAULT 'Proposed'"),
    ("planted_date", "TEXT DEFAULT ''"),
    ("planted_tree_id", "INTEGER"),
    ("sunlight", "TEXT DEFAULT ''"),
    ("soil_type", "TEXT DEFAULT ''"),
    ("soil_moisture", "TEXT DEFAULT ''"),
    ("water_availability", "TEXT DEFAULT ''"),
    ("planting_space", "TEXT DEFAULT ''"),
    ("root_clearance", "TEXT DEFAULT ''"),
    ("avg_temp_c", "REAL"),
    ("rainfall_mm", "REAL"),
    ("previous_tree_id", "INTEGER"),
    ("suitability_score", "REAL"),
    ("recommendation_explanation", "TEXT DEFAULT ''"),
    ("created_at", "TEXT DEFAULT ''"),
    ("updated_at", "TEXT DEFAULT ''"),
]


def _migrate_table_columns(
    conn: _CompatConnection,
    table_name: str,
    columns: list[tuple[str, str]],
) -> None:
    if conn.backend == "postgres":
        for col_name, col_def in columns:
            pg_def = col_def.replace("REAL", "DOUBLE PRECISION")
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS {col_name} {pg_def}")
    else:
        existing_cols = {
            row["name"]
            for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        for col_name, col_def in columns:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")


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
                    latitude DOUBLE PRECISION,
                    longitude DOUBLE PRECISION,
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

                CREATE TABLE IF NOT EXISTS tree_photos (
                    id SERIAL PRIMARY KEY,
                    tree_id INTEGER NOT NULL REFERENCES trees(id) ON DELETE CASCADE,
                    inspection_id INTEGER REFERENCES inspections(id) ON DELETE SET NULL,
                    photo_path TEXT NOT NULL,
                    photo_type TEXT DEFAULT 'full_tree',
                    caption TEXT DEFAULT '',
                    uploaded_by TEXT DEFAULT '',
                    created_at TEXT NOT NULL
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
                    latitude DOUBLE PRECISION,
                    longitude DOUBLE PRECISION,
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

                CREATE TABLE IF NOT EXISTS gps_locations (
                    id SERIAL PRIMARY KEY,
                    tree_id INTEGER NOT NULL REFERENCES trees(id) ON DELETE CASCADE,
                    latitude DOUBLE PRECISION NOT NULL,
                    longitude DOUBLE PRECISION NOT NULL,
                    campus_zone TEXT DEFAULT '',
                    location_description TEXT DEFAULT '',
                    gps_accuracy_m DOUBLE PRECISION,
                    capture_date TEXT NOT NULL,
                    location_source TEXT NOT NULL DEFAULT 'Manual'
                );

                CREATE TABLE IF NOT EXISTS environmental_records (
                    id SERIAL PRIMARY KEY,
                    tree_id INTEGER NOT NULL REFERENCES trees(id) ON DELETE CASCADE,
                    dbh_cm DOUBLE PRECISION NOT NULL DEFAULT 0,
                    agb_kg DOUBLE PRECISION NOT NULL DEFAULT 0,
                    bgb_kg DOUBLE PRECISION NOT NULL DEFAULT 0,
                    biomass_estimate_kg DOUBLE PRECISION NOT NULL DEFAULT 0,
                    carbon_stock_kg DOUBLE PRECISION NOT NULL DEFAULT 0,
                    co2_equivalent_kg DOUBLE PRECISION NOT NULL DEFAULT 0,
                    annual_co2_kg DOUBLE PRECISION NOT NULL DEFAULT 0,
                    annual_o2_kg DOUBLE PRECISION NOT NULL DEFAULT 0,
                    estimation_method TEXT NOT NULL,
                    is_estimated INTEGER NOT NULL DEFAULT 1,
                    calculation_date TEXT NOT NULL
                );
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
                    latitude REAL,
                    longitude REAL,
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

                CREATE TABLE IF NOT EXISTS tree_photos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tree_id INTEGER NOT NULL,
                    inspection_id INTEGER,
                    photo_path TEXT NOT NULL,
                    photo_type TEXT DEFAULT 'full_tree',
                    caption TEXT DEFAULT '',
                    uploaded_by TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (tree_id) REFERENCES trees(id) ON DELETE CASCADE,
                    FOREIGN KEY (inspection_id) REFERENCES inspections(id) ON DELETE SET NULL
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
                    latitude REAL,
                    longitude REAL,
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

                CREATE TABLE IF NOT EXISTS gps_locations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tree_id INTEGER NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    campus_zone TEXT DEFAULT '',
                    location_description TEXT DEFAULT '',
                    gps_accuracy_m REAL,
                    capture_date TEXT NOT NULL,
                    location_source TEXT NOT NULL DEFAULT 'Manual',
                    FOREIGN KEY (tree_id) REFERENCES trees(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS environmental_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tree_id INTEGER NOT NULL,
                    dbh_cm REAL NOT NULL DEFAULT 0,
                    agb_kg REAL NOT NULL DEFAULT 0,
                    bgb_kg REAL NOT NULL DEFAULT 0,
                    biomass_estimate_kg REAL NOT NULL DEFAULT 0,
                    carbon_stock_kg REAL NOT NULL DEFAULT 0,
                    co2_equivalent_kg REAL NOT NULL DEFAULT 0,
                    annual_co2_kg REAL NOT NULL DEFAULT 0,
                    annual_o2_kg REAL NOT NULL DEFAULT 0,
                    estimation_method TEXT NOT NULL,
                    is_estimated INTEGER NOT NULL DEFAULT 1,
                    calculation_date TEXT NOT NULL,
                    FOREIGN KEY (tree_id) REFERENCES trees(id) ON DELETE CASCADE
                );
                """
            )

        _migrate_table_columns(conn, "trees", TREE_MIGRATION_COLUMNS)
        _migrate_table_columns(conn, "inspections", INSPECTION_MIGRATION_COLUMNS)
        _migrate_table_columns(conn, "planting_zones", ZONE_MIGRATION_COLUMNS)

        if conn.backend == "postgres":
            for stmt in (
                "ALTER TABLE trees ALTER COLUMN latitude DROP NOT NULL",
                "ALTER TABLE trees ALTER COLUMN longitude DROP NOT NULL",
            ):
                try:
                    conn.execute(stmt)
                except Exception:
                    pass
        else:
            # Losslessly rebuild legacy SQLite `trees` table if latitude/longitude are still NOT NULL
            # so AI-identified trees can be saved honestly with NULL GPS until surveyed on site.
            t_info = conn.execute("PRAGMA table_info(trees)").fetchall()
            needs_nullable_rebuild = any(
                row["name"] in ("latitude", "longitude") and int(row["notnull"] or 0) == 1
                for row in t_info
            )
            if needs_nullable_rebuild:
                col_defs = []
                col_names = []
                for row in t_info:
                    cname = row["name"]
                    ctype = row["type"] or "TEXT"
                    pk = int(row["pk"] or 0)
                    notnull = int(row["notnull"] or 0)
                    dflt = row["dflt_value"]
                    col_names.append(f'"{cname}"')
                    if pk == 1:
                        col_defs.append(f'"{cname}" INTEGER PRIMARY KEY AUTOINCREMENT')
                    elif cname == "tree_code":
                        col_defs.append(f'"{cname}" {ctype} UNIQUE NOT NULL')
                    elif cname in ("latitude", "longitude"):
                        col_defs.append(f'"{cname}" {ctype}')
                    else:
                        nn_sql = " NOT NULL" if notnull == 1 else ""
                        df_sql = f" DEFAULT {dflt}" if dflt is not None else ""
                        col_defs.append(f'"{cname}" {ctype}{nn_sql}{df_sql}')
                joined_defs = ", ".join(col_defs)
                joined_cols = ", ".join(col_names)
                raw_sqlite = conn._conn
                raw_sqlite.commit()
                raw_sqlite.execute("PRAGMA foreign_keys = OFF;")
                try:
                    raw_sqlite.execute("DROP TABLE IF EXISTS trees_migrated")
                    raw_sqlite.execute(f"CREATE TABLE trees_migrated ({joined_defs})")
                    raw_sqlite.execute(
                        f"INSERT INTO trees_migrated ({joined_cols}) SELECT {joined_cols} FROM trees"
                    )
                    raw_sqlite.execute("DROP TABLE trees")
                    raw_sqlite.execute("ALTER TABLE trees_migrated RENAME TO trees")
                    raw_sqlite.commit()
                except Exception:
                    raw_sqlite.rollback()
                    raise
                finally:
                    raw_sqlite.execute("PRAGMA foreign_keys = ON;")

        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_trees_code ON trees(tree_code);
            CREATE INDEX IF NOT EXISTS idx_trees_common ON trees(common_name);
            CREATE INDEX IF NOT EXISTS idx_trees_scientific ON trees(scientific_name);
            CREATE INDEX IF NOT EXISTS idx_trees_kannada ON trees(kannada_name);
            CREATE INDEX IF NOT EXISTS idx_trees_status ON trees(health_status);
            CREATE INDEX IF NOT EXISTS idx_trees_zone ON trees(zone_name);
            CREATE INDEX IF NOT EXISTS idx_trees_source ON trees(record_source);
            CREATE INDEX IF NOT EXISTS idx_inspections_tree ON inspections(tree_id, inspection_date);
            CREATE INDEX IF NOT EXISTS idx_photos_tree ON tree_photos(tree_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_gps_tree_date ON gps_locations(tree_id, capture_date);
            CREATE INDEX IF NOT EXISTS idx_env_tree_date ON environmental_records(tree_id, calculation_date);
            CREATE INDEX IF NOT EXISTS idx_reports_status ON citizen_reports(status);
            CREATE INDEX IF NOT EXISTS idx_zones_prev_code ON planting_zones(previous_tree_code);
            CREATE INDEX IF NOT EXISTS idx_zones_status ON planting_zones(plantation_status);
            """
        )

        # Backfill derived fields safely for legacy rows.
        conn.execute(
            "UPDATE trees SET updated_at = created_at WHERE updated_at IS NULL OR updated_at = ''"
        )
        conn.execute(
            "UPDATE trees SET record_source = 'sample' WHERE photo_path LIKE 'sample_photos/%'"
        )
        conn.execute(
            "UPDATE planting_zones SET plantation_status = 'Proposed' WHERE plantation_status IS NULL OR plantation_status = ''"
        )
        # Backfill last_inspection_date from inspections where empty.
        missing_insp_trees = conn.execute(
            "SELECT id FROM trees WHERE last_inspection_date IS NULL OR last_inspection_date = ''"
        ).fetchall()
        for row in missing_insp_trees:
            tid = int(row["id"])
            latest = conn.execute(
                "SELECT inspection_date FROM inspections WHERE tree_id = ? ORDER BY inspection_date DESC, id DESC LIMIT 1",
                (tid,),
            ).fetchone()
            if latest and latest["inspection_date"]:
                conn.execute(
                    "UPDATE trees SET last_inspection_date = ? WHERE id = ?",
                    (latest["inspection_date"], tid),
                )

        # Backfill tree_photos once for any legacy tree that already has photo_path but no photo history row.
        legacy_photo_trees = conn.execute(
            "SELECT id, photo_path, created_by, created_at FROM trees WHERE photo_path IS NOT NULL AND photo_path != ''"
        ).fetchall()
        for row in legacy_photo_trees:
            tid = int(row["id"])
            existing_ph = conn.execute(
                "SELECT COUNT(*) AS cnt FROM tree_photos WHERE tree_id = ?", (tid,)
            ).fetchone()
            if existing_ph and int(existing_ph["cnt"]) == 0:
                conn.execute(
                    """
                    INSERT INTO tree_photos (tree_id, inspection_id, photo_path, photo_type, caption, uploaded_by, created_at)
                    VALUES (?, NULL, ?, 'full_tree', 'Initial photo migrated from record.', ?, ?)
                    """,
                    (tid, row["photo_path"], row["created_by"] or "", row["created_at"] or time.strftime("%Y-%m-%d %H:%M")),
                )

        # Backfill gps_locations once for existing trees with verified non-null GPS coordinates.
        gps_trees = conn.execute(
            """
            SELECT id, latitude, longitude, zone_name, location_description, gps_accuracy_m, gps_source, created_at
            FROM trees
            WHERE latitude IS NOT NULL AND longitude IS NOT NULL AND (gps_verified IS NULL OR gps_verified != 0)
            """
        ).fetchall()
        for row in gps_trees:
            tid = int(row["id"])
            existing_gps = conn.execute(
                "SELECT COUNT(*) AS cnt FROM gps_locations WHERE tree_id = ?", (tid,)
            ).fetchone()
            if existing_gps and int(existing_gps["cnt"]) == 0:
                src = row["gps_source"] or "Manual"
                conn.execute(
                    """
                    INSERT INTO gps_locations (
                        tree_id, latitude, longitude, campus_zone, location_description,
                        gps_accuracy_m, capture_date, location_source
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tid, float(row["latitude"]), float(row["longitude"]),
                        row["zone_name"] or "", row["location_description"] or "",
                        row["gps_accuracy_m"], row["created_at"] or time.strftime("%Y-%m-%d %H:%M"),
                        src if src in ("GPS", "Manual") else "Manual",
                    ),
                )

        # Backfill dbh_cm and environmental_records once for existing measured trees.
        from services.ecology import calculate_ecosystem_metrics
        meas_trees = conn.execute(
            """
            SELECT id, girth_cm, height_m, wood_density, health_status, created_at
            FROM trees WHERE girth_cm > 0 AND height_m > 0
            """
        ).fetchall()
        for row in meas_trees:
            tid = int(row["id"])
            g_val = float(row["girth_cm"])
            h_val = float(row["height_m"])
            w_val = float(row["wood_density"]) if row["wood_density"] is not None else None
            metrics = calculate_ecosystem_metrics(g_val, h_val, wood_density=w_val, health_status=row["health_status"] or "Healthy")
            conn.execute("UPDATE trees SET dbh_cm = ? WHERE id = ? AND (dbh_cm IS NULL OR dbh_cm = 0)", (metrics["dbh_cm"], tid))
            existing_env = conn.execute(
                "SELECT COUNT(*) AS cnt FROM environmental_records WHERE tree_id = ?", (tid,)
            ).fetchone()
            if existing_env and int(existing_env["cnt"]) == 0:
                conn.execute(
                    """
                    INSERT INTO environmental_records (
                        tree_id, dbh_cm, agb_kg, bgb_kg, biomass_estimate_kg,
                        carbon_stock_kg, co2_equivalent_kg, annual_co2_kg, annual_o2_kg,
                        estimation_method, is_estimated, calculation_date
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        tid, metrics["dbh_cm"], metrics["agb_kg"], metrics["bgb_kg"],
                        metrics["total_biomass_kg"], metrics["carbon_stored_kg"],
                        metrics["co2_stored_kg"], metrics["annual_co2_kg"], metrics["annual_o2_kg"],
                        "Chave et al. (2014) + IPCC (2006) + Nowak et al. (2007) [ESTIMATED]",
                        row["created_at"] or time.strftime("%Y-%m-%d %H:%M"),
                    ),
                )


def create_auto_sqlite_backup(
    db_path: str,
    database_url: str | None = None,
    min_interval_sec: int = 3600,
    keep_latest: int = 5,
    force: bool = False,
) -> str | None:
    """Create a crash-safe rolling SQLite online backup when inventory data exists."""
    if is_postgres_url(database_url) or not os.path.isfile(db_path):
        return None
    try:
        src_check = sqlite3.connect(db_path, timeout=10)
        try:
            cnt = src_check.execute("SELECT COUNT(*) FROM trees").fetchone()[0]
        finally:
            src_check.close()
        if int(cnt) == 0 and not force:
            return None

        backup_dir = os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
        os.makedirs(backup_dir, exist_ok=True)
        existing = sorted(
            f for f in os.listdir(backup_dir)
            if f.startswith("trees_auto_") and f.endswith(".db")
        )
        if existing and not force:
            newest_path = os.path.join(backup_dir, existing[-1])
            if (time.time() - os.path.getmtime(newest_path)) < min_interval_sec:
                return newest_path

        stamp = time.strftime("%Y%m%d_%H%M%S")
        dest_path = os.path.join(backup_dir, f"trees_auto_{stamp}.db")
        src_conn = sqlite3.connect(db_path, timeout=20)
        dst_conn = sqlite3.connect(dest_path, timeout=20)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        updated = sorted(
            f for f in os.listdir(backup_dir)
            if f.startswith("trees_auto_") and f.endswith(".db")
        )
        for old_name in updated[:-keep_latest]:
            try:
                os.remove(os.path.join(backup_dir, old_name))
            except OSError:
                pass
        return dest_path
    except Exception as exc:
        logger.warning("Auto SQLite backup skipped: %s", exc)
        return None


def list_auto_backups(db_path: str, database_url: str | None = None) -> list[dict[str, Any]]:
    """Return metadata for rolling local SQLite auto-backups."""
    if is_postgres_url(database_url):
        return []
    backup_dir = os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    if not os.path.isdir(backup_dir):
        return []
    items: list[dict[str, Any]] = []
    for name in sorted(os.listdir(backup_dir), reverse=True):
        if name.startswith("trees_auto_") and name.endswith(".db"):
            full = os.path.join(backup_dir, name)
            try:
                st = os.stat(full)
                items.append({
                    "filename": name,
                    "size_kb": round(st.st_size / 1024.0, 1),
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                })
            except OSError:
                continue
    return items


def inspect_table_counts(db_path: str, database_url: str | None = None) -> dict[str, int]:
    """Return live row counts per table for the Transparency dashboard."""
    tables = [
        "trees",
        "inspections",
        "tree_photos",
        "gps_locations",
        "environmental_records",
        "citizen_reports",
        "planting_zones",
        "users",
    ]
    counts: dict[str, int] = {}
    with open_connection(db_path, database_url) as conn:
        for tbl in tables:
            row = conn.execute(f"SELECT COUNT(*) AS cnt FROM {tbl}").fetchone()
            counts[tbl] = int(row["cnt"]) if row else 0
    return counts


def export_backup_payload(db_path: str, database_url: str | None = None) -> dict[str, Any]:
    """Create a portable JSON snapshot of all inventory tables (excluding user secrets)."""
    with open_connection(db_path, database_url) as conn:
        return {
            "schema_version": "4.0",
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "tables": {
                "trees": [dict(r) for r in conn.execute("SELECT * FROM trees ORDER BY id ASC").fetchall()],
                "inspections": [dict(r) for r in conn.execute("SELECT * FROM inspections ORDER BY id ASC").fetchall()],
                "tree_photos": [dict(r) for r in conn.execute("SELECT * FROM tree_photos ORDER BY id ASC").fetchall()],
                "gps_locations": [dict(r) for r in conn.execute("SELECT * FROM gps_locations ORDER BY id ASC").fetchall()],
                "environmental_records": [dict(r) for r in conn.execute("SELECT * FROM environmental_records ORDER BY id ASC").fetchall()],
                "citizen_reports": [dict(r) for r in conn.execute("SELECT * FROM citizen_reports ORDER BY id ASC").fetchall()],
                "planting_zones": [dict(r) for r in conn.execute("SELECT * FROM planting_zones ORDER BY id ASC").fetchall()],
            },
        }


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

    try:
        file_storage.stream.seek(0)
    except Exception:
        pass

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
    folder = "bmsitm_trees"
    public_id = f"{tree_code.lower()}_{uuid.uuid4().hex[:8]}" if tree_code else f"tree_{uuid.uuid4().hex[:10]}"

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
