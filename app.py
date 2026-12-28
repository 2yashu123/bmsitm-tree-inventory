"""BMSIT&M AI-Powered Campus Tree Inventory, Health Monitoring & Smart Replantation System.

Preserves and upgrades the existing EcoCanopy / BMSIT&M Flask + SQLite/PostgreSQL +
Leaflet.js platform with:
  - Module 1: Multi-organ AI tree identification (Pl@ntNet v2 / Gemini Vision) + GBIF validation
  - Module 2: Original photograph management + full photo history (`tree_photos`) & comparison
  - Module 3: Complete digital tree profiles (`BMS-T001`+) with morphology, DBH, biomass, CO2 & O2
  - Module 4: Advanced natural-language search (ID, names, medicinal uses, environmental benefits)
  - Module 5: Interactive Leaflet.js campus GIS map (Street + Esri Satellite, species/health/zone filters)
  - Module 6: 5-category health monitoring, full inspection history, timeline chart & urgent alerts
  - Module 7: Preliminary visual tree health screening (Gemini Vision / honest local color fallback)
  - Module 8: Smart 12-factor Top-5 tree replacement engine with side-by-side comparison
  - Module 9: Peer-reviewed CO2e stock, annual CO2 sequestration & O2 estimation (Chave 2014 / IPCC / Nowak)
  - Module 10: Replanting priority, green-cover density analysis & plantation lifecycle tracking
  - Module 11: Local Level-H QR plaques + batch printable campus QR sheet (`/qr-tags`)
  - Module 12: Dynamic 7-chart clickable analytics dashboard
  - Module 13: 9 report types exported as CSV (UTF-8 BOM), Excel (.xlsx), and PDF (with embedded photos)
  - Module 14: Live `/transparency` page + accurate dataset/DB/AI/architecture docs
  - Module 16: Persistent SQLite/PostgreSQL + Cloudinary/DATA_DIR photos + JSON/SQLite backup & restore
"""

from __future__ import annotations

import functools
import json
import math
import os
import re
import secrets
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Callable, Iterator

import qrcode
from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    stream_with_context,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from services.ai_agent import (
    get_agent_provider_status,
    retrieve_complete_botanical_profile,
    run_identification_agent_stream,
)
from services.botanical_ai import (
    ALLOWED_ORGANS,
    CANONICAL_SPECIES_KB,
    VERIFIED_SPECIES_KB,
    analyze_tree_health_image,
    build_botanical_links,
    build_search_suggestions,
    get_ai_provider_status,
    identify_tree_images,
    lookup_local_species,
    recommend_replacement_trees,
    recommend_replacement_trees_v2,
    search_species_catalog_and_gbif,
    smart_search_trees,
    verify_species_with_gbif,
)
from services.db import (
    create_auto_sqlite_backup,
    export_backup_payload,
    flush_sqlite_db,
    get_storage_backend_info,
    init_schema,
    inspect_table_counts,
    is_postgres_url,
    list_auto_backups,
    open_connection,
    save_original_photo,
    validate_original_image,
)
from services.ecology import (
    METHODOLOGY_DOCS,
    calculate_ecosystem_metrics,
    project_replacement_recovery,
)
from services.reports import (
    REPORT_TITLES,
    build_report_dataset,
    export_csv_response,
    export_excel_response,
    export_pdf_response,
)

# ---------------------------------------------------------------------------
# Configuration & Directory Initialization
# ---------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_dotenv_file(env_path: str) -> None:
    """Tiny stdlib .env loader (never overrides existing environment variables)."""
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8-sig") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                key = k.strip()
                val = v.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except Exception:
        pass


_load_dotenv_file(os.path.join(BASE_DIR, ".env"))

DATA_DIR = (os.environ.get("DATA_DIR") or "").strip()
DATABASE_URL = (os.environ.get("DATABASE_URL") or "").strip() or None

STATIC_DIR = os.path.join(BASE_DIR, "static")
DB_PATH = os.path.join(DATA_DIR, "trees.db") if DATA_DIR else os.path.join(BASE_DIR, "trees.db")
UPLOAD_FOLDER = (
    os.path.join(DATA_DIR, "uploads") if DATA_DIR else os.path.join(STATIC_DIR, "uploads")
)
QR_FOLDER = (
    os.path.join(DATA_DIR, "qrcodes") if DATA_DIR else os.path.join(STATIC_DIR, "qrcodes")
)
PLACEHOLDER_REL = "images/tree-placeholder.svg"

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(QR_FOLDER, exist_ok=True)

# Verified coordinates: BMS Institute of Technology and Management (BMSIT&M), Yelahanka, Bengaluru
MAP_CENTER_LAT = 13.1331
MAP_CENTER_LNG = 77.5685

SPECIES_CATEGORIES = ["Native", "Exotic"]
ALL_LEGACY_CATEGORIES = ["Native", "Exotic", "Medicinal", "Ornamental"]

# Standardized 5 Health Categories (backward-compatible with legacy 'Critical / Dry' & 'No More (Removed/Fallen)')
HEALTH_STATUSES = [
    "Healthy",
    "Needs Attention",
    "Critical",
    "Dry / Dead",
    "Lost / Removed",
]
LOST_STATUS = "Lost / Removed"
LEGACY_LOST_STATUSES = {"Lost / Removed", "No More (Removed/Fallen)"}
DEAD_STATUSES = {"Dry / Dead"}

LOSS_REASONS = [
    "Storm Damage",
    "Disease / Rot",
    "Campus Construction",
    "Old Age",
    "Root Instability",
    "Drought / Heat Stress",
    "Other",
]
MICRO_ENVIRONMENTS = [
    "High Dust / Roadside Pollution",
    "Open Sunny Lawn",
    "Shaded / Moist Courtyard",
    "Waterlogged / Low-Lying",
]
AIR_QUALITY_CONTEXTS = [
    "High PM2.5 / Vehicle Exhaust",
    "Moderate Urban Air",
    "Heat Island / High UV",
]
SUNLIGHT_OPTIONS = ["Full Sun", "Partial Shade", "Deep Shade"]
SOIL_TYPE_OPTIONS = ["Red Loam", "Sandy", "Clay", "Compacted Urban", "Rocky"]
SOIL_MOISTURE_OPTIONS = ["Dry", "Moderate", "Moist", "Waterlogged"]
WATER_AVAIL_OPTIONS = ["Low", "Rainfed Only", "Moderate", "High"]
PLANTING_SPACE_OPTIONS = ["Large", "Medium", "Small", "Narrow Median"]
ROOT_CLEARANCE_OPTIONS = ["Deep / Open Soil", "Moderate", "Near Pavement / Utilities"]
SIZE_PREF_OPTIONS = ["Any", "Large", "Medium", "Small"]
PRIORITY_OPTIONS = ["High", "Medium", "Low"]
PLANTATION_STATUSES = ["Proposed", "Scheduled", "Planted", "Monitoring", "Cancelled"]
PHOTO_TYPES = [
    ("full_tree", "Full Tree"),
    ("leaf", "Leaf"),
    ("bark", "Bark / Trunk"),
    ("flower", "Flower"),
    ("fruit", "Fruit"),
    ("inspection", "Inspection"),
]
ISSUE_TYPES = [
    "Dry / Wilting",
    "Pest / Disease",
    "Physical Damage",
    "Tree Fallen / Lost",
    "Other",
]
COMMON_ZONES = [
    "Academic Block Lawn",
    "Main Gate Avenue",
    "Library & Admin Plaza",
    "Mechanical / Lab Courtyard",
    "Hostel Green Belt",
    "Sports Ground Perimeter",
    "Canteen & Student Walkway",
    "East Boundary Drainage Edge",
]

LEGACY_SAMPLE_CODES = [f"TREE-{i:03d}" for i in range(1, 9)]
CURRENT_SAMPLE_CODES = [f"BMS-T{i:03d}" for i in range(1, 9)]

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "bmsitm-ecocanopy-tree-inventory-dev-secret-change-in-prod"
)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB for multi-organ AI uploads
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
if os.environ.get("FORCE_HTTPS_COOKIES") == "1":
    app.config["SESSION_COOKIE_SECURE"] = True
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["QR_FOLDER"] = QR_FOLDER


# ---------------------------------------------------------------------------
# Database Helpers
# ---------------------------------------------------------------------------


@contextmanager
def get_db() -> Iterator[Any]:
    with open_connection(DB_PATH, DATABASE_URL) as conn:
        yield conn


def _seed_env_admin() -> None:
    """Seed an admin account automatically only if ADMIN_PASSWORD env var is set."""
    admin_pw = (os.environ.get("ADMIN_PASSWORD") or "").strip()
    admin_user = (os.environ.get("ADMIN_USERNAME") or "admin").strip().lower()
    if not admin_pw or not admin_user:
        return
    with get_db() as conn:
        exists = conn.execute(
            "SELECT id FROM users WHERE LOWER(username) = ?", (admin_user,)
        ).fetchone()
        if not exists:
            conn.execute(
                """
                INSERT INTO users (username, display_name, password_hash, role, created_at)
                VALUES (?, ?, ?, 'admin', ?)
                """,
                (
                    admin_user,
                    "Administrator",
                    generate_password_hash(admin_pw),
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                ),
            )


def init_db() -> None:
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(QR_FOLDER, exist_ok=True)
    init_schema(DB_PATH, DATABASE_URL)
    _seed_env_admin()
    create_auto_sqlite_backup(DB_PATH, DATABASE_URL)


# ---------------------------------------------------------------------------
# Security: CSRF Protection & Role-Based Authentication
# ---------------------------------------------------------------------------


def get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def _is_valid_csrf() -> bool:
    if app.config.get("WTF_CSRF_ENABLED") is False:
        return True
    expected = session.get("_csrf_token")
    provided = (
        request.form.get("csrf_token")
        or request.headers.get("X-CSRFToken")
        or ""
    )
    return bool(expected and provided and secrets.compare_digest(expected, provided))


@app.before_request
def enforce_csrf_on_post() -> Any:
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if not _is_valid_csrf():
            if request.path.startswith("/api/"):
                return jsonify({"error": "Invalid or missing CSRF token. Refresh the page and retry."}), 400
            flash("Your session expired or the form token was invalid. Please try again.", "danger")
            return redirect(request.referrer or url_for("dashboard"))
    return None


def get_current_user() -> dict[str, Any] | None:
    uid = session.get("user_id")
    if not uid:
        return None
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT id, username, display_name, role, created_at FROM users WHERE id = ?",
                (uid,),
            ).fetchone()
            return dict(row) if row else None
    except Exception:
        return None


def has_any_users() -> bool:
    try:
        with get_db() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
            return bool(row and int(row["cnt"]) > 0)
    except Exception:
        return False


def login_required(view: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        user = get_current_user()
        if not user:
            flash("Please sign in (Surveyor or Admin account) to perform this action.", "info")
            if not has_any_users():
                return redirect(url_for("setup_admin", next=request.full_path.rstrip("?")))
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        user = get_current_user()
        if not user:
            flash("Admin sign-in is required for this operation.", "warning")
            if not has_any_users():
                return redirect(url_for("setup_admin", next=request.full_path.rstrip("?")))
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        if user.get("role") != "admin":
            flash("This action is restricted to Administrator accounts.", "danger")
            return redirect(request.referrer or url_for("dashboard"))
        return view(*args, **kwargs)
    return wrapped


def _safe_next_url(target: str | None) -> str:
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("dashboard")


# ---------------------------------------------------------------------------
# Helpers: Normalization, Media, QR, Tree Codes & Ecosystem Enrichment
# ---------------------------------------------------------------------------


def safe_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
        if not math.isfinite(parsed):
            return default
        return parsed
    except (ValueError, TypeError):
        return default


def normalize_health_status(raw: str | None) -> str:
    """Map legacy DB health status values cleanly onto the 5 standard health categories."""
    s = (raw or "Healthy").strip()
    low = s.lower()
    if low in ("no more (removed/fallen)", "lost / removed", "removed", "fallen"):
        return "Lost / Removed"
    if low in ("dry / dead", "dead", "dry"):
        return "Dry / Dead"
    if low in ("critical / dry", "critical"):
        return "Critical"
    if "attention" in low:
        return "Needs Attention"
    return "Healthy"


def normalize_category(raw: str | None) -> str:
    c = (raw or "Native").strip()
    if c == "Exotic":
        return "Exotic"
    if c in ("Native", "Medicinal", "Ornamental"):
        return c
    return "Native"


def is_lost_status(raw: str | None) -> bool:
    return normalize_health_status(raw) == LOST_STATUS


def is_dead_or_lost(raw: str | None) -> bool:
    return normalize_health_status(raw) in (LOST_STATUS, "Dry / Dead")


def infer_air_quality_from_micro(micro_environment: str | None) -> str:
    micro = (micro_environment or "").strip()
    if micro == "High Dust / Roadside Pollution":
        return "High PM2.5 / Vehicle Exhaust"
    if micro == "Open Sunny Lawn":
        return "Heat Island / High UV"
    return "Moderate Urban Air"


def is_external_url(path: str | None) -> bool:
    if not path:
        return False
    lower = str(path).strip().lower()
    return lower.startswith("https://") or lower.startswith("http://")


def _safe_media_abs(folder: str, filename: str) -> str | None:
    if not filename or ".." in filename or filename.startswith(("/", "\\")):
        return None
    norm = os.path.normpath(os.path.join(folder, filename))
    if not norm.startswith(os.path.normpath(folder)):
        return None
    return norm


def resolve_static_media_url(rel_path: str | None) -> str:
    if rel_path:
        raw = str(rel_path).strip()
        if is_external_url(raw):
            return raw
        normalized = raw.replace("\\", "/").lstrip("/")
        if ".." not in normalized:
            if normalized.startswith("uploads/"):
                fname = normalized[len("uploads/"):]
                candidate = _safe_media_abs(UPLOAD_FOLDER, fname)
                if candidate and os.path.isfile(candidate):
                    return url_for("serve_upload", filename=fname)
                legacy = _safe_media_abs(os.path.join(STATIC_DIR, "uploads"), fname)
                if legacy and os.path.isfile(legacy):
                    return url_for("static", filename=normalized)
            elif normalized.startswith("qrcodes/"):
                fname = normalized[len("qrcodes/"):]
                candidate = _safe_media_abs(QR_FOLDER, fname)
                if candidate and os.path.isfile(candidate):
                    return url_for("serve_qrcode", filename=fname)
                legacy = _safe_media_abs(os.path.join(STATIC_DIR, "qrcodes"), fname)
                if legacy and os.path.isfile(legacy):
                    return url_for("static", filename=normalized)
            else:
                abs_target = os.path.normpath(os.path.join(STATIC_DIR, normalized))
                if abs_target.startswith(os.path.normpath(STATIC_DIR)) and os.path.isfile(abs_target):
                    return url_for("static", filename=normalized)
    return url_for("static", filename=PLACEHOLDER_REL)


def file_exists_in_static(rel_path: str | None) -> bool:
    if not rel_path:
        return False
    if is_external_url(rel_path):
        return True
    normalized = str(rel_path).replace("\\", "/").lstrip("/")
    if ".." in normalized:
        return False
    if normalized.startswith("uploads/"):
        fname = normalized[len("uploads/"):]
        c1 = _safe_media_abs(UPLOAD_FOLDER, fname)
        c2 = _safe_media_abs(os.path.join(STATIC_DIR, "uploads"), fname)
        return bool((c1 and os.path.isfile(c1)) or (c2 and os.path.isfile(c2)))
    if normalized.startswith("qrcodes/"):
        fname = normalized[len("qrcodes/"):]
        c1 = _safe_media_abs(QR_FOLDER, fname)
        c2 = _safe_media_abs(os.path.join(STATIC_DIR, "qrcodes"), fname)
        return bool((c1 and os.path.isfile(c1)) or (c2 and os.path.isfile(c2)))
    abs_target = os.path.normpath(os.path.join(STATIC_DIR, normalized))
    return abs_target.startswith(os.path.normpath(STATIC_DIR)) and os.path.isfile(abs_target)


@app.route("/media/uploads/<path:filename>")
def serve_upload(filename: str) -> Response:
    if _safe_media_abs(UPLOAD_FOLDER, filename) and os.path.isfile(os.path.join(UPLOAD_FOLDER, filename)):
        return send_from_directory(UPLOAD_FOLDER, filename)
    fallback_dir = os.path.join(STATIC_DIR, "uploads")
    if _safe_media_abs(fallback_dir, filename) and os.path.isfile(os.path.join(fallback_dir, filename)):
        return send_from_directory(fallback_dir, filename)
    abort(404)


@app.route("/media/qrcodes/<path:filename>")
def serve_qrcode(filename: str) -> Response:
    if _safe_media_abs(QR_FOLDER, filename) and os.path.isfile(os.path.join(QR_FOLDER, filename)):
        return send_from_directory(QR_FOLDER, filename)
    fallback_dir = os.path.join(STATIC_DIR, "qrcodes")
    if _safe_media_abs(fallback_dir, filename) and os.path.isfile(os.path.join(fallback_dir, filename)):
        return send_from_directory(fallback_dir, filename)
    abort(404)


def generate_tree_qr(tree_id: int, tree_code: str, base_url: str | None = None) -> str:
    os.makedirs(QR_FOLDER, exist_ok=True)
    configured_base = (os.environ.get("PUBLIC_BASE_URL") or "").strip()
    if configured_base:
        target_url = f"{configured_base.rstrip('/')}/tree/{tree_id}"
    elif base_url:
        target_url = f"{base_url.rstrip('/')}/tree/{tree_id}"
    else:
        try:
            target_url = url_for("tree_profile", tree_id=tree_id, _external=True)
        except RuntimeError:
            target_url = f"http://127.0.0.1:5000/tree/{tree_id}"

    safe_code = secure_filename(tree_code) or f"tree_{tree_id}"
    filename = f"qr_{safe_code}_{tree_id}.png"
    full_path = os.path.join(QR_FOLDER, filename)

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=8,
        border=2,
    )
    qr.add_data(target_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f3d2e", back_color="white").convert("RGB")
    img.save(full_path)
    return f"qrcodes/{filename}"


def generate_next_tree_code(conn: Any) -> str:
    """Auto-assign sequential unique BMS-T001, BMS-T002, BMS-T003... IDs."""
    rows = conn.execute("SELECT tree_code FROM trees").fetchall()
    existing = {str(r["tree_code"] or "").strip().upper() for r in rows}
    max_num = 0
    for code in existing:
        match = re.match(r"^(?:BMS-T|TREE-)(\d+)$", code, flags=re.IGNORECASE)
        if match:
            max_num = max(max_num, int(match.group(1)))
    next_n = max_num + 1
    while f"BMS-T{next_n:03d}" in existing:
        next_n += 1
    return f"BMS-T{next_n:03d}"


def _record_tree_photo(
    conn: Any,
    tree_id: int,
    photo_path: str,
    photo_type: str = "full_tree",
    caption: str = "",
    uploaded_by: str = "",
    inspection_id: int | None = None,
) -> None:
    if not photo_path:
        return
    clean_type = photo_type if photo_type in {k for k, _ in PHOTO_TYPES} else "full_tree"
    conn.execute(
        """
        INSERT INTO tree_photos (tree_id, inspection_id, photo_path, photo_type, caption, uploaded_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            tree_id,
            inspection_id,
            photo_path,
            clean_type,
            (caption or "").strip(),
            (uploaded_by or "").strip(),
            datetime.now().strftime("%Y-%m-%d %H:%M"),
        ),
    )


def _record_gps_location(
    conn: Any,
    tree_id: int,
    latitude: float | None,
    longitude: float | None,
    campus_zone: str = "",
    location_description: str = "",
    gps_accuracy_m: float | None = None,
    location_source: str = "Manual",
    capture_date: str | None = None,
) -> None:
    """Append a real verified GPS/Manual location snapshot (never inserts NULL/fabricated coords)."""
    if latitude is None or longitude is None:
        return
    if not (-90.0 <= float(latitude) <= 90.0) or not (-180.0 <= float(longitude) <= 180.0):
        return
    clean_source = "GPS" if str(location_source or "").strip().upper() == "GPS" else "Manual"
    conn.execute(
        """
        INSERT INTO gps_locations (
            tree_id, latitude, longitude, campus_zone, location_description,
            gps_accuracy_m, capture_date, location_source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            tree_id,
            float(latitude),
            float(longitude),
            (campus_zone or "").strip(),
            (location_description or "").strip(),
            float(gps_accuracy_m) if gps_accuracy_m is not None else None,
            capture_date or datetime.now().strftime("%Y-%m-%d %H:%M"),
            clean_source,
        ),
    )


def _record_environmental_snapshot(
    conn: Any,
    tree_id: int,
    girth_cm: float,
    height_m: float,
    wood_density: float | None = None,
    growth_rate: str = "medium",
    health_status: str = "Healthy",
    calculation_date: str | None = None,
) -> None:
    """Append an explicitly-labeled ESTIMATED carbon/biomass snapshot when real measurements exist."""
    if girth_cm <= 0 or height_m <= 0:
        return
    metrics = calculate_ecosystem_metrics(
        girth_cm, height_m, wood_density=wood_density, growth_rate=growth_rate, health_status=health_status
    )
    conn.execute(
        """
        INSERT INTO environmental_records (
            tree_id, dbh_cm, agb_kg, bgb_kg, biomass_estimate_kg,
            carbon_stock_kg, co2_equivalent_kg, annual_co2_kg, annual_o2_kg,
            estimation_method, is_estimated, calculation_date
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """,
        (
            tree_id,
            metrics["dbh_cm"],
            metrics["agb_kg"],
            metrics["bgb_kg"],
            metrics["total_biomass_kg"],
            metrics["carbon_stored_kg"],
            metrics["co2_stored_kg"],
            metrics["annual_co2_kg"],
            metrics["annual_o2_kg"],
            "Chave et al. (2014) + IPCC (2006) + Nowak et al. (2007) [ESTIMATED]",
            calculation_date or datetime.now().strftime("%Y-%m-%d %H:%M"),
        ),
    )
    conn.execute(
        """
        UPDATE trees
        SET dbh_cm = ?,
            measurements_verified = 1,
            field_data_status = CASE
                WHEN latitude IS NOT NULL AND longitude IS NOT NULL THEN 'Complete'
                ELSE 'Pending Field Survey'
            END
        WHERE id = ?
        """,
        (metrics["dbh_cm"], tree_id),
    )


def mark_tree_as_lost(
    conn: Any,
    tree_id: int,
    loss_reason: str,
    loss_date: str | None = None,
    air_quality_context: str | None = None,
    notes: str | None = None,
    photo_path: str | None = None,
    log_inspection: bool = True,
    inspector_name: str = "",
) -> dict[str, Any]:
    tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
    if not tree:
        raise LookupError(f"Tree {tree_id} not found.")

    clean_reason = (loss_reason or "Other").strip() or "Other"
    clean_date = (loss_date or date.today().isoformat()).strip() or date.today().isoformat()
    clean_air = (
        air_quality_context.strip()
        if air_quality_context and air_quality_context.strip() in AIR_QUALITY_CONTEXTS
        else infer_air_quality_from_micro(tree["micro_environment"])
    )
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    conn.execute(
        """
        UPDATE trees
        SET health_status = ?, loss_reason = ?, loss_date = ?, last_inspection_date = ?, updated_at = ?
        WHERE id = ?
        """,
        (LOST_STATUS, clean_reason, clean_date, clean_date, now_ts, tree_id),
    )

    if log_inspection:
        insp_notes = (notes or "").strip() or (
            f"Tree marked as {LOST_STATUS}. Reason: {clean_reason}."
        )
        cur_insp = conn.execute(
            """
            INSERT INTO inspections (
                tree_id, inspection_date, health_status, girth_cm, notes, photo_path, inspector_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tree_id, clean_date, LOST_STATUS, safe_float(tree["girth_cm"]),
                insp_notes, photo_path or tree["photo_path"] or "", inspector_name,
            ),
        )
        if photo_path:
            _record_tree_photo(
                conn, tree_id, photo_path, photo_type="inspection",
                caption=f"Loss record photo: {clean_reason}", uploaded_by=inspector_name,
                inspection_id=int(cur_insp.lastrowid) if cur_insp.lastrowid else None,
            )

    rec = recommend_replacement_trees_v2(
        micro_environment=tree["micro_environment"],
        air_quality_context=clean_air,
        top_n=5,
    )
    existing_zone = conn.execute(
        """
        SELECT id FROM planting_zones
        WHERE previous_tree_code = ? AND origin_type = 'Lost Tree Replacement'
        """,
        (tree["tree_code"],),
    ).fetchone()

    zone_notes = (
        f"Auto-generated replacement plan for lost tree {tree['tree_code']} "
        f"({tree['common_name']}). Reason: {clean_reason} on {clean_date}."
    )
    if notes and notes.strip():
        zone_notes += f" {notes.strip()}"

    top_score = float(rec["species"][0]["suitability_score"]) if rec.get("species") else None
    rec_explanation = rec.get("rationale") or ""
    raw_tree_lat = tree["latitude"]
    raw_tree_lng = tree["longitude"]
    lost_lat = safe_float(raw_tree_lat) if raw_tree_lat is not None and str(raw_tree_lat) != "" else None
    lost_lng = safe_float(raw_tree_lng) if raw_tree_lng is not None and str(raw_tree_lng) != "" else None

    if existing_zone:
        zone_id = int(existing_zone["id"])
        conn.execute(
            """
            UPDATE planting_zones
            SET zone_name = ?, latitude = ?, longitude = ?, micro_environment = ?,
                air_quality_context = ?, recommended_species = ?, priority = 'High',
                previous_tree_id = ?, suitability_score = ?, recommendation_explanation = ?,
                notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                tree["zone_name"] or "Campus Loss Site",
                lost_lat,
                lost_lng,
                tree["micro_environment"], clean_air,
                rec["recommended_species_text"], tree_id, top_score, rec_explanation,
                zone_notes, now_ts, zone_id,
            ),
        )
    else:
        cursor = conn.execute(
            """
            INSERT INTO planting_zones (
                zone_name, latitude, longitude, micro_environment,
                air_quality_context, origin_type, previous_tree_code, previous_tree_id,
                recommended_species, suitability_score, recommendation_explanation,
                priority, plantation_status, notes,
                sunlight, soil_type, soil_moisture, water_availability,
                planting_space, root_clearance, avg_temp_c, rainfall_mm,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, 'Lost Tree Replacement', ?, ?, ?, ?, ?, 'High', 'Proposed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tree["zone_name"] or "Campus Loss Site",
                lost_lat,
                lost_lng,
                tree["micro_environment"], clean_air, tree["tree_code"], tree_id,
                rec["recommended_species_text"], top_score, rec_explanation, zone_notes,
                rec["inputs"]["sunlight"], rec["inputs"]["soil_type"],
                rec["inputs"]["soil_moisture"], rec["inputs"]["water_availability"],
                rec["inputs"]["planting_space"], rec["inputs"]["root_clearance"],
                rec["inputs"]["avg_temp_c"], rec["inputs"]["rainfall_mm"],
                now_ts, now_ts,
            ),
        )
        zone_id = int(cursor.lastrowid)

    return {"zone_id": zone_id, "recommendation": rec, "loss_date": clean_date}


def enrich_tree_row(row: Any) -> dict[str, Any]:
    data = dict(row)
    raw_lat = data.get("latitude")
    raw_lng = data.get("longitude")
    gps_flag = data.get("gps_verified")
    has_gps = (
        raw_lat is not None
        and raw_lng is not None
        and str(raw_lat) != ""
        and str(raw_lng) != ""
        and (gps_flag is None or int(gps_flag) != 0)
    )
    data["has_gps"] = has_gps
    data["latitude"] = safe_float(raw_lat) if has_gps else None
    data["longitude"] = safe_float(raw_lng) if has_gps else None

    girth_val = safe_float(data.get("girth_cm"), 0.0)
    height_val = safe_float(data.get("height_m"), 0.0)
    meas_flag = data.get("measurements_verified")
    has_measurements = girth_val > 0 and height_val > 0 and (meas_flag is None or int(meas_flag) != 0)
    data["has_measurements"] = has_measurements
    data["girth_cm"] = girth_val
    data["height_m"] = height_val
    data["field_data_status"] = data.get("field_data_status") or (
        "Complete" if (has_gps and has_measurements) else "Pending Field Survey"
    )

    data["common_name"] = data.get("common_name") or "Unnamed Tree"
    data["scientific_name"] = data.get("scientific_name") or "Unidentified"
    data["kannada_name"] = data.get("kannada_name") or ""
    data["family_name"] = data.get("family_name") or ""
    data["genus"] = data.get("genus") or ""
    data["species_epithet"] = data.get("species_epithet") or ""
    data["species_category"] = normalize_category(data.get("species_category"))
    data["health_status_raw"] = data.get("health_status") or "Healthy"
    data["health_status"] = normalize_health_status(data.get("health_status"))
    data["zone_name"] = data.get("zone_name") or ("Pending Zone" if not has_gps else "Academic Block Lawn")
    data["micro_environment"] = data.get("micro_environment") or MICRO_ENVIRONMENTS[1]
    data["characteristics"] = data.get("characteristics") or ""
    data["ecological_uses"] = data.get("ecological_uses") or ""
    data["medicinal_uses"] = data.get("medicinal_uses") or ""
    data["parts_used"] = data.get("parts_used") or ""
    data["environmental_benefits"] = data.get("environmental_benefits") or ""
    data["soil_conservation"] = data.get("soil_conservation") or ""
    data["climate_suitability"] = data.get("climate_suitability") or ""
    data["average_height_info"] = data.get("average_height_info") or ""
    data["growth_characteristics"] = data.get("growth_characteristics") or ""
    data["visual_explanation"] = data.get("visual_explanation") or ""
    data["identification_date"] = data.get("identification_date") or ""
    try:
        data["botanical_sources"] = json.loads(data.get("botanical_sources_json") or "[]")
    except Exception:
        data["botanical_sources"] = []

    # Supplement missing morphology fields seamlessly from verified local KB (display fallback only)
    local_kb = lookup_local_species(data["scientific_name"]) or {}
    data["leaf_characteristics"] = data.get("leaf_characteristics") or local_kb.get("leaf_characteristics", "")
    data["bark_characteristics"] = data.get("bark_characteristics") or local_kb.get("bark_characteristics", "")
    data["flowering_info"] = data.get("flowering_info") or local_kb.get("flowering_info", "")
    data["fruit_info"] = data.get("fruit_info") or local_kb.get("fruit_info", "")
    data["growing_conditions"] = data.get("growing_conditions") or local_kb.get("growing_conditions", "")
    data["geographical_distribution"] = data.get("geographical_distribution") or local_kb.get("geographical_distribution", "")

    wood_density_val = data.get("wood_density")
    if wood_density_val is None or wood_density_val == "":
        wood_density_val = local_kb.get("wood_density")
    growth_rate = local_kb.get("growth_rate", "medium")

    data["loss_reason"] = data.get("loss_reason") or ""
    data["loss_date"] = data.get("loss_date") or ""
    data["last_inspection_date"] = data.get("last_inspection_date") or (data.get("created_at") or "")[:10]
    data["record_source"] = (data.get("record_source") or "verified").lower()
    data["is_sample"] = data["record_source"] == "sample"
    data["ai_identified"] = bool(data.get("ai_identified"))
    data["ai_confidence"] = (
        round(safe_float(data["ai_confidence"]), 1)
        if data.get("ai_confidence") is not None and data.get("ai_confidence") != ""
        else None
    )
    data["ai_provider"] = data.get("ai_provider") or ""
    data["gbif_usage_key"] = data.get("gbif_usage_key") or ""
    data["botanical_source_url"] = data.get("botanical_source_url") or ""
    data["updated_at"] = data.get("updated_at") or data.get("created_at") or ""
    data["created_by"] = data.get("created_by") or ""
    data["is_lost"] = data["health_status"] == LOST_STATUS
    data["is_dead"] = data["health_status"] == "Dry / Dead"
    data["growth_rate"] = growth_rate

    metrics = calculate_ecosystem_metrics(
        data["girth_cm"] if has_measurements else 0.0,
        data["height_m"] if has_measurements else 0.0,
        wood_density=safe_float(wood_density_val, 0.0) or None,
        growth_rate=growth_rate,
        health_status=data["health_status"],
    )
    data["metrics"] = metrics
    data["co2_kg"] = metrics["co2_stored_kg"]
    data["photo_url"] = resolve_static_media_url(data.get("photo_path"))
    data["has_photo"] = file_exists_in_static(data.get("photo_path"))
    data["qr_exists"] = file_exists_in_static(data.get("qr_path"))
    data["qr_url"] = resolve_static_media_url(data.get("qr_path")) if data["qr_exists"] else ""
    data["botanical_links"] = build_botanical_links(
        data["scientific_name"], data["gbif_usage_key"] or None
    )
    data["location_description"] = data.get("location_description") or ""
    data["remarks"] = data.get("remarks") or ""
    data["soil_requirements"] = data.get("soil_requirements") or ""
    data["sunlight_requirements"] = data.get("sunlight_requirements") or ""
    data["water_requirements"] = data.get("water_requirements") or ""
    data["climate_requirements"] = data.get("climate_requirements") or ""
    data["gps_source"] = data.get("gps_source") or ("Manual" if has_gps else "")
    data["gps_accuracy_m"] = (
        round(safe_float(data["gps_accuracy_m"]), 1)
        if data.get("gps_accuracy_m") is not None and data.get("gps_accuracy_m") != ""
        else None
    )
    data["is_verified"] = bool(1 if data.get("is_verified") is None else data.get("is_verified"))
    data["confirmed_by"] = data.get("confirmed_by") or ""
    data["confirmed_at"] = data.get("confirmed_at") or ""
    data["navigate_url"] = (
        f"https://www.google.com/maps/dir/?api=1&destination={data['latitude']:.6f},{data['longitude']:.6f}"
        if has_gps
        else ""
    )
    data["osm_url"] = (
        f"https://www.openstreetmap.org/?mlat={data['latitude']:.6f}&mlon={data['longitude']:.6f}#map=19/{data['latitude']:.6f}/{data['longitude']:.6f}"
        if has_gps
        else ""
    )
    return data


def compute_zone_green_cover_analysis(
    trees: list[dict[str, Any]],
    planting_zones: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compute campus zone density, canopy health, native share, and replanting priority flags."""
    zone_names = sorted({t["zone_name"] for t in trees if t.get("zone_name")} | {z["zone_name"] for z in planting_zones if z.get("zone_name")})
    if not zone_names:
        return []
    avg_trees = max(1.0, sum(1 for t in trees if not t["is_lost"]) / max(1, len(zone_names)))
    rows = []
    for zn in zone_names:
        zt = [t for t in trees if t["zone_name"] == zn]
        active = [t for t in zt if not t["is_lost"] and not t["is_dead"]]
        healthy = sum(1 for t in active if t["health_status"] == "Healthy")
        stressed = sum(1 for t in active if t["health_status"] in ("Needs Attention", "Critical"))
        dead = sum(1 for t in zt if t["is_dead"])
        lost = sum(1 for t in zt if t["is_lost"])
        native = sum(1 for t in active if t["species_category"] in ("Native", "Medicinal"))
        pending_rep = sum(1 for z in planting_zones if z["zone_name"] == zn and (z.get("plantation_status") or "Proposed") in ("Proposed", "Scheduled"))
        planted_rep = sum(1 for z in planting_zones if z["zone_name"] == zn and (z.get("plantation_status") or "") in ("Planted", "Monitoring"))
        native_pct = round((native / len(active)) * 100.0, 1) if active else 0.0
        healthy_pct = round((healthy / len(active)) * 100.0, 1) if active else 0.0
        co2_stored = round(sum(t["metrics"]["co2_stored_kg"] for t in active), 1)
        annual_co2 = round(sum(t["metrics"]["annual_co2_kg"] for t in active), 1)
        annual_o2 = round(sum(t["metrics"]["annual_o2_kg"] for t in active), 1)

        flags = []
        if lost > 0:
            flags.append("Lost tree site")
        if len(active) < max(2, round(avg_trees * 0.7)):
            flags.append("Low tree density / shade gap")
        if native_pct < 60 and active:
            flags.append("Needs native biodiversity")
        if stressed + dead > 0:
            flags.append("Urgent care needed")

        if lost > 0 or dead > 0 or (len(active) <= 1 and len(zt) > 0):
            suggested_priority = "High"
        elif stressed > 0 or len(active) < avg_trees or native_pct < 60:
            suggested_priority = "Medium"
        else:
            suggested_priority = "Low"

        rows.append({
            "zone_name": zn,
            "total": len(zt),
            "active": len(active),
            "healthy": healthy,
            "stressed": stressed,
            "dead": dead,
            "lost": lost,
            "native": native,
            "native_pct": native_pct,
            "healthy_pct": healthy_pct,
            "co2_stored_kg": co2_stored,
            "annual_co2_kg": annual_co2,
            "annual_o2_kg": annual_o2,
            "pending_replanting": pending_rep,
            "planted_replanting": planted_rep,
            "flags": flags,
            "suggested_priority": suggested_priority,
        })
    rows.sort(key=lambda r: ({"High": 0, "Medium": 1, "Low": 2}[r["suggested_priority"]], -r["lost"], r["active"]))
    return rows


def compute_canopy_summary(
    trees: list[dict[str, Any]],
    planting_zones: list[dict[str, Any]],
    pending_reports_count: int = 0,
    inspections: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    active_trees = [t for t in trees if not t["is_lost"] and not t["is_dead"]]
    dead_trees = [t for t in trees if t["is_dead"]]
    lost_trees = [t for t in trees if t["is_lost"]]
    standing_trees = [t for t in trees if not t["is_lost"]]

    healthy_count = sum(1 for t in active_trees if t["health_status"] == "Healthy")
    attention_count = sum(1 for t in active_trees if t["health_status"] == "Needs Attention")
    critical_count = sum(1 for t in active_trees if t["health_status"] == "Critical")
    dead_count = len(dead_trees)
    lost_count = len(lost_trees)

    active_total = len(active_trees)
    healthy_pct = round((healthy_count / active_total) * 100.0, 1) if active_total else 0.0

    co2_measured_count = sum(1 for t in active_trees if t.get("has_measurements"))
    annual_measured_count = sum(
        1 for t in active_trees
        if t.get("has_measurements") and t["metrics"]["annual_co2_kg"] > 0
    )
    missing_measurements_count = sum(1 for t in active_trees if not t.get("has_measurements"))

    active_co2_kg = round(sum(t["metrics"]["co2_stored_kg"] for t in active_trees if t.get("has_measurements")), 2)
    active_co2_tons = round(active_co2_kg / 1000.0, 3)
    active_biomass_kg = round(sum(t["metrics"]["total_biomass_kg"] for t in active_trees if t.get("has_measurements")), 2)
    active_carbon_kg = round(sum(t["metrics"]["carbon_stored_kg"] for t in active_trees if t.get("has_measurements")), 2)
    annual_co2_kg = round(sum(t["metrics"]["annual_co2_kg"] for t in active_trees if t.get("has_measurements")), 2)
    annual_o2_kg = round(sum(t["metrics"]["annual_o2_kg"] for t in active_trees if t.get("has_measurements")), 2)

    lost_co2_kg = round(sum(t["metrics"]["co2_stored_kg"] for t in lost_trees + dead_trees), 2)
    lost_carbon_kg = round(sum(t["metrics"]["carbon_stored_kg"] for t in lost_trees + dead_trees), 2)

    native_trees = [t for t in active_trees if t["species_category"] in ("Native", "Medicinal")]
    exotic_trees = [t for t in active_trees if t["species_category"] == "Exotic"]
    native_carbon_kg = round(sum(t["metrics"]["carbon_stored_kg"] for t in native_trees), 2)
    native_co2_kg = round(sum(t["metrics"]["co2_stored_kg"] for t in native_trees), 2)
    native_pct = round((len(native_trees) / active_total) * 100.0, 1) if active_total else 0.0

    unique_species = sorted({t["scientific_name"] for t in trees if t.get("scientific_name")})
    unique_zones = sorted({t["zone_name"] for t in trees if t.get("zone_name")})

    # Chart 1: Species-wise distribution
    species_count_map: dict[str, int] = {}
    species_co2_map: dict[str, float] = {}
    species_annual_map: dict[str, float] = {}
    zone_map: dict[str, int] = {}
    zone_lost_map: dict[str, int] = {}

    for t in trees:
        nm = t["common_name"].split("/")[0].strip()
        species_count_map[nm] = species_count_map.get(nm, 0) + 1
        zn = t["zone_name"] or "Unspecified"
        zone_map[zn] = zone_map.get(zn, 0) + 1
        if t["is_lost"] or t["is_dead"]:
            zone_lost_map[zn] = zone_lost_map.get(zn, 0) + 1
        else:
            species_co2_map[nm] = round(species_co2_map.get(nm, 0.0) + t["metrics"]["co2_stored_kg"], 1)
            species_annual_map[nm] = round(species_annual_map.get(nm, 0.0) + t["metrics"]["annual_co2_kg"], 1)

    sorted_species = sorted(species_count_map.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    sorted_species_co2 = sorted(species_co2_map.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    sorted_zones = sorted(zone_map.items(), key=lambda kv: (-kv[1], kv[0]))

    # Chart 6: Health changes over time (from inspections table grouped by YYYY-MM)
    month_buckets: dict[str, dict[str, int]] = {}
    for ins in (inspections or []):
        d_str = str(ins.get("inspection_date") or "")[:7]
        if len(d_str) != 7:
            continue
        if d_str not in month_buckets:
            month_buckets[d_str] = {s: 0 for s in HEALTH_STATUSES}
        st_norm = normalize_health_status(ins.get("health_status"))
        month_buckets[d_str][st_norm] = month_buckets[d_str].get(st_norm, 0) + 1
    sorted_months = sorted(month_buckets.keys())[-12:]

    # Chart 7: Tree loss vs replanting statistics per zone
    rep_proposed_map: dict[str, int] = {}
    rep_planted_map: dict[str, int] = {}
    for z in planting_zones:
        zn = z.get("zone_name") or "Unspecified"
        st = z.get("plantation_status") or "Proposed"
        if st in ("Planted", "Monitoring"):
            rep_planted_map[zn] = rep_planted_map.get(zn, 0) + 1
        elif st != "Cancelled":
            rep_proposed_map[zn] = rep_proposed_map.get(zn, 0) + 1
    loss_rep_zones = sorted(set(zone_lost_map.keys()) | set(rep_proposed_map.keys()) | set(rep_planted_map.keys()))

    pending_zones = sum(
        1 for z in planting_zones if (z.get("plantation_status") or "Proposed") in ("Proposed", "Scheduled")
    )
    high_priority_zones = sum(
        1 for z in planting_zones
        if z.get("priority") == "High" and (z.get("plantation_status") or "Proposed") in ("Proposed", "Scheduled")
    )

    today_dt = date.today()
    pending_inspection_count = 0
    for t in active_trees:
        if t.get("field_data_status") == "Pending Field Survey" or not t.get("has_measurements") or not t.get("has_gps"):
            pending_inspection_count += 1
            continue
        last_dt_str = (t.get("last_inspection_date") or "").strip()[:10]
        if not last_dt_str:
            pending_inspection_count += 1
            continue
        try:
            parsed_dt = datetime.strptime(last_dt_str, "%Y-%m-%d").date()
            if (today_dt - parsed_dt).days > 180:
                pending_inspection_count += 1
        except ValueError:
            pending_inspection_count += 1

    return {
        "total_records": len(trees),
        "active_trees": active_total,
        "standing_trees": len(standing_trees),
        "verified_count": sum(1 for t in trees if not t["is_sample"]),
        "sample_count": sum(1 for t in trees if t["is_sample"]),
        "pending_inspection_count": pending_inspection_count,
        "healthy_count": healthy_count,
        "healthy_pct": healthy_pct,
        "attention_count": attention_count,
        "critical_count": critical_count,
        "dead_count": dead_count,
        "lost_count": lost_count,
        "attention_and_critical": attention_count + critical_count,
        "urgent_count": critical_count + dead_count,
        "native_count": len(native_trees),
        "exotic_count": len(exotic_trees),
        "native_pct": native_pct,
        "native_carbon_kg": native_carbon_kg,
        "native_co2_kg": native_co2_kg,
        "total_species": len(unique_species),
        "campus_zones_count": len(unique_zones),
        "active_co2_kg": active_co2_kg,
        "active_co2_tons": active_co2_tons,
        "active_biomass_kg": active_biomass_kg,
        "active_carbon_kg": active_carbon_kg,
        "annual_co2_kg": annual_co2_kg,
        "annual_o2_kg": annual_o2_kg,
        "co2_measured_count": co2_measured_count,
        "annual_measured_count": annual_measured_count,
        "missing_measurements_count": missing_measurements_count,
        "has_co2_data": co2_measured_count > 0,
        "has_annual_data": annual_measured_count > 0,
        "lost_co2_kg": lost_co2_kg,
        "lost_carbon_kg": lost_carbon_kg,
        "pending_replanting_zones": pending_zones,
        "total_replanting_zones": len(planting_zones),
        "high_priority_zones": high_priority_zones,
        "pending_reports_count": pending_reports_count,
        "species_counts": {"Native": len(native_trees), "Exotic": len(exotic_trees)},
        "native_vs_exotic": {"Native": len(native_trees), "Exotic": len(exotic_trees)},
        "health_chart": {
            "labels": list(HEALTH_STATUSES),
            "values": [healthy_count, attention_count, critical_count, dead_count, lost_count],
        },
        "species_wise_chart": {
            "labels": [k for k, _ in sorted_species],
            "values": [v for _, v in sorted_species],
        },
        "co2_by_species_chart": {
            "labels": [k for k, _ in sorted_species_co2],
            "values": [v for _, v in sorted_species_co2],
            "annual_values": [species_annual_map.get(k, 0.0) for k, _ in sorted_species_co2],
        },
        "zone_chart": {
            "labels": [k for k, _ in sorted_zones],
            "values": [v for _, v in sorted_zones],
        },
        "health_over_time_chart": {
            "labels": sorted_months,
            "series": {
                st: [month_buckets[m].get(st, 0) for m in sorted_months]
                for st in HEALTH_STATUSES
            },
        },
        "loss_and_replanting_chart": {
            "labels": loss_rep_zones,
            "lost": [zone_lost_map.get(z, 0) for z in loss_rep_zones],
            "proposed": [rep_proposed_map.get(z, 0) for z in loss_rep_zones],
            "planted": [rep_planted_map.get(z, 0) for z in loss_rep_zones],
        },
        "car_km_equivalent": round(active_co2_kg / 0.192, 0) if active_co2_kg else 0,
    }


# ---------------------------------------------------------------------------
# Template Context & Filters
# ---------------------------------------------------------------------------


@app.template_filter("num")
def format_num(value: Any, decimals: int = 2) -> str:
    return f"{safe_float(value, 0.0):,.{decimals}f}"


@app.template_filter("status_slug")
def status_slug(status: str | None) -> str:
    norm = normalize_health_status(status)
    return {
        "Healthy": "healthy",
        "Needs Attention": "attention",
        "Critical": "critical",
        "Dry / Dead": "dead",
        "Lost / Removed": "lost",
    }.get(norm, "healthy")


@app.context_processor
def inject_globals() -> dict[str, Any]:
    pending_reports = 0
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM citizen_reports WHERE status = 'Pending'"
            ).fetchone()
            pending_reports = int(row["cnt"]) if row else 0
    except Exception:
        pending_reports = 0

    return {
        "APP_TITLE": "BMSIT&M Tree Inventory — AI Health & Smart Replantation",
        "MAP_CENTER_LAT": MAP_CENTER_LAT,
        "MAP_CENTER_LNG": MAP_CENTER_LNG,
        "SPECIES_CATEGORIES": SPECIES_CATEGORIES,
        "HEALTH_STATUSES": HEALTH_STATUSES,
        "LOST_STATUS": LOST_STATUS,
        "LOSS_REASONS": LOSS_REASONS,
        "MICRO_ENVIRONMENTS": MICRO_ENVIRONMENTS,
        "AIR_QUALITY_CONTEXTS": AIR_QUALITY_CONTEXTS,
        "SUNLIGHT_OPTIONS": SUNLIGHT_OPTIONS,
        "SOIL_TYPE_OPTIONS": SOIL_TYPE_OPTIONS,
        "SOIL_MOISTURE_OPTIONS": SOIL_MOISTURE_OPTIONS,
        "WATER_AVAIL_OPTIONS": WATER_AVAIL_OPTIONS,
        "PLANTING_SPACE_OPTIONS": PLANTING_SPACE_OPTIONS,
        "ROOT_CLEARANCE_OPTIONS": ROOT_CLEARANCE_OPTIONS,
        "SIZE_PREF_OPTIONS": SIZE_PREF_OPTIONS,
        "PRIORITY_OPTIONS": PRIORITY_OPTIONS,
        "PLANTATION_STATUSES": PLANTATION_STATUSES,
        "PHOTO_TYPES": PHOTO_TYPES,
        "ISSUE_TYPES": ISSUE_TYPES,
        "COMMON_ZONES": COMMON_ZONES,
        "REPORT_TITLES": REPORT_TITLES,
        "METHODOLOGY_DOCS": METHODOLOGY_DOCS,
        "NAV_PENDING_REPORTS": pending_reports,
        "TODAY_ISO": date.today().isoformat(),
        "CURRENT_USER": get_current_user(),
        "HAS_USERS": has_any_users(),
        "AI_STATUS": get_ai_provider_status(),
        "AGENT_STATUS": get_agent_provider_status(),
        "STORAGE_INFO": get_storage_backend_info(DB_PATH, DATABASE_URL),
        "csrf_token": get_csrf_token,
        "resolve_media_url": resolve_static_media_url,
    }


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------


@app.errorhandler(404)
def handle_404(_err: Any) -> tuple[str, int]:
    return render_template("error.html", code=404, title="Page or Record Not Found", message="The requested tree record or page could not be found."), 404


@app.errorhandler(RequestEntityTooLarge)
def handle_413(_err: Any) -> tuple[str, int]:
    return render_template("error.html", code=413, title="Upload Too Large", message="Please upload valid JPG, JPEG, PNG, or WEBP photographs (16 MB total limit)."), 413


@app.errorhandler(500)
def handle_500(_err: Any) -> tuple[Any, int]:
    if request.path.startswith("/api/"):
        return jsonify({"error": "Unexpected server error while processing your request. Please try again."}), 500
    return render_template("error.html", code=500, title="Unexpected Server Error", message="Something went wrong while processing your request. Please try again."), 500


# ---------------------------------------------------------------------------
# Authentication, Users & Backup/Recovery Routes
# ---------------------------------------------------------------------------


@app.route("/setup", methods=["GET", "POST"])
def setup_admin() -> str | Response:
    if has_any_users():
        flash("Administrator account is already initialized. Please sign in.", "info")
        return redirect(url_for("login"))

    next_url = request.args.get("next") or request.form.get("next") or ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        display_name = (request.form.get("display_name") or "Administrator").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        if len(username) < 3 or not re.match(r"^[a-z0-9._-]+$", username):
            flash("Username must be at least 3 characters (letters, numbers, ., _, -).", "danger")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
        elif password != confirm:
            flash("Passwords do not match.", "danger")
        else:
            with get_db() as conn:
                cur = conn.execute(
                    "INSERT INTO users (username, display_name, password_hash, role, created_at) VALUES (?, ?, ?, 'admin', ?)",
                    (username, display_name, generate_password_hash(password), datetime.now().strftime("%Y-%m-%d %H:%M")),
                )
                session["user_id"] = int(cur.lastrowid)
            flash(f"Welcome, {display_name}! Administrator account created and signed in.", "success")
            return redirect(_safe_next_url(next_url))

    return render_template("auth_login.html", setup_mode=True, next_url=next_url)


@app.route("/login", methods=["GET", "POST"])
def login() -> str | Response:
    if not has_any_users():
        return redirect(url_for("setup_admin", next=request.args.get("next") or ""))

    next_url = request.args.get("next") or request.form.get("next") or ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password") or ""
        with get_db() as conn:
            user = conn.execute("SELECT * FROM users WHERE LOWER(username) = ?", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = int(user["id"])
            flash(f"Signed in as {user['display_name']} ({user['role'].title()}).", "success")
            return redirect(_safe_next_url(next_url))
        flash("Invalid username or password.", "danger")

    return render_template("auth_login.html", setup_mode=False, next_url=next_url)


@app.route("/logout", methods=["POST"])
def logout() -> Response:
    session.pop("user_id", None)
    flash("Signed out successfully.", "info")
    return redirect(url_for("dashboard"))


@app.route("/admin/users", methods=["GET", "POST"])
@admin_required
def manage_users() -> str | Response:
    current = get_current_user()
    if request.method == "POST":
        action = (request.form.get("action") or "create").strip()
        if action == "delete":
            target_id = int(safe_float(request.form.get("user_id"), 0))
            if current and target_id == int(current["id"]):
                flash("You cannot delete your own active admin account.", "danger")
            else:
                with get_db() as conn:
                    conn.execute("DELETE FROM users WHERE id = ?", (target_id,))
                flash("User account removed.", "info")
        else:
            username = (request.form.get("username") or "").strip().lower()
            display_name = (request.form.get("display_name") or "").strip() or username
            role = (request.form.get("role") or "surveyor").strip()
            if role not in ("admin", "surveyor"):
                role = "surveyor"
            password = request.form.get("password") or ""
            if len(username) < 3 or not re.match(r"^[a-z0-9._-]+$", username):
                flash("Username must be at least 3 characters (letters, numbers, ., _, -).", "danger")
            elif len(password) < 8:
                flash("Password must be at least 8 characters.", "danger")
            else:
                try:
                    with get_db() as conn:
                        conn.execute(
                            "INSERT INTO users (username, display_name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                            (username, display_name, generate_password_hash(password), role, datetime.now().strftime("%Y-%m-%d %H:%M")),
                        )
                    flash(f"Created {role.title()} account '{username}'.", "success")
                except Exception:
                    flash(f"Username '{username}' already exists.", "danger")
        return redirect(url_for("manage_users"))

    with get_db() as conn:
        users = [
            dict(r)
            for r in conn.execute(
                "SELECT id, username, display_name, role, created_at FROM users ORDER BY role ASC, username ASC"
            ).fetchall()
        ]
    return render_template("admin_users.html", users=users)


@app.route("/admin/backup/json")
@admin_required
def backup_json() -> Response:
    payload = export_backup_payload(DB_PATH, DATABASE_URL)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="bmsitm_trees_backup_{stamp}.json"'},
    )


@app.route("/admin/backup/sqlite")
@admin_required
def backup_sqlite() -> Response:
    if is_postgres_url(DATABASE_URL):
        flash("Active backend is PostgreSQL; use JSON backup or managed pg_dump.", "info")
        return redirect(url_for("transparency"))
    if not os.path.isfile(DB_PATH):
        abort(404)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return send_file(DB_PATH, as_attachment=True, download_name=f"bmsitm_trees_{stamp}.db")


@app.route("/admin/restore/json", methods=["POST"])
@admin_required
def restore_json() -> Response:
    backup_file = request.files.get("backup_file")
    if not backup_file or not backup_file.filename:
        flash("Please choose a valid JSON backup file.", "danger")
        return redirect(url_for("transparency"))
    try:
        payload = json.loads(backup_file.read().decode("utf-8"))
        tables = payload.get("tables") or {}
        tree_rows = tables.get("trees") or []
    except Exception as exc:
        flash(f"Invalid backup JSON file: {exc}", "danger")
        return redirect(url_for("transparency"))

    restored = 0
    skipped = 0
    with get_db() as conn:
        for tr in tree_rows:
            code = str(tr.get("tree_code") or "").strip().upper()
            if not code:
                continue
            dup = conn.execute("SELECT id FROM trees WHERE UPPER(tree_code) = ?", (code,)).fetchone()
            if dup:
                skipped += 1
                continue
            raw_lat = tr.get("latitude")
            raw_lng = tr.get("longitude")
            has_r_gps = raw_lat is not None and raw_lng is not None and str(raw_lat) != "" and str(raw_lng) != ""
            r_lat = safe_float(raw_lat) if has_r_gps else None
            r_lng = safe_float(raw_lng) if has_r_gps else None
            r_girth = safe_float(tr.get("girth_cm"))
            r_height = safe_float(tr.get("height_m"))
            cur = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, girth_cm, height_m, health_status,
                    loss_reason, loss_date, latitude, longitude, zone_name,
                    micro_environment, characteristics, leaf_characteristics, bark_characteristics,
                    flowering_info, fruit_info, ecological_uses, medicinal_uses,
                    environmental_benefits, growing_conditions, geographical_distribution,
                    wood_density, last_inspection_date, photo_path, qr_path, record_source,
                    ai_identified, ai_confidence, ai_provider, botanical_source_url,
                    gbif_usage_key, gps_verified, measurements_verified, field_data_status,
                    created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code, tr.get("common_name") or "Unnamed Tree", tr.get("scientific_name") or "Unidentified",
                    tr.get("kannada_name") or "", normalize_category(tr.get("species_category")),
                    tr.get("family_name") or "", r_girth, r_height,
                    normalize_health_status(tr.get("health_status")), tr.get("loss_reason"), tr.get("loss_date"),
                    r_lat, r_lng,
                    tr.get("zone_name") or ("Pending Zone" if not has_r_gps else COMMON_ZONES[0]),
                    tr.get("micro_environment") or MICRO_ENVIRONMENTS[1],
                    tr.get("characteristics") or "", tr.get("leaf_characteristics") or "", tr.get("bark_characteristics") or "",
                    tr.get("flowering_info") or "", tr.get("fruit_info") or "", tr.get("ecological_uses") or "",
                    tr.get("medicinal_uses") or "", tr.get("environmental_benefits") or "",
                    tr.get("growing_conditions") or "", tr.get("geographical_distribution") or "",
                    tr.get("wood_density"), tr.get("last_inspection_date") or "", tr.get("photo_path") or "",
                    (tr.get("record_source") or "verified").lower(), int(bool(tr.get("ai_identified"))),
                    tr.get("ai_confidence"), tr.get("ai_provider") or "", tr.get("botanical_source_url") or "",
                    tr.get("gbif_usage_key") or "",
                    1 if has_r_gps else 0,
                    1 if (r_girth > 0 and r_height > 0) else 0,
                    "Complete" if (has_r_gps and r_girth > 0 and r_height > 0) else "Pending Field Survey",
                    tr.get("created_by") or "restore",
                    tr.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M"),
                    tr.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M"),
                ),
            )
            tid = int(cur.lastrowid)
            qr_rel = generate_tree_qr(tid, code, base_url=request.host_url.rstrip("/"))
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_rel, tid))
            if tr.get("photo_path"):
                _record_tree_photo(conn, tid, tr["photo_path"], "full_tree", "Restored from backup", "restore")
            if has_r_gps:
                _record_gps_location(
                    conn, tid, r_lat, r_lng, tr.get("zone_name") or "",
                    tr.get("location_description") or "", tr.get("gps_accuracy_m"),
                    tr.get("gps_source") or "Manual",
                )
            if r_girth > 0 and r_height > 0:
                _record_environmental_snapshot(
                    conn, tid, r_girth, r_height, wood_density=tr.get("wood_density"),
                    health_status=normalize_health_status(tr.get("health_status")),
                )
            restored += 1
    flash(f"Restore complete: {restored} tree record(s) imported, {skipped} duplicate(s) skipped safely.", "success")
    return redirect(url_for("transparency"))


# ---------------------------------------------------------------------------
# Routes: AI Tree Identification, Health Screening & Botanical APIs
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Routes: Automated AI Tree Identification Agent (Zero-Manual-Typing Flow)
# ---------------------------------------------------------------------------


def _extract_uploaded_images() -> tuple[list[tuple[bytes, str, str, str]], str | None]:
    mime_map = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
    images: list[tuple[bytes, str, str, str]] = []
    multi_files = request.files.getlist("photos")
    multi_organs = request.form.getlist("organs")
    if multi_files:
        for idx, fs in enumerate(multi_files[:5]):
            if not fs or not fs.filename:
                continue
            try:
                img_bytes, raw_name = validate_original_image(fs)
            except ValueError as exc:
                return [], str(exc)
            ext = raw_name.rsplit(".", 1)[1].lower()
            organ = (multi_organs[idx] if idx < len(multi_organs) else "auto").strip().lower()
            if organ not in ALLOWED_ORGANS:
                organ = "auto"
            images.append((img_bytes, raw_name, mime_map.get(ext, "image/jpeg"), organ))
    if not images:
        single = request.files.get("photo")
        if not single or not single.filename:
            return [], "Please capture or upload at least one tree photograph first."
        try:
            img_bytes, raw_name = validate_original_image(single)
        except ValueError as exc:
            return [], str(exc)
        ext = raw_name.rsplit(".", 1)[1].lower()
        organ = (request.form.get("organ") or "auto").strip().lower()
        if organ not in ALLOWED_ORGANS:
            organ = "auto"
        images.append((img_bytes, raw_name, mime_map.get(ext, "image/jpeg"), organ))
    return images, None


@app.route("/identify")
def identify_page() -> str:
    with get_db() as conn:
        next_code = generate_next_tree_code(conn)
    return render_template("ai_identify.html", next_code=next_code)


@app.route("/api/ai-agent/identify-stream", methods=["POST"])
def api_ai_agent_identify_stream() -> Response:
    """Real Server-Sent Events stream reporting each actual backend AI + DB retrieval step."""
    images, err = _extract_uploaded_images()
    if err:
        return jsonify({"error": err}), 400
    with get_db() as conn:
        next_code = generate_next_tree_code(conn)
    return Response(
        stream_with_context(run_identification_agent_stream(images, next_tree_code=next_code)),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.route("/api/ai-agent/retrieve", methods=["POST"])
def api_ai_agent_retrieve() -> Response:
    """Retrieve complete verified 8-tab botanical profile for a chosen match or scientific name."""
    payload = request.get_json(silent=True) or {}
    sci = (payload.get("scientific_name") or "").strip()
    if not sci:
        return jsonify({"error": "scientific_name is required"}), 400
    with get_db() as conn:
        next_code = generate_next_tree_code(conn)
    conf_raw = payload.get("confidence_pct")
    conf_val = safe_float(conf_raw, None) if conf_raw not in (None, "") else None  # type: ignore[arg-type]
    profile = retrieve_complete_botanical_profile(
        scientific_name=sci,
        confidence_pct=conf_val,
        provider=(payload.get("provider") or "Manual Botanical Verification").strip(),
        visual_explanation=(payload.get("visual_explanation") or "").strip(),
        hint_common=(payload.get("common_name") or "").strip(),
        hint_genus=(payload.get("genus") or "").strip(),
        hint_family=(payload.get("family_name") or "").strip(),
        hint_gbif_id=str(payload.get("gbif_id") or "").strip(),
        hint_powo_id=str(payload.get("powo_id") or "").strip(),
        next_tree_code=next_code,
        confidence_basis=(payload.get("confidence_basis") or "").strip(),
    )
    return jsonify({"profile": profile})


@app.route("/api/ai-agent/save", methods=["POST"])
def api_ai_agent_save() -> Response:
    """Persist an AI-identified complete tree record with zero manual botanical typing required.

    Optional campus GPS/measurements remain NULL / marked 'Pending Field Survey' when unavailable —
    never invented!
    """
    user = get_current_user()
    if not user:
        return jsonify({
            "error": "Please sign in (Surveyor or Admin) to save this tree to the campus inventory.",
            "auth_required": True,
            "login_url": url_for("login", next="/add"),
        }), 401

    raw_profile = request.form.get("profile_json") or ""
    try:
        profile = json.loads(raw_profile)
    except Exception:
        return jsonify({"error": "Invalid botanical profile payload."}), 400

    # Refuse saving unconfirmed identification results as verified campus trees.
    if str(request.form.get("species_confirmed") or "").strip() != "1":
        return jsonify({
            "error": "Please confirm the identified species before saving it as a verified campus tree."
        }), 400

    basic = profile.get("basic") or {}
    physical = profile.get("physical") or {}
    medicinal = profile.get("medicinal") or {}
    ecological = profile.get("ecological") or {}
    growing = profile.get("growing") or {}

    def _clean(val: Any) -> str:
        s = str(val or "").strip()
        return "" if s.lower() == "information unavailable" else s

    common_name = _clean(basic.get("common_name"))
    scientific_name = _clean(basic.get("scientific_name"))
    if not scientific_name:
        return jsonify({"error": "Scientific name is required to save a record."}), 400
    if not common_name:
        common_name = scientific_name

    kannada_name = _clean(basic.get("kannada_name"))
    family_name = _clean(basic.get("family_name"))
    genus = _clean(basic.get("genus"))
    species_epithet = _clean(basic.get("species_epithet"))
    species_category = normalize_category(_clean(basic.get("species_category")) or "Native")

    # Mandatory valid GPS coordinates for verified campus trees (captured via GPS or manual map pick).
    lat_raw = (request.form.get("latitude") or "").strip()
    lng_raw = (request.form.get("longitude") or "").strip()
    if not lat_raw or not lng_raw:
        return jsonify({
            "error": "GPS coordinates are required to save a verified campus tree. Click 'Capture GPS' or click the exact tree location on the map."
        }), 400
    lat_val = safe_float(lat_raw, 999.0)
    lng_val = safe_float(lng_raw, 999.0)
    if not (-90.0 <= lat_val <= 90.0) or not (-180.0 <= lng_val <= 180.0):
        return jsonify({"error": "Provided GPS coordinates are out of range (Latitude -90..90, Longitude -180..180)."}), 400
    has_gps = True
    latitude: float | None = lat_val
    longitude: float | None = lng_val

    gps_acc_raw = (request.form.get("gps_accuracy_m") or "").strip()
    gps_accuracy_m = safe_float(gps_acc_raw, None) if gps_acc_raw else None  # type: ignore[arg-type]
    gps_source_raw = (request.form.get("gps_source") or "").strip()
    gps_source = "GPS" if gps_source_raw.upper() == "GPS" else "Manual"

    location_description = (request.form.get("location_description") or "").strip()
    remarks = (request.form.get("remarks") or "").strip()
    soil_req = _clean(growing.get("suitable_soil"))
    sunlight_req = _clean(growing.get("sunlight_requirements"))
    water_req = _clean(growing.get("water_requirements"))
    climate_req = _clean(growing.get("climate_suitability"))

    girth_raw = (request.form.get("girth_cm") or "").strip()
    height_raw = (request.form.get("height_m") or "").strip()
    girth_cm = safe_float(girth_raw, 0.0) if girth_raw else 0.0
    height_m = safe_float(height_raw, 0.0) if height_raw else 0.0
    has_measurements = girth_cm > 0 and height_m > 0
    dbh_val = round(girth_cm / math.pi, 2) if girth_cm > 0 else None

    zone_name = (request.form.get("zone_name") or "").strip()
    health_status = normalize_health_status(request.form.get("health_status") or "Healthy")
    micro_env = (request.form.get("micro_environment") or MICRO_ENVIRONMENTS[1]).strip()
    if micro_env not in MICRO_ENVIRONMENTS:
        micro_env = MICRO_ENVIRONMENTS[1]
    field_data_status = "Complete" if (has_gps and has_measurements) else "Pending Field Survey"

    photo_file = request.files.get("photo")
    photo_type = (request.form.get("photo_type") or "full_tree").strip()

    try:
        with get_db() as conn:
            tree_code = generate_next_tree_code(conn)
            photo_path = ""
            if photo_file and photo_file.filename:
                photo_path = save_original_photo(photo_file, UPLOAD_FOLDER, tree_code=tree_code)

            now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
            today_str = profile.get("identification_date") or date.today().isoformat()
            conf_val = profile.get("confidence_pct")
            ai_flag = 1 if conf_val is not None else 0
            wood_density = profile.get("wood_density")
            sources_json = json.dumps(profile.get("references") or [], ensure_ascii=False)
            gbif_key = str(profile.get("gbif_usage_key") or "")
            gbif_url = (profile.get("links") or {}).get("gbif") or ""

            cur = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, genus, species_epithet,
                    girth_cm, height_m, dbh_cm, health_status,
                    latitude, longitude, gps_accuracy_m, gps_source,
                    zone_name, location_description, micro_environment,
                    characteristics, leaf_characteristics, bark_characteristics,
                    flowering_info, fruit_info, average_height_info, growth_characteristics,
                    ecological_uses, medicinal_uses, parts_used, environmental_benefits,
                    soil_conservation, growing_conditions, soil_requirements,
                    sunlight_requirements, water_requirements, climate_requirements,
                    climate_suitability, geographical_distribution, visual_explanation,
                    botanical_sources_json, identification_date, field_data_status,
                    gps_verified, measurements_verified, is_verified, confirmed_by, confirmed_at,
                    remarks, wood_density, last_inspection_date, photo_path, qr_path, record_source,
                    ai_identified, ai_confidence, ai_provider, botanical_source_url,
                    gbif_usage_key, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, '', 'verified', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, genus, species_epithet,
                    girth_cm, height_m, dbh_val, health_status,
                    latitude if has_gps else None, longitude if has_gps else None,
                    gps_accuracy_m, gps_source,
                    zone_name or "Pending Zone", location_description, micro_env,
                    _clean(physical.get("description")), _clean(physical.get("leaf_characteristics")),
                    _clean(physical.get("bark_characteristics")), _clean(physical.get("flowering_info")),
                    _clean(physical.get("fruit_info")), _clean(physical.get("average_height_info")),
                    _clean(physical.get("growth_characteristics")),
                    _clean(ecological.get("importance")), _clean(medicinal.get("uses")),
                    _clean(medicinal.get("parts_used")), _clean(ecological.get("environmental_benefits")),
                    _clean(ecological.get("soil_conservation")), _clean(growing.get("conditions")),
                    soil_req, sunlight_req, water_req, climate_req,
                    climate_req, _clean(growing.get("geographical_distribution")),
                    _clean(profile.get("visual_explanation")), sources_json,
                    today_str, field_data_status, 1 if has_gps else 0, 1 if has_measurements else 0,
                    user["username"], now_ts, remarks,
                    wood_density, today_str if has_measurements else "", photo_path,
                    ai_flag, conf_val, str(profile.get("provider") or ""), gbif_url,
                    gbif_key, user["username"], now_ts, now_ts,
                ),
            )
            tree_id = int(cur.lastrowid)
            qr_path = generate_tree_qr(tree_id, tree_code, base_url=request.host_url.rstrip("/"))
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_path, tree_id))
            cur_insp = conn.execute(
                """
                INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path, inspector_name)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tree_id, today_str, health_status, girth_cm,
                    f"Confirmed by {user['username']} after AI Identification ({profile.get('provider') or 'Botanical Lookup'}). Field status: {field_data_status}."
                    + (f" Remarks: {remarks}" if remarks else ""),
                    photo_path, user["username"],
                ),
            )
            if photo_path:
                _record_tree_photo(
                    conn, tree_id, photo_path, photo_type=photo_type,
                    caption=f"Original AI-identification photo ({today_str})",
                    uploaded_by=user["username"],
                    inspection_id=int(cur_insp.lastrowid) if cur_insp.lastrowid else None,
                )
            extra_files = request.files.getlist("additional_photos")
            extra_types = request.form.getlist("additional_photo_types")
            for idx, extra_fs in enumerate(extra_files[:4]):
                if not extra_fs or not extra_fs.filename:
                    continue
                extra_path = save_original_photo(extra_fs, UPLOAD_FOLDER, tree_code=tree_code)
                extra_type = (extra_types[idx] if idx < len(extra_types) else "full_tree").strip()
                if extra_path:
                    _record_tree_photo(
                        conn, tree_id, extra_path, photo_type=extra_type,
                        caption=f"Additional AI-identification photo ({today_str})",
                        uploaded_by=user["username"],
                        inspection_id=int(cur_insp.lastrowid) if cur_insp.lastrowid else None,
                    )
            if has_gps:
                _record_gps_location(
                    conn, tree_id, latitude, longitude, zone_name or "Pending Zone",
                    location_description, gps_accuracy_m, gps_source, capture_date=now_ts,
                )
            if has_measurements:
                _record_environmental_snapshot(
                    conn, tree_id, girth_cm, height_m,
                    wood_density=safe_float(wood_density, 0.0) or None,
                    health_status=health_status, calculation_date=now_ts,
                )
        flush_sqlite_db(DB_PATH, DATABASE_URL)
        create_auto_sqlite_backup(DB_PATH, DATABASE_URL, min_interval_sec=300)

        # Verify committed record actually exists in SQLite before returning success.
        with get_db() as verify_conn:
            check_row = verify_conn.execute(
                "SELECT id, tree_code, latitude, longitude, photo_path FROM trees WHERE id = ?",
                (tree_id,),
            ).fetchone()
            if not check_row:
                return jsonify({"error": "Database verification failed after save. Record was not found."}), 500
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"Database save failed: {exc}"}), 500

    return jsonify({
        "ok": True,
        "tree_id": tree_id,
        "tree_code": tree_code,
        "latitude": latitude,
        "longitude": longitude,
        "gps_source": gps_source,
        "photo_path": photo_path,
        "field_data_status": field_data_status,
        "profile_url": url_for("tree_profile", tree_id=tree_id),
        "qr_url": url_for("print_qr_tag", tree_id=tree_id),
        "map_url": url_for("dashboard") + (f"#tree-{tree_id}" if has_gps else ""),
    })


@app.route("/api/identify-tree", methods=["POST"])
def api_identify_tree() -> Response:
    """Analyze 1–5 uploaded/captured organ photographs using real AI API + GBIF validation."""
    images, err = _extract_uploaded_images()
    if err:
        return jsonify({"error": err}), 400
    return jsonify(identify_tree_images(images))


@app.route("/api/analyze-health", methods=["POST"])
def api_analyze_health() -> Response:
    """Preliminary visual tree health screening (Gemini Vision or honest Pillow color screening)."""
    photo = request.files.get("photo")
    if not photo or not photo.filename:
        return jsonify({"error": "Please upload or capture a tree photograph to analyze health indicators."}), 400
    try:
        img_bytes, raw_name = validate_original_image(photo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    ext = raw_name.rsplit(".", 1)[1].lower()
    mime_map = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
    result = analyze_tree_health_image(img_bytes, mime_type=mime_map.get(ext, "image/jpeg"))
    return jsonify(result)


@app.route("/api/botanical/lookup")
def api_botanical_lookup() -> Response:
    q = (request.args.get("q") or "").strip()
    return jsonify(search_species_catalog_and_gbif(q, limit=10))


@app.route("/api/botanical/verify")
def api_botanical_verify() -> Response:
    sci = (request.args.get("scientific_name") or "").strip()
    if not sci:
        return jsonify({"error": "scientific_name is required"}), 400
    gbif = verify_species_with_gbif(sci)
    local = lookup_local_species(sci)
    usage_key = gbif["gbif_usage_key"] if gbif else ""
    return jsonify({
        "scientific_name": (gbif["scientific_name"] if gbif else sci),
        "gbif_verified": bool(gbif),
        "gbif": gbif,
        "local_kb": local,
        "links": build_botanical_links(gbif["scientific_name"] if gbif else sci, usage_key),
    })


# ---------------------------------------------------------------------------
# Routes: Module 4 Advanced Search & Discovery
# ---------------------------------------------------------------------------


@app.route("/search")
def search_page() -> str:
    q = (request.args.get("q") or "").strip()
    category = (request.args.get("category") or "All").strip()
    status = (request.args.get("status") or "All").strip()
    zone = (request.args.get("zone") or "All").strip()
    source = (request.args.get("source") or "All").strip()
    med_filter = (request.args.get("medicinal") or "").strip()
    ben_filter = (request.args.get("benefit") or "").strip()

    with get_db() as conn:
        raw_trees = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()

    all_trees = [enrich_tree_row(r) for r in raw_trees]
    available_zones = sorted({t["zone_name"] for t in all_trees if t["zone_name"]})
    results = smart_search_trees(
        all_trees,
        query_text=q,
        category=category,
        status=status,
        zone=zone,
        source=source,
        medicinal_filter=med_filter,
        benefit_filter=ben_filter,
    )
    return render_template(
        "search.html",
        results=results,
        total_trees=len(all_trees),
        available_zones=available_zones,
        filters={
            "q": q, "category": category, "status": status, "zone": zone,
            "source": source, "medicinal": med_filter, "benefit": ben_filter,
        },
        quick_queries=[
            "Trees useful for diabetes-related traditional medicine",
            "Trees used traditionally for skin-related applications",
            "Trees traditionally used for respiratory complaints",
            "Trees with medicinal bark",
            "Trees with medicinal leaves",
            "Trees with medicinal fruits",
            "Trees with high carbon sequestration potential",
            "Trees suitable for shade",
            "Trees supporting biodiversity",
            "Trees attracting pollinators",
            "Trees suitable for reducing urban heat",
        ],
    )


@app.route("/api/search")
def api_search() -> Response:
    with get_db() as conn:
        raw_trees = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
    all_trees = [enrich_tree_row(r) for r in raw_trees]
    matched = smart_search_trees(
        all_trees,
        query_text=request.args.get("q", ""),
        category=request.args.get("category", "All"),
        status=request.args.get("status", "All"),
        zone=request.args.get("zone", "All"),
        source=request.args.get("source", "All"),
        medicinal_filter=request.args.get("medicinal", ""),
        benefit_filter=request.args.get("benefit", ""),
    )
    return jsonify({
        "count": len(matched),
        "results": [
            {
                "id": t["id"],
                "tree_code": t["tree_code"],
                "common_name": t["common_name"],
                "scientific_name": t["scientific_name"],
                "kannada_name": t["kannada_name"],
                "species_category": t["species_category"],
                "health_status": t["health_status"],
                "zone_name": t["zone_name"],
                "photo_url": t["photo_url"],
                "medicinal_uses": t["medicinal_uses"],
                "environmental_benefits": t["environmental_benefits"],
                "co2_stored_kg": t["metrics"]["co2_stored_kg"],
                "annual_co2_kg": t["metrics"]["annual_co2_kg"],
                "match_reasons": t.get("match_reasons", []),
                "profile_url": url_for("tree_profile", tree_id=t["id"]),
            }
            for t in matched
        ],
    })


@app.route("/api/search/suggest")
def api_search_suggest() -> Response:
    q = (request.args.get("q") or "").strip()
    with get_db() as conn:
        raw_trees = conn.execute("SELECT tree_code, common_name, scientific_name, kannada_name, zone_name FROM trees").fetchall()
    trees = [dict(r) for r in raw_trees]
    return jsonify({"suggestions": build_search_suggestions(trees, q, limit=10)})


# ---------------------------------------------------------------------------
# Routes: Interactive Dashboard & Sample Data Seeder
# ---------------------------------------------------------------------------


def _serialize_map_tree(t: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": t["id"],
        "tree_code": t["tree_code"],
        "common_name": t["common_name"],
        "short_name": t["common_name"].split("/")[0].strip(),
        "scientific_name": t["scientific_name"],
        "kannada_name": t["kannada_name"],
        "family_name": t["family_name"],
        "species_category": t["species_category"],
        "health_status": t["health_status"],
        "is_lost": t["is_lost"],
        "is_dead": t["is_dead"],
        "is_sample": t["is_sample"],
        "record_source": t["record_source"],
        "loss_reason": t["loss_reason"],
        "loss_date": t["loss_date"],
        "zone_name": t["zone_name"],
        "location_description": t.get("location_description") or "",
        "micro_environment": t["micro_environment"],
        "ecological_uses": t["ecological_uses"],
        "medicinal_uses": t["medicinal_uses"],
        "environmental_benefits": t["environmental_benefits"],
        "girth_cm": t["girth_cm"],
        "height_m": t["height_m"],
        "co2_kg": t["metrics"]["co2_stored_kg"],
        "annual_co2_kg": t["metrics"]["annual_co2_kg"],
        "annual_o2_kg": t["metrics"]["annual_o2_kg"],
        "latitude": t["latitude"],
        "longitude": t["longitude"],
        "gps_source": t["gps_source"],
        "gps_accuracy_m": t["gps_accuracy_m"],
        "created_at": t.get("created_at") or "",
        "updated_at": t.get("updated_at") or "",
        "photo_url": t["photo_url"],
        "navigate_url": t["navigate_url"],
        "osm_url": t["osm_url"],
        "profile_url": url_for("tree_profile", tree_id=t["id"]),
    }


@app.route("/api/trees")
def api_trees() -> Response:
    """Return actual saved campus trees (with valid GPS) from SQLite as JSON for Leaflet GIS."""
    with get_db() as conn:
        raw_trees = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
        raw_zones = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END, id DESC"
        ).fetchall()

    trees = [enrich_tree_row(r) for r in raw_trees]
    map_trees = [_serialize_map_tree(t) for t in trees if t["has_gps"]]
    pending_gps_count = sum(1 for t in trees if not t["has_gps"])
    map_zones = []
    for zrow in raw_zones:
        z = dict(zrow)
        raw_zlat = z.get("latitude")
        raw_zlng = z.get("longitude")
        if raw_zlat is None or raw_zlng is None or str(raw_zlat) == "" or str(raw_zlng) == "":
            continue
        map_zones.append({
            "id": z["id"],
            "zone_name": z["zone_name"],
            "latitude": safe_float(raw_zlat),
            "longitude": safe_float(raw_zlng),
            "micro_environment": z["micro_environment"],
            "air_quality_context": z["air_quality_context"],
            "origin_type": z["origin_type"],
            "previous_tree_code": z.get("previous_tree_code") or "",
            "selected_species": z.get("selected_species") or "",
            "plantation_status": z.get("plantation_status") or "Proposed",
            "recommended_species": z["recommended_species"],
            "suitability_score": z.get("suitability_score"),
            "priority": z["priority"],
            "notes": z.get("notes") or "",
            "planner_url": url_for("planner"),
        })

    return jsonify({
        "count": len(map_trees),
        "total_trees": len(trees),
        "pending_gps_count": pending_gps_count,
        "trees": map_trees,
        "zones": map_zones,
    })


@app.route("/")
def dashboard() -> str:
    with get_db() as conn:
        raw_trees = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
        raw_zones = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END, id DESC"
        ).fetchall()
        raw_insps = conn.execute(
            "SELECT inspection_date, health_status FROM inspections ORDER BY inspection_date ASC"
        ).fetchall()
        pending_reports_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM citizen_reports WHERE status = 'Pending'"
        ).fetchone()

    trees = [enrich_tree_row(r) for r in raw_trees]
    zones = [dict(z) for z in raw_zones]
    for z in zones:
        raw_zlat = z.get("latitude")
        raw_zlng = z.get("longitude")
        z["has_gps"] = raw_zlat is not None and raw_zlng is not None and str(raw_zlat) != "" and str(raw_zlng) != ""
        z["latitude"] = safe_float(raw_zlat) if z["has_gps"] else None
        z["longitude"] = safe_float(raw_zlng) if z["has_gps"] else None
        z["plantation_status"] = z.get("plantation_status") or "Proposed"

    pending_reports_count = int(pending_reports_row["cnt"]) if pending_reports_row else 0
    summary = compute_canopy_summary(trees, zones, pending_reports_count, [dict(i) for i in raw_insps])
    zone_analysis = compute_zone_green_cover_analysis(trees, zones)

    urgent_trees = [t for t in trees if t["health_status"] in ("Critical", "Dry / Dead")]
    recently_registered = sorted(trees, key=lambda t: (t.get("created_at") or "", t["id"]), reverse=True)[:5]
    recently_updated = sorted(trees, key=lambda t: (t.get("updated_at") or "", t["id"]), reverse=True)[:5]
    species_options = sorted({t["common_name"].split("/")[0].strip() for t in trees if t.get("common_name")})

    pending_gps_count = sum(1 for t in trees if not t["has_gps"])
    map_trees = [_serialize_map_tree(t) for t in trees if t["has_gps"]]

    map_zones = [
        {
            "id": z["id"],
            "zone_name": z["zone_name"],
            "latitude": z["latitude"],
            "longitude": z["longitude"],
            "micro_environment": z["micro_environment"],
            "air_quality_context": z["air_quality_context"],
            "origin_type": z["origin_type"],
            "previous_tree_code": z.get("previous_tree_code") or "",
            "selected_species": z.get("selected_species") or "",
            "plantation_status": z["plantation_status"],
            "recommended_species": z["recommended_species"],
            "suitability_score": z.get("suitability_score"),
            "priority": z["priority"],
            "notes": z.get("notes") or "",
            "planner_url": url_for("planner"),
        }
        for z in zones
        if z.get("has_gps")
    ]

    return render_template(
        "dashboard.html",
        trees=trees,
        zones=zones,
        summary=summary,
        zone_analysis=zone_analysis,
        urgent_trees=urgent_trees,
        species_options=species_options,
        recently_registered=recently_registered,
        recently_updated=recently_updated,
        map_trees=map_trees,
        map_zones=map_zones,
        pending_gps_count=pending_gps_count,
    )


@app.route("/load-sample-data", methods=["POST"])
@admin_required
def load_sample_data() -> Response:
    """Load 8 clearly tagged ILLUSTRATIVE sample records (Wikimedia Commons photos — NOT real surveyed data)."""
    base_url = request.host_url.rstrip("/")

    sample_trees = [
        ("BMS-T001", "ficus religiosa", 215.0, 16.5, "Healthy", None, None, 13.13385, 77.56810, "Main Gate Avenue", "High Dust / Roadside Pollution",
         [("2025-11-12", "Healthy", 209.0, "Baseline audit (sample). Mature fluted trunk.", "sample_photos/tree_001_before.jpg"),
          ("2026-08-22", "Healthy", 215.0, "Thriving canopy despite gate traffic dust (sample).", "sample_photos/tree_001_after.jpg")]),
        ("BMS-T002", "azadirachta indica", 148.0, 12.2, "Healthy", None, None, 13.13335, 77.56870, "Academic Block Lawn", "High Dust / Roadside Pollution",
         [("2025-10-05", "Healthy", 144.0, "Balanced branching, post-monsoon flush (sample).", "sample_photos/tree_002_before.jpg"),
          ("2026-09-14", "Healthy", 148.0, "Dense evergreen crown, no pests seen (sample).", "sample_photos/tree_002_after.jpg")]),
        ("BMS-T003", "samanea saman", 280.0, 18.0, "Healthy", None, None, 13.13305, 77.56925, "Academic Block Lawn", "Open Sunny Lawn",
         [("2025-09-20", "Healthy", 274.0, "Expansive umbrella shade canopy (sample).", "sample_photos/tree_003_before.jpg"),
          ("2026-10-02", "Healthy", 280.0, "Strong girth expansion (sample).", "sample_photos/tree_003_after.jpg")]),
        ("BMS-T004", "pongamia pinnata", 112.0, 9.8, "Needs Attention", None, None, 13.13365, 77.56905, "Main Gate Avenue", "High Dust / Roadside Pollution",
         [("2025-12-10", "Healthy", 109.0, "Healthy winter survey (sample).", "sample_photos/tree_004_before.jpg"),
          ("2026-11-04", "Needs Attention", 112.0, "Lower foliage shows roadside dust stress (sample).", "sample_photos/tree_004_after.jpg")]),
        ("BMS-T005", "saraca asoca", 86.0, 8.5, "Healthy", None, None, 13.13290, 77.56815, "Mechanical / Lab Courtyard", "Shaded / Moist Courtyard",
         [("2026-01-18", "Healthy", 83.0, "Orange-red blossoms developing (sample).", "sample_photos/tree_005_before.jpg"),
          ("2026-10-19", "Healthy", 86.0, "Healthy flowering in shaded bed (sample).", "sample_photos/tree_005_after.jpg")]),
        ("BMS-T006", "syzygium cumini", 164.0, 13.4, "Critical", None, None, 13.13240, 77.56865, "Hostel Green Belt", "Open Sunny Lawn",
         [("2025-11-28", "Healthy", 163.0, "Full green crown before summer (sample).", "sample_photos/tree_006_before.jpg"),
          ("2026-11-20", "Critical", 164.0, "Severe defoliation and dry upper branches; urgent irrigation advised (sample).", "sample_photos/tree_006_after.jpg")]),
        ("BMS-T007", "ficus benghalensis", 245.0, 15.8, "Needs Attention", None, None, 13.13265, 77.56955, "East Boundary Drainage Edge", "Waterlogged / Low-Lying",
         [("2026-02-07", "Healthy", 240.0, "Spreading crown and aerial prop roots (sample).", "sample_photos/tree_007_before.jpg"),
          ("2026-11-11", "Needs Attention", 245.0, "Mild chlorosis after waterlogging (sample).", "sample_photos/tree_007_after.jpg")]),
        ("BMS-T008", "delonix regia", 190.0, 13.0, LOST_STATUS, "Storm Damage", "2026-09-18", 13.13225, 77.56795, "Sports Ground Perimeter", "High Dust / Roadside Pollution",
         [("2025-08-15", "Healthy", 189.0, "Broad flowering crown; mild trunk lean (sample).", "sample_photos/tree_008_before.jpg"),
          ("2026-09-18", LOST_STATUS, 190.0, "Uprooted in windstorm; replacement auto-triggered (sample).", "sample_photos/tree_008_after.jpg")]),
    ]

    created_ids: dict[str, int] = {}
    sample_codes = LEGACY_SAMPLE_CODES + CURRENT_SAMPLE_CODES
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    with get_db() as conn:
        ph = ",".join("?" for _ in sample_codes)
        conn.execute(f"DELETE FROM trees WHERE tree_code IN ({ph})", sample_codes)
        conn.execute(f"DELETE FROM planting_zones WHERE previous_tree_code IN ({ph})", sample_codes)
        gap_names = ["North Avenue Median Gap", "East Lakefront Promenade Gap", "Canteen Courtyard Shade Gap", "East Drainage Riparian Gap"]
        gph = ",".join("?" for _ in gap_names)
        conn.execute(f"DELETE FROM planting_zones WHERE origin_type = 'Barren Gap' AND zone_name IN ({gph})", gap_names)

        for code, kb_key, girth, height, status, loss_r, loss_d, lat, lng, zone, micro, insps in sample_trees:
            kb = CANONICAL_SPECIES_KB[kb_key]
            latest_photo = insps[-1][4]
            links = build_botanical_links(kb["scientific_name"])
            cursor = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, girth_cm, height_m, health_status,
                    loss_reason, loss_date, latitude, longitude, zone_name,
                    micro_environment, characteristics, leaf_characteristics, bark_characteristics,
                    flowering_info, fruit_info, ecological_uses, medicinal_uses,
                    environmental_benefits, growing_conditions, geographical_distribution,
                    wood_density, last_inspection_date, photo_path, qr_path, record_source,
                    ai_identified, ai_confidence, ai_provider, botanical_source_url,
                    gbif_usage_key, created_by, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'sample', 0, NULL, '', ?, '', 'sample_seeder', ?, ?)
                """,
                (
                    code, kb["common_name"], kb["scientific_name"], kb["kannada_name"],
                    kb["species_category"], kb["family_name"], girth, height, status,
                    loss_r, loss_d, lat, lng, zone, micro,
                    kb["characteristics"], kb["leaf_characteristics"], kb["bark_characteristics"],
                    kb["flowering_info"], kb["fruit_info"], kb["ecological_importance"],
                    kb["medicinal_uses"], kb["environmental_benefits"],
                    kb["growing_conditions"], kb["geographical_distribution"],
                    kb["wood_density"], insps[-1][0], latest_photo, links["gbif"], now_ts, now_ts,
                ),
            )
            tid = int(cursor.lastrowid)
            created_ids[code] = tid
            qr_path = generate_tree_qr(tid, code, base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_path, tid))

            for idx, (i_date, i_status, i_girth, i_notes, photo_rel) in enumerate(insps):
                cur_insp = conn.execute(
                    """
                    INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path, inspector_name)
                    VALUES (?, ?, ?, ?, ?, ?, 'sample_seeder')
                    """,
                    (tid, i_date, i_status, i_girth, i_notes, photo_rel),
                )
                _record_tree_photo(
                    conn, tid, photo_rel, photo_type="full_tree" if idx == 0 else "inspection",
                    caption=f"Sample Wikimedia reference ({i_date})", uploaded_by="sample_seeder",
                    inspection_id=int(cur_insp.lastrowid) if cur_insp.lastrowid else None,
                )

            if status == LOST_STATUS:
                mark_tree_as_lost(
                    conn, tree_id=tid, loss_reason=loss_r or "Storm Damage",
                    loss_date=loss_d or "2026-09-18", air_quality_context="High PM2.5 / Vehicle Exhaust",
                    notes="Auto-linked from illustrative sample record.", log_inspection=False,
                )
            _record_gps_location(
                conn, tid, lat, lng, zone, "Illustrative sample coordinate", None, "Manual", capture_date=now_ts
            )
            _record_environmental_snapshot(
                conn, tid, girth, height, wood_density=kb["wood_density"],
                growth_rate=kb.get("growth_rate", "medium"), health_status=status, calculation_date=now_ts,
            )

        for gap_name, lat, lng, micro, air, prio, note in [
            ("Canteen Courtyard Shade Gap", 13.13320, 77.56785, "Open Sunny Lawn", "Heat Island / High UV", "High", "Sample demo gap needing student shade canopy."),
            ("East Drainage Riparian Gap", 13.13280, 77.56975, "Waterlogged / Low-Lying", "Moderate Urban Air", "Medium", "Sample low-lying edge suited to riparian natives."),
        ]:
            rec = recommend_replacement_trees_v2(micro_environment=micro, air_quality_context=air, top_n=5)
            conn.execute(
                """
                INSERT INTO planting_zones (
                    zone_name, latitude, longitude, micro_environment, air_quality_context,
                    origin_type, previous_tree_code, recommended_species, priority, plantation_status,
                    notes, sunlight, soil_type, soil_moisture, water_availability,
                    planting_space, root_clearance, avg_temp_c, rainfall_mm, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'Barren Gap', NULL, ?, ?, 'Proposed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    gap_name, lat, lng, micro, air, rec["recommended_species_text"], prio, note,
                    rec["inputs"]["sunlight"], rec["inputs"]["soil_type"], rec["inputs"]["soil_moisture"],
                    rec["inputs"]["water_availability"], rec["inputs"]["planting_space"],
                    rec["inputs"]["root_clearance"], rec["inputs"]["avg_temp_c"],
                    rec["inputs"]["rainfall_mm"], now_ts, now_ts,
                ),
            )

        for code, issue, desc, r_at in [
            ("BMS-T006", "Dry / Wilting", "Sample alert: Upper crown looks sparse and dry.", "2026-12-18 14:25"),
            ("BMS-T004", "Pest / Disease", "Sample alert: Dust stress noticed along lower roadside branches.", "2026-12-22 09:40"),
        ]:
            tid = created_ids.get(code)
            if tid:
                conn.execute(
                    "INSERT INTO citizen_reports (tree_id, issue_type, description, reported_at, status) VALUES (?, ?, ?, ?, 'Pending')",
                    (tid, issue, desc, r_at),
                )

    flash(
        "Loaded 8 ILLUSTRATIVE SAMPLE records (BMS-T001 to BMS-T008, clearly tagged 'Sample Data' with Wikimedia Commons photos — NOT verified BMSIT&M field survey data).",
        "info",
    )
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------------------
# Routes: Add / Edit / Update Photo / Delete Tree
# ---------------------------------------------------------------------------


@app.route("/add", methods=["GET", "POST"])
def add_tree() -> str | Response:
    if request.method == "GET":
        # Transform /add directly into the fully automated AI Tree Identification experience!
        with get_db() as conn:
            next_code = generate_next_tree_code(conn)
        return render_template("ai_identify.html", next_code=next_code)
    return _handle_add_tree_post()


@app.route("/add/manual", methods=["GET", "POST"])
@login_required
def add_tree_manual() -> str | Response:
    """Optional manual verification fallback form."""
    if request.method == "GET":
        with get_db() as conn:
            next_code = generate_next_tree_code(conn)
        return render_template("add_tree.html", next_code=next_code, form_data={})
    return _handle_add_tree_post()


@login_required
def _handle_add_tree_post() -> str | Response:
    user = get_current_user()
    with get_db() as conn:
        next_code = generate_next_tree_code(conn)

    if request.method == "POST":
        custom_code = (request.form.get("tree_code") or "").strip().upper()
        common_name = (request.form.get("common_name") or "").strip()
        scientific_name = (request.form.get("scientific_name") or "").strip()
        kannada_name = (request.form.get("kannada_name") or "").strip()
        family_name = (request.form.get("family_name") or "").strip()
        species_category = normalize_category(request.form.get("species_category"))
        girth_raw = (request.form.get("girth_cm") or "").strip()
        height_raw = (request.form.get("height_m") or "").strip()
        girth_cm = safe_float(girth_raw, 0.0) if girth_raw else 0.0
        height_m = safe_float(height_raw, 0.0) if height_raw else 0.0
        has_measurements = girth_cm > 0 and height_m > 0
        dbh_val = round(girth_cm / math.pi, 2) if girth_cm > 0 else None

        health_status = normalize_health_status(request.form.get("health_status"))
        lat_raw = (request.form.get("latitude") or "").strip()
        lng_raw = (request.form.get("longitude") or "").strip()
        has_gps = bool(lat_raw and lng_raw)
        latitude: float | None = safe_float(lat_raw, 999.0) if has_gps else None
        longitude: float | None = safe_float(lng_raw, 999.0) if has_gps else None
        gps_acc_raw = (request.form.get("gps_accuracy_m") or "").strip()
        gps_accuracy_m = safe_float(gps_acc_raw, None) if gps_acc_raw else None  # type: ignore[arg-type]
        gps_source_raw = (request.form.get("gps_source") or "").strip()
        gps_source = ("GPS" if gps_source_raw.upper() == "GPS" else "Manual") if has_gps else ""

        zone_name = (request.form.get("zone_name") or ("Pending Zone" if not has_gps else COMMON_ZONES[0])).strip()
        location_description = (request.form.get("location_description") or "").strip()
        remarks = (request.form.get("remarks") or "").strip()
        micro_environment = (request.form.get("micro_environment") or MICRO_ENVIRONMENTS[1]).strip()
        if micro_environment not in MICRO_ENVIRONMENTS:
            micro_environment = MICRO_ENVIRONMENTS[1]
        field_data_status = "Complete" if (has_gps and has_measurements) else "Pending Field Survey"

        characteristics = (request.form.get("characteristics") or "").strip()
        leaf_characteristics = (request.form.get("leaf_characteristics") or "").strip()
        bark_characteristics = (request.form.get("bark_characteristics") or "").strip()
        flowering_info = (request.form.get("flowering_info") or "").strip()
        fruit_info = (request.form.get("fruit_info") or "").strip()
        ecological_uses = (request.form.get("ecological_uses") or "").strip()
        medicinal_uses = (request.form.get("medicinal_uses") or "").strip()
        environmental_benefits = (request.form.get("environmental_benefits") or "").strip()
        growing_conditions = (request.form.get("growing_conditions") or "").strip()
        geographical_distribution = (request.form.get("geographical_distribution") or "").strip()
        wood_density_raw = request.form.get("wood_density")
        wood_density = safe_float(wood_density_raw, None) if wood_density_raw else None  # type: ignore[arg-type]
        ai_identified = 1 if request.form.get("ai_identified") == "1" else 0
        ai_confidence_raw = request.form.get("ai_confidence")
        ai_confidence = safe_float(ai_confidence_raw, None) if ai_confidence_raw else None  # type: ignore[arg-type]
        ai_provider = (request.form.get("ai_provider") or "").strip()
        botanical_source_url = (request.form.get("botanical_source_url") or "").strip()
        gbif_usage_key = (request.form.get("gbif_usage_key") or "").strip()
        photo_type = (request.form.get("photo_type") or "full_tree").strip()
        loss_reason = (request.form.get("loss_reason") or "").strip() or None
        loss_date = (request.form.get("loss_date") or "").strip() or None
        air_quality_context = (request.form.get("air_quality_context") or infer_air_quality_from_micro(micro_environment)).strip()

        errors: list[str] = []
        if not common_name:
            errors.append("Common Name is required.")
        if not scientific_name:
            errors.append("Scientific Name is required.")
        if girth_raw and girth_cm <= 0:
            errors.append("Trunk Girth (cm) must be greater than 0 (or leave blank if pending).")
        if height_raw and height_m <= 0:
            errors.append("Estimated Tree Height (m) must be greater than 0 (or leave blank if pending).")
        if has_gps and (latitude is None or longitude is None or not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0)):
            errors.append("Please enter valid GPS coordinates (or leave both blank if pending).")

        with get_db() as conn:
            tree_code = custom_code if custom_code else generate_next_tree_code(conn)
            dup = conn.execute("SELECT id FROM trees WHERE UPPER(tree_code) = ?", (tree_code,)).fetchone()
            if dup:
                errors.append(f"Tree ID '{tree_code}' already exists. Use a unique ID or leave auto-generated.")

        photo_path = ""
        if not errors:
            try:
                photo_path = save_original_photo(request.files.get("photo"), UPLOAD_FOLDER, tree_code=tree_code)
            except Exception as exc:
                errors.append(str(exc))

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("add_tree.html", next_code=next_code, form_data=request.form)

        base_url = request.host_url.rstrip("/")
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        today_str = date.today().isoformat()
        created_by = user["username"] if user else ""

        with get_db() as conn:
            cursor = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, girth_cm, height_m, dbh_cm, health_status,
                    loss_reason, loss_date, latitude, longitude, gps_accuracy_m, gps_source,
                    zone_name, location_description, micro_environment,
                    characteristics, leaf_characteristics, bark_characteristics,
                    flowering_info, fruit_info, ecological_uses, medicinal_uses,
                    environmental_benefits, growing_conditions, geographical_distribution,
                    wood_density, last_inspection_date, photo_path, qr_path, record_source,
                    gps_verified, measurements_verified, field_data_status,
                    is_verified, confirmed_by, confirmed_at, remarks,
                    ai_identified, ai_confidence, ai_provider, botanical_source_url,
                    gbif_usage_key, created_by, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'verified', ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, girth_cm, height_m, dbh_val, health_status,
                    loss_reason if health_status == LOST_STATUS else None,
                    (loss_date or today_str) if health_status == LOST_STATUS else None,
                    latitude, longitude, gps_accuracy_m, gps_source,
                    zone_name, location_description, micro_environment,
                    characteristics, leaf_characteristics, bark_characteristics,
                    flowering_info, fruit_info, ecological_uses, medicinal_uses,
                    environmental_benefits, growing_conditions, geographical_distribution,
                    wood_density, today_str if has_measurements else "", photo_path,
                    1 if has_gps else 0, 1 if has_measurements else 0, field_data_status,
                    created_by, now_ts, remarks,
                    ai_identified, ai_confidence,
                    ai_provider, botanical_source_url, gbif_usage_key, created_by, now_ts, now_ts,
                ),
            )
            tree_id = int(cursor.lastrowid)
            qr_path = generate_tree_qr(tree_id, tree_code, base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_path, tree_id))
            cur_insp = conn.execute(
                """
                INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path, inspector_name)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tree_id,
                    loss_date if (health_status == LOST_STATUS and loss_date) else today_str,
                    health_status, girth_cm,
                    "Verified field registration entry logged via BMSIT&M Tree Inventory."
                    + (f" Remarks: {remarks}" if remarks else ""),
                    photo_path, created_by,
                ),
            )
            if photo_path:
                _record_tree_photo(
                    conn, tree_id, photo_path, photo_type=photo_type,
                    caption="Initial registration photograph", uploaded_by=created_by,
                    inspection_id=int(cur_insp.lastrowid) if cur_insp.lastrowid else None,
                )
            if has_gps:
                _record_gps_location(
                    conn, tree_id, latitude, longitude, zone_name, location_description,
                    gps_accuracy_m, gps_source, capture_date=now_ts,
                )
            if has_measurements:
                _record_environmental_snapshot(
                    conn, tree_id, girth_cm, height_m, wood_density=wood_density,
                    health_status=health_status, calculation_date=now_ts,
                )
            if health_status == LOST_STATUS:
                mark_tree_as_lost(
                    conn, tree_id=tree_id, loss_reason=loss_reason or "Other",
                    loss_date=loss_date or today_str, air_quality_context=air_quality_context,
                    notes="Logged directly as lost historical record during survey.",
                    log_inspection=False, inspector_name=created_by,
                )
        flush_sqlite_db(DB_PATH, DATABASE_URL)
        create_auto_sqlite_backup(DB_PATH, DATABASE_URL, min_interval_sec=300)

        flash(f"Verified tree record {tree_code} ({common_name}) saved permanently with QR tag!", "success")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    return render_template("add_tree.html", next_code=next_code, form_data={})


@app.route("/tree/<int:tree_id>/edit", methods=["GET", "POST"])
@login_required
def edit_tree(tree_id: int) -> str | Response:
    with get_db() as conn:
        raw = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not raw:
            abort(404)
    tree = enrich_tree_row(raw)

    if request.method == "POST":
        tree_code = (request.form.get("tree_code") or tree["tree_code"]).strip().upper()
        common_name = (request.form.get("common_name") or "").strip()
        scientific_name = (request.form.get("scientific_name") or "").strip()
        kannada_name = (request.form.get("kannada_name") or "").strip()
        family_name = (request.form.get("family_name") or "").strip()
        species_category = normalize_category(request.form.get("species_category") or tree["species_category"])
        girth_raw = (request.form.get("girth_cm") or "").strip()
        height_raw = (request.form.get("height_m") or "").strip()
        girth_cm = safe_float(girth_raw, 0.0) if girth_raw else tree["girth_cm"]
        height_m = safe_float(height_raw, 0.0) if height_raw else tree["height_m"]
        has_meas = girth_cm > 0 and height_m > 0

        health_status = normalize_health_status(request.form.get("health_status") or tree["health_status"])
        lat_raw = (request.form.get("latitude") or "").strip()
        lng_raw = (request.form.get("longitude") or "").strip()
        if lat_raw and lng_raw:
            latitude: float | None = safe_float(lat_raw, 999.0)
            longitude: float | None = safe_float(lng_raw, 999.0)
            has_gps = True
        elif tree["has_gps"]:
            latitude = tree["latitude"]
            longitude = tree["longitude"]
            has_gps = True
        else:
            latitude = None
            longitude = None
            has_gps = False

        field_data_status = "Complete" if (has_gps and has_meas) else "Pending Field Survey"
        zone_name = (request.form.get("zone_name") or tree["zone_name"]).strip()
        location_description = (request.form.get("location_description") or "").strip()
        remarks = (request.form.get("remarks") or "").strip()
        gps_acc_raw = (request.form.get("gps_accuracy_m") or "").strip()
        gps_accuracy_m = safe_float(gps_acc_raw, None) if gps_acc_raw else tree.get("gps_accuracy_m")  # type: ignore[arg-type]
        gps_source_raw = (request.form.get("gps_source") or "").strip()
        gps_source = ("GPS" if gps_source_raw.upper() == "GPS" else ("Manual" if gps_source_raw else (tree.get("gps_source") or "Manual"))) if has_gps else ""
        dbh_val = round(girth_cm / math.pi, 2) if girth_cm > 0 else None
        micro_environment = (request.form.get("micro_environment") or tree["micro_environment"]).strip()
        characteristics = (request.form.get("characteristics") or "").strip()
        leaf_characteristics = (request.form.get("leaf_characteristics") or "").strip()
        bark_characteristics = (request.form.get("bark_characteristics") or "").strip()
        flowering_info = (request.form.get("flowering_info") or "").strip()
        fruit_info = (request.form.get("fruit_info") or "").strip()
        ecological_uses = (request.form.get("ecological_uses") or "").strip()
        medicinal_uses = (request.form.get("medicinal_uses") or "").strip()
        environmental_benefits = (request.form.get("environmental_benefits") or "").strip()
        growing_conditions = (request.form.get("growing_conditions") or "").strip()
        geographical_distribution = (request.form.get("geographical_distribution") or "").strip()
        record_source = (request.form.get("record_source") or tree["record_source"]).strip().lower()
        if record_source not in ("verified", "sample"):
            record_source = "verified"

        errors = []
        if not common_name or not scientific_name:
            errors.append("Common Name and Scientific Name are required.")
        if has_gps and (latitude is None or longitude is None or not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180)):
            errors.append("GPS coordinates must be valid latitude (-90..90) and longitude (-180..180).")
        if (girth_raw and girth_cm <= 0) or (height_raw and height_m <= 0):
            errors.append("Girth and Height must be positive numbers (or leave blank if pending).")
        with get_db() as conn:
            dup = conn.execute(
                "SELECT id FROM trees WHERE UPPER(tree_code) = ? AND id != ?", (tree_code, tree_id)
            ).fetchone()
            if dup:
                errors.append(f"Tree ID '{tree_code}' is already assigned to another tree.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("edit_tree.html", tree=tree)

        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        gps_changed = (
            has_gps
            and (
                not tree["has_gps"]
                or abs(float(latitude or 0) - float(tree["latitude"] or 0)) > 1e-6
                or abs(float(longitude or 0) - float(tree["longitude"] or 0)) > 1e-6
                or zone_name != tree["zone_name"]
                or location_description != (tree.get("location_description") or "")
            )
        )
        meas_changed = (
            has_meas
            and (
                not tree["has_measurements"]
                or abs(girth_cm - float(tree["girth_cm"] or 0)) > 0.05
                or abs(height_m - float(tree["height_m"] or 0)) > 0.05
                or health_status != tree["health_status"]
            )
        )
        with get_db() as conn:
            conn.execute(
                """
                UPDATE trees
                SET tree_code = ?, common_name = ?, scientific_name = ?, kannada_name = ?,
                    family_name = ?, species_category = ?, girth_cm = ?, height_m = ?, dbh_cm = ?,
                    health_status = ?, latitude = ?, longitude = ?, gps_accuracy_m = ?, gps_source = ?,
                    zone_name = ?, location_description = ?, remarks = ?,
                    micro_environment = ?, characteristics = ?, leaf_characteristics = ?,
                    bark_characteristics = ?, flowering_info = ?, fruit_info = ?,
                    ecological_uses = ?, medicinal_uses = ?, environmental_benefits = ?,
                    growing_conditions = ?, geographical_distribution = ?,
                    gps_verified = ?, measurements_verified = ?, field_data_status = ?,
                    record_source = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    tree_code, common_name, scientific_name, kannada_name,
                    family_name, species_category, girth_cm, height_m, dbh_val,
                    health_status, latitude, longitude, gps_accuracy_m, gps_source,
                    zone_name, location_description, remarks,
                    micro_environment, characteristics, leaf_characteristics,
                    bark_characteristics, flowering_info, fruit_info,
                    ecological_uses, medicinal_uses, environmental_benefits,
                    growing_conditions, geographical_distribution,
                    1 if has_gps else 0, 1 if has_meas else 0, field_data_status,
                    record_source, now_ts, tree_id,
                ),
            )
            if gps_changed:
                _record_gps_location(
                    conn, tree_id, latitude, longitude, zone_name, location_description,
                    gps_accuracy_m, gps_source, capture_date=now_ts,
                )
            if meas_changed:
                _record_environmental_snapshot(
                    conn, tree_id, girth_cm, height_m,
                    wood_density=safe_float(tree.get("wood_density"), 0.0) or None,
                    growth_rate=tree.get("growth_rate") or "medium",
                    health_status=health_status, calculation_date=now_ts,
                )
            if health_status == LOST_STATUS and tree["health_status"] != LOST_STATUS:
                user = get_current_user()
                mark_tree_as_lost(
                    conn, tree_id=tree_id,
                    loss_reason=(request.form.get("loss_reason") or "Other").strip(),
                    loss_date=date.today().isoformat(),
                    air_quality_context=infer_air_quality_from_micro(micro_environment),
                    notes="Status updated via Edit Tree form.",
                    log_inspection=True,
                    inspector_name=user["username"] if user else "",
                )
        flush_sqlite_db(DB_PATH, DATABASE_URL)
        create_auto_sqlite_backup(DB_PATH, DATABASE_URL, min_interval_sec=300)
        flash(f"Tree record {tree_code} updated.", "success")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    return render_template("edit_tree.html", tree=tree)


@app.route("/tree/<int:tree_id>/photo", methods=["POST"])
@login_required
def update_tree_photo(tree_id: int) -> Response:
    with get_db() as conn:
        tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not tree:
            abort(404)

    photo_file = request.files.get("photo")
    if not photo_file or not photo_file.filename:
        flash("Please choose a JPG, JPEG, PNG, or WEBP photograph to upload.", "danger")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    try:
        new_path = save_original_photo(photo_file, UPLOAD_FOLDER, tree_code=tree["tree_code"])
    except Exception as exc:
        flash(str(exc), "danger")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    photo_type = (request.form.get("photo_type") or "full_tree").strip()
    caption = (request.form.get("caption") or "").strip()
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    user = get_current_user()
    who = user["username"] if user else "authorized user"
    set_primary = request.form.get("set_as_primary", "1") == "1"

    with get_db() as conn:
        if set_primary:
            conn.execute("UPDATE trees SET photo_path = ?, updated_at = ? WHERE id = ?", (new_path, now_ts, tree_id))
        cur_insp = conn.execute(
            """
            INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path, inspector_name)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tree_id, date.today().isoformat(), tree["health_status"], safe_float(tree["girth_cm"]),
                caption or f"Original photograph ({photo_type}) uploaded by {who}.", new_path, who,
            ),
        )
        _record_tree_photo(
            conn, tree_id, new_path, photo_type=photo_type,
            caption=caption or f"Uploaded by {who}", uploaded_by=who,
            inspection_id=int(cur_insp.lastrowid) if cur_insp.lastrowid else None,
        )
    flush_sqlite_db(DB_PATH, DATABASE_URL)

    flash("Original photograph saved permanently to the tree's photo history.", "success")
    return redirect(url_for("tree_profile", tree_id=tree_id))


@app.route("/tree/<int:tree_id>/delete", methods=["POST"])
@admin_required
def delete_tree(tree_id: int) -> Response:
    with get_db() as conn:
        tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not tree:
            abort(404)
        code = tree["tree_code"]
        conn.execute("DELETE FROM trees WHERE id = ?", (tree_id,))
    flash(f"Tree record {code} permanently deleted.", "info")
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------------------
# Routes: Smart Tree Profile, Inspection History & QR Landing
# ---------------------------------------------------------------------------


@app.route("/tree/<int:tree_id>")
def tree_profile(tree_id: int) -> str:
    base_url = request.host_url.rstrip("/")
    with get_db() as conn:
        raw_tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not raw_tree:
            abort(404)

        if not file_exists_in_static(raw_tree["qr_path"]):
            new_qr = generate_tree_qr(tree_id, raw_tree["tree_code"], base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (new_qr, tree_id))
            raw_tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()

        raw_inspections = conn.execute(
            "SELECT * FROM inspections WHERE tree_id = ? ORDER BY inspection_date ASC, id ASC", (tree_id,)
        ).fetchall()
        raw_photos = conn.execute(
            "SELECT * FROM tree_photos WHERE tree_id = ? ORDER BY created_at DESC, id DESC", (tree_id,)
        ).fetchall()
        raw_reports = conn.execute(
            "SELECT * FROM citizen_reports WHERE tree_id = ? ORDER BY reported_at DESC, id DESC", (tree_id,)
        ).fetchall()
        raw_gps_history = conn.execute(
            "SELECT * FROM gps_locations WHERE tree_id = ? ORDER BY capture_date DESC, id DESC", (tree_id,)
        ).fetchall()
        raw_env_history = conn.execute(
            "SELECT * FROM environmental_records WHERE tree_id = ? ORDER BY calculation_date DESC, id DESC", (tree_id,)
        ).fetchall()
        linked_zone_row = conn.execute(
            "SELECT * FROM planting_zones WHERE previous_tree_code = ? ORDER BY id DESC LIMIT 1", (raw_tree["tree_code"],)
        ).fetchone()

    tree = enrich_tree_row(raw_tree)
    inspections: list[dict[str, Any]] = []
    for row in raw_inspections:
        item = dict(row)
        item["health_status"] = normalize_health_status(item.get("health_status"))
        item["girth_cm"] = safe_float(item.get("girth_cm"))
        item["photo_url"] = resolve_static_media_url(item.get("photo_path"))
        item["has_photo"] = file_exists_in_static(item.get("photo_path"))
        item["notes"] = item.get("notes") or ""
        inspections.append(item)

    photos = []
    for p in raw_photos:
        pd = dict(p)
        pd["photo_url"] = resolve_static_media_url(pd.get("photo_path"))
        photos.append(pd)

    inspections_desc = list(reversed(inspections))
    reports = [dict(r) for r in raw_reports]
    gps_history = [dict(g) for g in raw_gps_history]
    env_history = [dict(e) for e in raw_env_history]
    linked_zone = dict(linked_zone_row) if linked_zone_row else None
    air_ctx = linked_zone.get("air_quality_context") if linked_zone else infer_air_quality_from_micro(tree["micro_environment"])
    replacement_rec = recommend_replacement_trees_v2(
        micro_environment=tree["micro_environment"], air_quality_context=air_ctx, top_n=5
    )
    recovery_projection = None
    if tree["is_lost"] or tree["is_dead"]:
        best_rate = replacement_rec["species"][0]["growth_rate"].lower() if replacement_rec["species"] else "medium"
        recovery_projection = project_replacement_recovery(tree["metrics"]["co2_stored_kg"], growth_rate=best_rate, years=25)

    before_insp = inspections[0] if len(inspections) >= 1 else None
    after_insp = inspections[-1] if len(inspections) >= 2 else before_insp
    girth_delta = (
        round(after_insp["girth_cm"] - before_insp["girth_cm"], 1)
        if (before_insp and after_insp and before_insp["id"] != after_insp["id"])
        else 0.0
    )

    health_rank_map = {"Lost / Removed": 0, "Dry / Dead": 1, "Critical": 2, "Needs Attention": 3, "Healthy": 4}
    health_timeline_chart = {
        "labels": [i["inspection_date"] for i in inspections],
        "scores": [health_rank_map.get(i["health_status"], 4) for i in inspections],
        "statuses": [i["health_status"] for i in inspections],
        "girths": [i["girth_cm"] for i in inspections],
    }

    return render_template(
        "tree_profile.html",
        tree=tree,
        inspections=inspections,
        inspections_desc=inspections_desc,
        photos=photos,
        reports=reports,
        gps_history=gps_history,
        env_history=env_history,
        linked_zone=linked_zone,
        replacement_rec=replacement_rec,
        recovery_projection=recovery_projection,
        default_air_context=air_ctx,
        before_insp=before_insp,
        after_insp=after_insp,
        girth_delta=girth_delta,
        health_timeline_chart=health_timeline_chart,
    )


@app.route("/tree/<int:tree_id>/qr-tag")
def print_qr_tag(tree_id: int) -> str:
    base_url = request.host_url.rstrip("/")
    with get_db() as conn:
        raw_tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not raw_tree:
            abort(404)
        if not file_exists_in_static(raw_tree["qr_path"]):
            new_qr = generate_tree_qr(tree_id, raw_tree["tree_code"], base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (new_qr, tree_id))
            raw_tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
    tree = enrich_tree_row(raw_tree)
    profile_url = url_for("tree_profile", tree_id=tree_id, _external=True)
    return render_template("qr_tag.html", tree=tree, profile_url=profile_url)


@app.route("/qr-tags")
def batch_qr_tags() -> str:
    base_url = request.host_url.rstrip("/")
    with get_db() as conn:
        raw_trees = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
        for rt in raw_trees:
            if not file_exists_in_static(rt["qr_path"]):
                new_qr = generate_tree_qr(int(rt["id"]), rt["tree_code"], base_url=base_url)
                conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (new_qr, rt["id"]))
        raw_trees = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
    trees = [enrich_tree_row(r) for r in raw_trees]
    return render_template("qr_batch.html", trees=trees)


@app.route("/tree/<int:tree_id>/inspect", methods=["POST"])
@login_required
def add_inspection(tree_id: int) -> Response:
    with get_db() as conn:
        tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not tree:
            abort(404)

    user = get_current_user()
    who = user["username"] if user else ""
    inspection_date = (request.form.get("inspection_date") or date.today().isoformat()).strip()
    health_status = normalize_health_status(request.form.get("health_status") or tree["health_status"])
    girth_cm = safe_float(request.form.get("girth_cm"), safe_float(tree["girth_cm"]))
    visible_damage = (request.form.get("visible_damage") or "").strip()
    disease_symptoms = (request.form.get("disease_symptoms") or "").strip()
    dryness_level = (request.form.get("dryness_level") or "").strip()
    leaf_condition = (request.form.get("leaf_condition") or "").strip()
    branch_damage = (request.form.get("branch_damage") or "").strip()
    trunk_condition = (request.form.get("trunk_condition") or "").strip()
    ai_health_summary = (request.form.get("ai_health_summary") or "").strip()
    ai_health_priority = (request.form.get("ai_health_priority") or "").strip()
    ai_health_conf_raw = request.form.get("ai_health_confidence")
    ai_health_confidence = safe_float(ai_health_conf_raw, None) if ai_health_conf_raw else None  # type: ignore[arg-type]
    notes = (request.form.get("notes") or "").strip()

    try:
        photo_path = save_original_photo(request.files.get("photo"), UPLOAD_FOLDER, tree_code=tree["tree_code"])
    except Exception as exc:
        flash(str(exc), "danger")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_db() as conn:
        cur_insp = conn.execute(
            """
            INSERT INTO inspections (
                tree_id, inspection_date, health_status, girth_cm, notes, photo_path,
                visible_damage, disease_symptoms, dryness_level, leaf_condition,
                branch_damage, trunk_condition, inspector_name,
                ai_health_summary, ai_health_priority, ai_health_confidence
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tree_id, inspection_date, health_status, girth_cm,
                notes or "Routine campus tree health inspection logged.",
                photo_path or tree["photo_path"] or "",
                visible_damage, disease_symptoms, dryness_level, leaf_condition,
                branch_damage, trunk_condition, who,
                ai_health_summary, ai_health_priority, ai_health_confidence,
            ),
        )
        if photo_path:
            _record_tree_photo(
                conn, tree_id, photo_path, photo_type="inspection",
                caption=f"Inspection ({inspection_date}): {health_status}", uploaded_by=who,
                inspection_id=int(cur_insp.lastrowid) if cur_insp.lastrowid else None,
            )
            conn.execute(
                "UPDATE trees SET girth_cm = ?, photo_path = ?, health_status = ?, last_inspection_date = ?, updated_at = ? WHERE id = ?",
                (girth_cm if girth_cm > 0 else tree["girth_cm"], photo_path, health_status, inspection_date, now_ts, tree_id),
            )
        else:
            conn.execute(
                "UPDATE trees SET girth_cm = ?, health_status = ?, last_inspection_date = ?, updated_at = ? WHERE id = ?",
                (girth_cm if girth_cm > 0 else tree["girth_cm"], health_status, inspection_date, now_ts, tree_id),
            )

        if girth_cm > 0 and safe_float(tree["height_m"]) > 0:
            _record_environmental_snapshot(
                conn, tree_id, girth_cm, safe_float(tree["height_m"]),
                wood_density=safe_float(tree["wood_density"], 0.0) or None,
                health_status=health_status, calculation_date=now_ts,
            )

        if health_status == LOST_STATUS:
            mark_tree_as_lost(
                conn, tree_id=tree_id,
                loss_reason=(request.form.get("loss_reason") or "Other").strip(),
                loss_date=inspection_date,
                air_quality_context=request.form.get("air_quality_context"),
                notes=notes, photo_path=photo_path or None, log_inspection=False,
                inspector_name=who,
            )
            flash("Inspection recorded as Lost / Removed. High-Priority replacement zone auto-pinned!", "warning")
        else:
            flash("Health inspection logged and timeline updated.", "success")
    flush_sqlite_db(DB_PATH, DATABASE_URL)

    return redirect(url_for("tree_profile", tree_id=tree_id))


@app.route("/tree/<int:tree_id>/mark-lost", methods=["POST"])
@admin_required
def mark_lost_route(tree_id: int) -> Response:
    loss_reason = (request.form.get("loss_reason") or "Storm Damage").strip()
    loss_date = (request.form.get("loss_date") or date.today().isoformat()).strip()
    air_quality_context = (request.form.get("air_quality_context") or "").strip()
    notes = (request.form.get("notes") or "").strip()
    user = get_current_user()

    with get_db() as conn:
        tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not tree:
            abort(404)
        mark_tree_as_lost(
            conn, tree_id=tree_id, loss_reason=loss_reason, loss_date=loss_date,
            air_quality_context=air_quality_context, notes=notes, log_inspection=True,
            inspector_name=user["username"] if user else "",
        )
    flash("Tree preserved as a Lost / Removed record. Top-5 smart replacement zone pinned!", "warning")
    return redirect(url_for("tree_profile", tree_id=tree_id))


@app.route("/tree/<int:tree_id>/report", methods=["POST"])
def submit_citizen_report(tree_id: int) -> Response:
    with get_db() as conn:
        tree = conn.execute("SELECT id FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not tree:
            abort(404)
    issue_type = (request.form.get("issue_type") or "Other").strip()
    if issue_type not in ISSUE_TYPES:
        issue_type = "Other"
    description = (request.form.get("description") or "").strip()
    if not description:
        flash("Please briefly describe what you observed.", "danger")
        return redirect(url_for("tree_profile", tree_id=tree_id))
    with get_db() as conn:
        conn.execute(
            "INSERT INTO citizen_reports (tree_id, issue_type, description, reported_at, status) VALUES (?, ?, ?, ?, 'Pending')",
            (tree_id, issue_type, description, datetime.now().strftime("%Y-%m-%d %H:%M")),
        )
    flash("Thank you for reporting! Maintenance staff can review this alert in the Planner.", "success")
    return redirect(url_for("tree_profile", tree_id=tree_id))


# ---------------------------------------------------------------------------
# Routes: Smart Replantation Planner & Green-Cover Priority Analysis
# ---------------------------------------------------------------------------


@app.route("/planner")
def planner() -> str:
    with get_db() as conn:
        raw_trees = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
        raw_reports = conn.execute(
            """
            SELECT r.*, t.tree_code, t.common_name, t.zone_name, t.micro_environment, t.health_status
            FROM citizen_reports r
            JOIN trees t ON t.id = r.tree_id
            ORDER BY CASE r.status WHEN 'Pending' THEN 0 WHEN 'Resolved' THEN 1 ELSE 2 END,
                     r.reported_at DESC, r.id DESC
            """
        ).fetchall()
        raw_zones = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END, id DESC"
        ).fetchall()

    trees = [enrich_tree_row(t) for t in raw_trees]
    attention_trees = sorted(
        [t for t in trees if t["health_status"] in ("Critical", "Dry / Dead", "Needs Attention")],
        key=lambda t: ({"Dry / Dead": 0, "Critical": 1, "Needs Attention": 2}[t["health_status"]], t["tree_code"]),
    )
    lost_trees = [t for t in trees if t["is_lost"]]
    reports = [dict(r) for r in raw_reports]
    for r in reports:
        r["health_status"] = normalize_health_status(r.get("health_status"))
    pending_reports = [r for r in reports if r.get("status") == "Pending"]

    zones = [dict(z) for z in raw_zones]
    for z in zones:
        z["latitude"] = safe_float(z.get("latitude"), MAP_CENTER_LAT)
        z["longitude"] = safe_float(z.get("longitude"), MAP_CENTER_LNG)
        z["plantation_status"] = z.get("plantation_status") or "Proposed"
        z["rec_detail"] = recommend_replacement_trees_v2(
            micro_environment=z.get("micro_environment") or MICRO_ENVIRONMENTS[0],
            air_quality_context=z.get("air_quality_context") or AIR_QUALITY_CONTEXTS[0],
            sunlight=z.get("sunlight") or "",
            soil_type=z.get("soil_type") or "",
            soil_moisture=z.get("soil_moisture") or "",
            water_availability=z.get("water_availability") or "",
            planting_space=z.get("planting_space") or "",
            root_clearance=z.get("root_clearance") or "",
            top_n=5,
        )

    zone_analysis = compute_zone_green_cover_analysis(trees, zones)
    default_rec = recommend_replacement_trees_v2(
        micro_environment=MICRO_ENVIRONMENTS[0], air_quality_context=AIR_QUALITY_CONTEXTS[0], top_n=5
    )
    map_context = {
        "trees": [
            {"id": t["id"], "tree_code": t["tree_code"], "common_name": t["common_name"], "health_status": t["health_status"], "is_lost": t["is_lost"], "latitude": t["latitude"], "longitude": t["longitude"]}
            for t in trees
            if t["has_gps"]
        ],
        "zones": [
            {"id": z["id"], "zone_name": z["zone_name"], "priority": z["priority"], "plantation_status": z["plantation_status"], "origin_type": z["origin_type"], "previous_tree_code": z.get("previous_tree_code") or "", "selected_species": z.get("selected_species") or "", "recommended_species": z["recommended_species"], "latitude": z["latitude"], "longitude": z["longitude"]}
            for z in zones
        ],
        "lostTrees": [
            {"id": t["id"], "tree_code": t["tree_code"], "common_name": t["common_name"], "zone_name": t["zone_name"], "micro_environment": t["micro_environment"], "latitude": t["latitude"], "longitude": t["longitude"], "loss_reason": t["loss_reason"], "loss_date": t["loss_date"], "co2_stored_kg": t["metrics"]["co2_stored_kg"]}
            for t in lost_trees
            if t["has_gps"]
        ],
    }

    return render_template(
        "planner.html",
        attention_trees=attention_trees,
        lost_trees=lost_trees,
        reports=reports,
        pending_reports=pending_reports,
        zones=zones,
        zone_analysis=zone_analysis,
        default_rec=default_rec,
        map_context=map_context,
    )


@app.route("/api/recommend")
def api_recommend() -> Response:
    return jsonify(recommend_replacement_trees(
        request.args.get("micro_environment", ""),
        request.args.get("air_quality_context", ""),
    ))


@app.route("/api/recommend/v2")
def api_recommend_v2() -> Response:
    data = recommend_replacement_trees_v2(
        micro_environment=request.args.get("micro_environment", "Open Sunny Lawn"),
        air_quality_context=request.args.get("air_quality_context", "Moderate Urban Air"),
        sunlight=request.args.get("sunlight", ""),
        soil_type=request.args.get("soil_type", ""),
        soil_moisture=request.args.get("soil_moisture", ""),
        water_availability=request.args.get("water_availability", ""),
        avg_temp_c=safe_float(request.args.get("avg_temp_c"), 24.0),
        rainfall_mm=safe_float(request.args.get("rainfall_mm"), 970.0),
        planting_space=request.args.get("planting_space", ""),
        root_clearance=request.args.get("root_clearance", ""),
        size_preference=request.args.get("size_preference", "Any"),
        native_preference=request.args.get("native_preference", "Prefer Native"),
        top_n=5,
    )
    # Resolve bundled real photo URLs safely (never fabricate stock URLs!)
    for sp in data["species"]:
        sp["photo_url"] = resolve_static_media_url(sp.get("sample_photo")) if sp.get("sample_photo") else url_for("static", filename=PLACEHOLDER_REL)
    return jsonify(data)


@app.route("/planner/zones", methods=["POST"])
@admin_required
def create_planting_zone() -> Response:
    zone_name = (request.form.get("zone_name") or "").strip()
    latitude = safe_float(request.form.get("latitude"), 0.0)
    longitude = safe_float(request.form.get("longitude"), 0.0)
    micro_environment = (request.form.get("micro_environment") or MICRO_ENVIRONMENTS[0]).strip()
    air_quality_context = (request.form.get("air_quality_context") or AIR_QUALITY_CONTEXTS[0]).strip()
    sunlight = (request.form.get("sunlight") or "").strip()
    soil_type = (request.form.get("soil_type") or "").strip()
    soil_moisture = (request.form.get("soil_moisture") or "").strip()
    water_availability = (request.form.get("water_availability") or "").strip()
    planting_space = (request.form.get("planting_space") or "").strip()
    root_clearance = (request.form.get("root_clearance") or "").strip()
    avg_temp_c = safe_float(request.form.get("avg_temp_c"), 24.0)
    rainfall_mm = safe_float(request.form.get("rainfall_mm"), 970.0)
    size_preference = (request.form.get("size_preference") or "Any").strip()
    native_preference = (request.form.get("native_preference") or "Prefer Native").strip()
    selected_species = (request.form.get("selected_species") or "").strip()
    origin_type = (request.form.get("origin_type") or "Barren Gap").strip()
    if origin_type not in ("Barren Gap", "Lost Tree Replacement"):
        origin_type = "Barren Gap"
    previous_tree_code = (request.form.get("previous_tree_code") or "").strip() or None
    priority = (request.form.get("priority") or "Medium").strip()
    if priority not in PRIORITY_OPTIONS:
        priority = "Medium"
    notes = (request.form.get("notes") or "").strip()

    if not zone_name:
        flash("Please enter a Zone Name.", "danger")
        return redirect(url_for("planner"))
    if latitude == 0.0 or longitude == 0.0 or not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
        flash("Please pick valid GPS coordinates on the map or choose a lost tree site.", "danger")
        return redirect(url_for("planner"))

    rec = recommend_replacement_trees_v2(
        micro_environment=micro_environment, air_quality_context=air_quality_context,
        sunlight=sunlight, soil_type=soil_type, soil_moisture=soil_moisture,
        water_availability=water_availability, avg_temp_c=avg_temp_c, rainfall_mm=rainfall_mm,
        planting_space=planting_space, root_clearance=root_clearance,
        size_preference=size_preference, native_preference=native_preference, top_n=5,
    )
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    top_score = float(rec["species"][0]["suitability_score"]) if rec.get("species") else None
    rec_explanation = rec.get("rationale") or ""
    with get_db() as conn:
        prev_tree_id = None
        if origin_type == "Lost Tree Replacement" and previous_tree_code:
            pt_row = conn.execute(
                "SELECT id FROM trees WHERE UPPER(tree_code) = ?", (previous_tree_code.upper(),)
            ).fetchone()
            if pt_row:
                prev_tree_id = int(pt_row["id"])
        conn.execute(
            """
            INSERT INTO planting_zones (
                zone_name, latitude, longitude, micro_environment, air_quality_context,
                origin_type, previous_tree_code, previous_tree_id, selected_species,
                recommended_species, suitability_score, recommendation_explanation,
                priority, plantation_status, notes, sunlight, soil_type, soil_moisture,
                water_availability, planting_space, root_clearance, avg_temp_c, rainfall_mm,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Proposed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                zone_name, latitude, longitude, micro_environment, air_quality_context,
                origin_type, previous_tree_code if origin_type == "Lost Tree Replacement" else None,
                prev_tree_id, selected_species, rec["recommended_species_text"],
                top_score, rec_explanation, priority, notes,
                rec["inputs"]["sunlight"], rec["inputs"]["soil_type"], rec["inputs"]["soil_moisture"],
                rec["inputs"]["water_availability"], rec["inputs"]["planting_space"],
                rec["inputs"]["root_clearance"], avg_temp_c, rainfall_mm, now_ts, now_ts,
            ),
        )
    flash(f"Saved '{zone_name}' as a {priority}-priority Plantation Zone.", "success")
    flush_sqlite_db(DB_PATH, DATABASE_URL)
    return redirect(url_for("planner"))


@app.route("/planner/zones/<int:zone_id>/status", methods=["POST"])
@admin_required
def update_planting_zone_status(zone_id: int) -> Response:
    new_status = (request.form.get("plantation_status") or "Proposed").strip()
    if new_status not in PLANTATION_STATUSES:
        new_status = "Proposed"
    new_priority = (request.form.get("priority") or "Medium").strip()
    if new_priority not in PRIORITY_OPTIONS:
        new_priority = "Medium"
    selected_species = (request.form.get("selected_species") or "").strip()
    create_tree_record = request.form.get("create_sapling") == "1"
    user = get_current_user()
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    today_str = date.today().isoformat()

    with get_db() as conn:
        zone = conn.execute("SELECT * FROM planting_zones WHERE id = ?", (zone_id,)).fetchone()
        if not zone:
            abort(404)
        planted_date = zone["planted_date"] or (today_str if new_status in ("Planted", "Monitoring") else "")
        planted_tree_id = zone["planted_tree_id"]

        if create_tree_record and not planted_tree_id and new_status in ("Planted", "Monitoring"):
            chosen_sci = selected_species or zone["selected_species"] or "Pongamia pinnata"
            kb = lookup_local_species(chosen_sci) or CANONICAL_SPECIES_KB["pongamia pinnata"]
            new_code = generate_next_tree_code(conn)
            cur = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, girth_cm, height_m, health_status,
                    latitude, longitude, zone_name, micro_environment,
                    characteristics, leaf_characteristics, bark_characteristics,
                    flowering_info, fruit_info, ecological_uses, medicinal_uses,
                    environmental_benefits, growing_conditions, geographical_distribution,
                    wood_density, last_inspection_date, photo_path, qr_path, record_source,
                    created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 8.0, 2.0, 'Healthy', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', 'verified', ?, ?, ?)
                """,
                (
                    new_code, kb["common_name"], kb["scientific_name"], kb["kannada_name"],
                    kb["species_category"], kb["family_name"],
                    safe_float(zone["latitude"], MAP_CENTER_LAT), safe_float(zone["longitude"], MAP_CENTER_LNG),
                    zone["zone_name"], zone["micro_environment"],
                    kb["characteristics"], kb["leaf_characteristics"], kb["bark_characteristics"],
                    kb["flowering_info"], kb["fruit_info"], kb["ecological_importance"],
                    kb["medicinal_uses"], kb["environmental_benefits"],
                    kb["growing_conditions"], kb["geographical_distribution"],
                    kb["wood_density"], today_str, user["username"] if user else "", now_ts, now_ts,
                ),
            )
            planted_tree_id = int(cur.lastrowid)
            qr_rel = generate_tree_qr(planted_tree_id, new_code, base_url=request.host_url.rstrip("/"))
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_rel, planted_tree_id))
            if zone["latitude"] is not None and zone["longitude"] is not None:
                _record_gps_location(
                    conn, planted_tree_id, safe_float(zone["latitude"]), safe_float(zone["longitude"]),
                    zone["zone_name"], f"Sapling planted at Replanting Zone #{zone_id}", None, "Manual", capture_date=now_ts,
                )
            _record_environmental_snapshot(
                conn, planted_tree_id, 8.0, 2.0, wood_density=kb["wood_density"],
                growth_rate=kb.get("growth_rate", "medium"), health_status="Healthy", calculation_date=now_ts,
            )
            conn.execute(
                """
                INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path, inspector_name)
                VALUES (?, ?, 'Healthy', 8.0, ?, '', ?)
                """,
                (
                    planted_tree_id, today_str,
                    f"Newly planted sapling linked from Replanting Zone #{zone_id} ({zone['zone_name']}).",
                    user["username"] if user else "",
                ),
            )
            flash(f"Zone marked '{new_status}' and new sapling {new_code} ({kb['common_name']}) added for monitoring!", "success")
        else:
            flash(f"Updated zone '{zone['zone_name']}' to {new_status} ({new_priority} priority).", "success")

        conn.execute(
            """
            UPDATE planting_zones
            SET plantation_status = ?, priority = ?, selected_species = ?,
                planted_date = ?, planted_tree_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_status, new_priority, selected_species or zone["selected_species"] or "", planted_date, planted_tree_id, now_ts, zone_id),
        )
    flush_sqlite_db(DB_PATH, DATABASE_URL)
    return redirect(url_for("planner"))


@app.route("/planner/zones/<int:zone_id>/delete", methods=["POST"])
@admin_required
def delete_planting_zone(zone_id: int) -> Response:
    with get_db() as conn:
        conn.execute("DELETE FROM planting_zones WHERE id = ?", (zone_id,))
    flash("Plantation zone removed.", "info")
    return redirect(url_for("planner"))


@app.route("/report/<int:report_id>/resolve", methods=["POST"])
@admin_required
def resolve_report(report_id: int) -> Response:
    action = (request.form.get("action") or "resolve").strip()
    loss_reason = (request.form.get("loss_reason") or "Storm Damage").strip()
    loss_date = (request.form.get("loss_date") or date.today().isoformat()).strip()
    air_quality_context = (request.form.get("air_quality_context") or "").strip()
    user = get_current_user()

    with get_db() as conn:
        report = conn.execute("SELECT * FROM citizen_reports WHERE id = ?", (report_id,)).fetchone()
        if not report:
            abort(404)
        if action == "dismiss":
            conn.execute("UPDATE citizen_reports SET status = 'Dismissed' WHERE id = ?", (report_id,))
            flash("Citizen report dismissed.", "info")
        elif action == "confirm_lost":
            conn.execute("UPDATE citizen_reports SET status = 'Resolved' WHERE id = ?", (report_id,))
            mark_tree_as_lost(
                conn, tree_id=int(report["tree_id"]), loss_reason=loss_reason, loss_date=loss_date,
                air_quality_context=air_quality_context,
                notes=f"Confirmed from citizen alert #{report_id}: {report['description']}",
                log_inspection=True, inspector_name=user["username"] if user else "",
            )
            flash("Tree marked 'Lost / Removed' and High-Priority replanting zone created!", "warning")
        else:
            conn.execute("UPDATE citizen_reports SET status = 'Resolved' WHERE id = ?", (report_id,))
            flash("Citizen alert marked as resolved.", "success")
    return redirect(url_for("planner"))


# ---------------------------------------------------------------------------
# Routes: Module 13 Comprehensive Reports & Exports (CSV, Excel, PDF)
# ---------------------------------------------------------------------------


def _load_report_context(category: str = "All", status: str = "All", zone: str = "All", source: str = "All", q: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    with get_db() as conn:
        all_rows = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
        zone_rows = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END, id DESC"
        ).fetchall()
        insp_rows = conn.execute(
            """
            SELECT i.*, t.tree_code, t.common_name
            FROM inspections i JOIN trees t ON t.id = i.tree_id
            ORDER BY i.inspection_date DESC, i.id DESC
            """
        ).fetchall()
        pending_row = conn.execute("SELECT COUNT(*) AS cnt FROM citizen_reports WHERE status = 'Pending'").fetchone()

    all_trees = [enrich_tree_row(r) for r in all_rows]
    filtered = smart_search_trees(all_trees, query_text=q, category=category, status=status, zone=zone, source=source)
    zones = [dict(z) for z in zone_rows]
    inspections = [dict(i) for i in insp_rows]
    for ins in inspections:
        ins["health_status"] = normalize_health_status(ins.get("health_status"))
    summary = compute_canopy_summary(all_trees, zones, int(pending_row["cnt"]) if pending_row else 0, inspections)
    return all_trees, filtered, inspections, zones, summary


@app.route("/reports")
def reports() -> str:
    category = (request.args.get("category") or "All").strip()
    status = (request.args.get("status") or "All").strip()
    zone = (request.args.get("zone") or "All").strip()
    source = (request.args.get("source") or "All").strip()
    q = (request.args.get("q") or "").strip()

    all_trees, filtered_trees, inspections, planting_zones, summary = _load_report_context(category, status, zone, source, q)
    lost_trees = [t for t in all_trees if t["is_lost"]]
    available_zones = sorted({t["zone_name"] for t in all_trees if t["zone_name"]})
    zone_analysis = compute_zone_green_cover_analysis(all_trees, planting_zones)

    return render_template(
        "reports.html",
        filtered_trees=filtered_trees,
        lost_trees=lost_trees,
        inspections=inspections[:50],
        planting_zones=planting_zones,
        available_zones=available_zones,
        zone_analysis=zone_analysis,
        summary=summary,
        filters={"category": category, "status": status, "zone": zone, "source": source, "q": q},
        generated_on=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )


@app.route("/reports/export/<report_type>.<fmt>")
def export_report_unified(report_type: str, fmt: str) -> Response:
    if report_type not in REPORT_TITLES or fmt not in ("csv", "xlsx", "pdf"):
        abort(404)
    _all, filtered, inspections, zones, summary = _load_report_context(
        (request.args.get("category") or "All").strip(),
        (request.args.get("status") or "All").strip(),
        (request.args.get("zone") or "All").strip(),
        (request.args.get("source") or "All").strip(),
        (request.args.get("q") or "").strip(),
    )
    title, headers, rows, photo_paths = build_report_dataset(report_type, filtered if report_type in ("inventory", "health", "co2", "native_exotic") else _all, inspections, zones, summary)
    if fmt == "csv":
        return export_csv_response(report_type, headers, rows)
    if fmt == "xlsx":
        return export_excel_response(report_type, title, headers, rows, summary)
    return export_pdf_response(report_type, title, headers, rows, summary, photo_paths, UPLOAD_FOLDER, STATIC_DIR)


# Preserve legacy CSV endpoint URLs cleanly
@app.route("/reports/export/trees.csv")
def export_trees_csv() -> Response:
    return export_report_unified("inventory", "csv")


@app.route("/reports/export/lost.csv")
def export_lost_csv() -> Response:
    return export_report_unified("lost", "csv")


@app.route("/reports/export/replanting.csv")
def export_replanting_csv() -> Response:
    return export_report_unified("replanting", "csv")


# ---------------------------------------------------------------------------
# Routes: Module 14 Dataset, Database, AI & Methodology Transparency
# ---------------------------------------------------------------------------


@app.route("/transparency")
def transparency() -> str:
    table_counts = inspect_table_counts(DB_PATH, DATABASE_URL)
    with get_db() as conn:
        sample_cnt = int(conn.execute("SELECT COUNT(*) AS cnt FROM trees WHERE record_source = 'sample'").fetchone()["cnt"])
        verified_cnt = int(conn.execute("SELECT COUNT(*) AS cnt FROM trees WHERE record_source != 'sample'").fetchone()["cnt"])
    return render_template(
        "transparency.html",
        table_counts=table_counts,
        sample_cnt=sample_cnt,
        verified_cnt=verified_cnt,
        kb_species_count=len(CANONICAL_SPECIES_KB),
        is_postgres=is_postgres_url(DATABASE_URL),
        auto_backups=list_auto_backups(DB_PATH, DATABASE_URL),
    )


init_db()


if __name__ == "__main__":
    init_db()
    debug_mode = os.environ.get("FLASK_DEBUG", "1") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
