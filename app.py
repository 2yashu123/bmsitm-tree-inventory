"""EcoCanopy — Urban & Campus Tree Health Inventory & Geotagging System.

Features:
  - Dual-backend persistent DB layer (SQLite 3 / PostgreSQL via DATABASE_URL)
  - Persistent original photo storage (DATA_DIR disk or Cloudinary CDN)
  - AI-based tree identification (Pl@ntNet v2 / Gemini Vision) with honest unconfigured fallback
  - Live GBIF taxonomy verification + links to India Biodiversity Portal, Kew POWO & WFO
  - Role-based authentication (Admin / Surveyor) with CSRF protection
  - Full CRUD (Add, View, Edit, Update Original Photo, Delete, Inspect, Mark Lost)
  - Interactive Leaflet.js GIS map with photo popups, filters & Navigate-to-Location
  - Interactive clickable Chart.js analytics dashboard
  - Local Level-H QR plaques, allometric CO2 calculator, APTI replanting planner & UTF-8 BOM CSV exports
"""

from __future__ import annotations

import csv
import functools
import io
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
    send_from_directory,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from services.botanical_ai import (
    VERIFIED_SPECIES_KB,
    build_botanical_links,
    get_ai_provider_status,
    identify_tree_image,
    lookup_local_species,
    search_species_catalog_and_gbif,
    verify_species_with_gbif,
)
from services.db import (
    get_storage_backend_info,
    init_schema,
    open_connection,
    save_original_photo,
    validate_original_image,
)

# ---------------------------------------------------------------------------
# Configuration & Directory Initialization
# ---------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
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

# Default map center: Bengaluru (Cubbon Park / MG Road urban green reference area)
MAP_CENTER_LAT = 12.9763
MAP_CENTER_LNG = 77.5929

SPECIES_CATEGORIES = ["Native", "Exotic", "Medicinal", "Ornamental"]
HEALTH_STATUSES = [
    "Healthy",
    "Needs Attention",
    "Critical / Dry",
    "No More (Removed/Fallen)",
]
ACTIVE_HEALTH_STATUSES = [
    "Healthy",
    "Needs Attention",
    "Critical / Dry",
]
LOST_STATUS = "No More (Removed/Fallen)"
LOSS_REASONS = [
    "Storm Damage",
    "Disease/Rot",
    "Urban Construction",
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
ISSUE_TYPES = [
    "Dry/Wilting",
    "Pest/Disease",
    "Physical Damage",
    "Tree Fallen / No More",
    "Other",
]
COMMON_ZONES = [
    "Central Botanical Lawn",
    "North Avenue Roadside",
    "East Lakefront Walk",
    "South Heritage Grove",
    "West Courtyard",
]

LEGACY_SAMPLE_CODES = [f"BMS-T{i:03d}" for i in range(1, 9)]
CURRENT_SAMPLE_CODES = [f"TREE-{i:03d}" for i in range(1, 9)]
LEGACY_SAMPLE_GAP_NAMES = ["Main Gate West Median", "Auditorium South Lawn"]

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "ecocanopy-urban-tree-inventory-2026-secret"
)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB uploads
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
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
    """Initialize schema, run safe column migrations, and seed optional env admin."""
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(QR_FOLDER, exist_ok=True)
    init_schema(DB_PATH, DATABASE_URL)
    _seed_env_admin()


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
# Scientific Calculations & Botanical Recommendation Engine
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


def calculate_ecosystem_metrics(girth_cm: Any, height_m: Any) -> dict[str, float]:
    """Simplified tropical allometric biomass & CO2 calculation."""
    girth = max(0.0, safe_float(girth_cm, 0.0))
    height = max(0.0, safe_float(height_m, 0.0))

    dbh_m = (girth / 100.0) / 3.14159
    agb = 0.25 * (dbh_m ** 2) * height * 600.0
    bgb = 0.26 * agb
    total_biomass = agb + bgb
    carbon_stored = 0.50 * total_biomass
    co2_sequestered_kg = carbon_stored * 3.6663

    return {
        "dbh_m": round(dbh_m, 4),
        "agb_kg": round(agb, 2),
        "bgb_kg": round(bgb, 2),
        "total_biomass_kg": round(total_biomass, 2),
        "carbon_stored_kg": round(carbon_stored, 2),
        "co2_sequestered_kg": round(co2_sequestered_kg, 2),
        "co2_sequestered_tons": round(co2_sequestered_kg / 1000.0, 4),
    }


RECOMMENDATION_CATALOG: dict[str, dict[str, Any]] = {
    "pollution": {
        "label": "High APTI Pollution & Dust Mitigation",
        "summary": (
            "High Air Pollution Tolerance Index (APTI) native species selected "
            "for dense, dust-trapping leaf surfaces, PM2.5 capture, and strong "
            "oxygen output along busy urban avenues."
        ),
        "species": [
            {"common_name": "Peepal", "scientific_name": "Ficus religiosa", "kannada_name": "Arali", "apti_rating": "Very High APTI", "benefit": "Heart-shaped glossy leaves trap fine PM2.5 dust and emit sustained oxygen; keystone bird habitat."},
            {"common_name": "Neem", "scientific_name": "Azadirachta indica", "kannada_name": "Bevu", "apti_rating": "High APTI", "benefit": "Resilient drought-hardy canopy filtering vehicle exhaust with natural antimicrobial foliage."},
            {"common_name": "Honge / Indian Beech", "scientific_name": "Pongamia pinnata", "kannada_name": "Honge", "apti_rating": "High APTI", "benefit": "Bengaluru avenue classic with dust-retention foliage, nitrogen-fixing roots, and compacted-soil tolerance."},
            {"common_name": "Banyan", "scientific_name": "Ficus benghalensis", "kannada_name": "Ala", "apti_rating": "Very High APTI", "benefit": "Thick leathery leaves trap heavy roadside dust while massive canopy anchors wide-open spaces."},
        ],
    },
    "heat_island": {
        "label": "Broad-Canopy Shade & Urban Cooling",
        "summary": "Wide-crowned shade and cooling trees ideal for open sunny lawns and high-UV urban heat-island corridors.",
        "species": [
            {"common_name": "Rain Tree", "scientific_name": "Samanea saman", "kannada_name": "Male Mara", "apti_rating": "High Shade Index", "benefit": "Umbrella canopy dramatically lowers afternoon ambient heat over lawns and walkways."},
            {"common_name": "Tamarind", "scientific_name": "Tamarindus indica", "kannada_name": "Hunase", "apti_rating": "High Drought Tolerance", "benefit": "Dense evergreen foliage resists high UV and Deccan heat while storing long-term carbon."},
            {"common_name": "Jamun", "scientific_name": "Syzygium cumini", "kannada_name": "Nerale", "apti_rating": "High Shade & Carbon", "benefit": "Deep cool canopy with fruit-bearing value for birds and pollinators."},
            {"common_name": "Butterfly Tree", "scientific_name": "Bauhinia purpurea", "kannada_name": "Basavanapada", "apti_rating": "Moderate-High UV Tolerance", "benefit": "Fast-establishing flowering native creating dappled shade for bees and butterflies."},
        ],
    },
    "shaded_courtyard": {
        "label": "Medicinal & Flowering Courtyard Natives",
        "summary": "Medium-canopy fragrant and medicinal native species suited to shaded, moist courtyards with filtered sunlight.",
        "species": [
            {"common_name": "Sampige / Champaca", "scientific_name": "Magnolia champaca", "kannada_name": "Sampige", "apti_rating": "Medium Canopy", "benefit": "Heritage flowering tree prized for fragrant blossoms and moist-soil adaptability."},
            {"common_name": "Ashoka", "scientific_name": "Saraca asoca", "kannada_name": "Ashoka", "apti_rating": "Shade Loving", "benefit": "Thrives in filtered shade with bright blooms and documented Ayurvedic value."},
            {"common_name": "Bakula", "scientific_name": "Mimusops elengi", "kannada_name": "Pagade", "apti_rating": "Evergreen Shade", "benefit": "Compact rounded crown with glossy evergreen leaves and scented flowers."},
            {"common_name": "Indian Gooseberry / Amla", "scientific_name": "Phyllanthus emblica", "kannada_name": "Nelli", "apti_rating": "Medicinal Native", "benefit": "Light-filtering foliage, high vitamin-C medicinal value, and low root invasiveness."},
        ],
    },
    "waterlogged": {
        "label": "Moisture-Tolerant Riparian Natives",
        "summary": "Flood- and waterlogging-tolerant Deccan riparian species that stabilize banks, absorb runoff, and prevent root-rot.",
        "species": [
            {"common_name": "Arjun", "scientific_name": "Terminalia arjuna", "kannada_name": "Holematti", "apti_rating": "High Water Tolerance", "benefit": "Deep stabilizing buttress roots and documented cardioprotective bark properties."},
            {"common_name": "Indian Willow", "scientific_name": "Salix tetrasperma", "kannada_name": "Neeru Hatti", "apti_rating": "Riparian Specialist", "benefit": "Establishes along lakefronts and moist edges to filter stormwater runoff."},
            {"common_name": "Bamboo", "scientific_name": "Bambusa bambos", "kannada_name": "Bidiru", "apti_rating": "Rapid Bio-Filter", "benefit": "Fibrous root mats absorb standing water in low-lying urban basins."},
        ],
    },
}


def recommend_replacement_trees(
    micro_environment: str | None,
    air_quality_context: str | None,
) -> dict[str, Any]:
    micro = (micro_environment or "").strip()
    air = (air_quality_context or "").strip()

    matched_keys: list[str] = []
    if micro == "High Dust / Roadside Pollution" or air == "High PM2.5 / Vehicle Exhaust":
        matched_keys.append("pollution")
    if micro == "Open Sunny Lawn" or air == "Heat Island / High UV":
        matched_keys.append("heat_island")
    if micro == "Shaded / Moist Courtyard":
        matched_keys.append("shaded_courtyard")
    if micro == "Waterlogged / Low-Lying":
        matched_keys.append("waterlogged")

    if not matched_keys:
        matched_keys.append("heat_island")

    species_list: list[dict[str, str]] = []
    seen_sci: set[str] = set()
    matched_labels: list[str] = []
    rationale_parts: list[str] = []

    for key in matched_keys:
        group = RECOMMENDATION_CATALOG[key]
        matched_labels.append(group["label"])
        rationale_parts.append(group["summary"])
        for item in group["species"]:
            if item["scientific_name"] not in seen_sci:
                seen_sci.add(item["scientific_name"])
                entry = dict(item)
                entry["category_reason"] = group["label"]
                species_list.append(entry)

    species_summary = ", ".join(
        f"{item['scientific_name']} ({item['common_name']} / {item['kannada_name']})"
        for item in species_list
    )

    return {
        "micro_environment": micro or "Open Sunny Lawn",
        "air_quality_context": air or "Moderate Urban Air",
        "matched_labels": matched_labels,
        "rationale": " ".join(rationale_parts),
        "species": species_list,
        "recommended_species_text": species_summary,
    }


def infer_air_quality_from_micro(micro_environment: str | None) -> str:
    micro = (micro_environment or "").strip()
    if micro == "High Dust / Roadside Pollution":
        return "High PM2.5 / Vehicle Exhaust"
    if micro == "Open Sunny Lawn":
        return "Heat Island / High UV"
    return "Moderate Urban Air"


# ---------------------------------------------------------------------------
# Media Resolution & QR Generation Helpers
# ---------------------------------------------------------------------------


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
    rows = conn.execute("SELECT tree_code FROM trees").fetchall()
    max_num = 0
    for row in rows:
        code = str(row["tree_code"] or "").strip()
        match = re.match(r"^TREE-(\d+)$", code, flags=re.IGNORECASE)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"TREE-{max_num + 1:03d}"


def mark_tree_as_lost(
    conn: Any,
    tree_id: int,
    loss_reason: str,
    loss_date: str | None = None,
    air_quality_context: str | None = None,
    notes: str | None = None,
    photo_path: str | None = None,
    log_inspection: bool = True,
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
        SET health_status = ?, loss_reason = ?, loss_date = ?, updated_at = ?
        WHERE id = ?
        """,
        (LOST_STATUS, clean_reason, clean_date, now_ts, tree_id),
    )

    if log_inspection:
        insp_notes = (notes or "").strip() or (
            f"Tree marked as {LOST_STATUS}. Reason: {clean_reason}."
        )
        conn.execute(
            """
            INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tree_id,
                clean_date,
                LOST_STATUS,
                safe_float(tree["girth_cm"]),
                insp_notes,
                photo_path or tree["photo_path"] or "",
            ),
        )

    rec = recommend_replacement_trees(tree["micro_environment"], clean_air)
    existing_zone = conn.execute(
        """
        SELECT id FROM planting_zones
        WHERE previous_tree_code = ? AND origin_type = 'Lost Tree Replacement'
        """,
        (tree["tree_code"],),
    ).fetchone()

    zone_notes = (
        f"Auto-generated replacement plan for lost tree {tree['tree_code']} "
        f"({tree['common_name']}). Loss reason: {clean_reason} on {clean_date}."
    )
    if notes and notes.strip():
        zone_notes += f" {notes.strip()}"

    if existing_zone:
        zone_id = int(existing_zone["id"])
        conn.execute(
            """
            UPDATE planting_zones
            SET zone_name = ?, latitude = ?, longitude = ?, micro_environment = ?,
                air_quality_context = ?, recommended_species = ?, priority = 'High', notes = ?
            WHERE id = ?
            """,
            (
                tree["zone_name"] or "Urban Loss Site",
                safe_float(tree["latitude"], MAP_CENTER_LAT),
                safe_float(tree["longitude"], MAP_CENTER_LNG),
                tree["micro_environment"],
                clean_air,
                rec["recommended_species_text"],
                zone_notes,
                zone_id,
            ),
        )
    else:
        cursor = conn.execute(
            """
            INSERT INTO planting_zones (
                zone_name, latitude, longitude, micro_environment,
                air_quality_context, origin_type, previous_tree_code,
                recommended_species, priority, notes
            )
            VALUES (?, ?, ?, ?, ?, 'Lost Tree Replacement', ?, ?, 'High', ?)
            """,
            (
                tree["zone_name"] or "Urban Loss Site",
                safe_float(tree["latitude"], MAP_CENTER_LAT),
                safe_float(tree["longitude"], MAP_CENTER_LNG),
                tree["micro_environment"],
                clean_air,
                tree["tree_code"],
                rec["recommended_species_text"],
                zone_notes,
            ),
        )
        zone_id = int(cursor.lastrowid)

    return {"zone_id": zone_id, "recommendation": rec, "loss_date": clean_date}


def enrich_tree_row(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["girth_cm"] = safe_float(data.get("girth_cm"))
    data["height_m"] = safe_float(data.get("height_m"))
    data["latitude"] = safe_float(data.get("latitude"), MAP_CENTER_LAT)
    data["longitude"] = safe_float(data.get("longitude"), MAP_CENTER_LNG)
    data["common_name"] = data.get("common_name") or "Unnamed Tree"
    data["scientific_name"] = data.get("scientific_name") or "Unidentified"
    data["kannada_name"] = data.get("kannada_name") or ""
    data["family_name"] = data.get("family_name") or ""
    data["zone_name"] = data.get("zone_name") or "Central Botanical Lawn"
    data["characteristics"] = data.get("characteristics") or ""
    data["ecological_uses"] = data.get("ecological_uses") or ""
    data["medicinal_uses"] = data.get("medicinal_uses") or ""
    data["environmental_benefits"] = data.get("environmental_benefits") or ""
    data["loss_reason"] = data.get("loss_reason") or ""
    data["loss_date"] = data.get("loss_date") or ""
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
    data["is_lost"] = data.get("health_status") == LOST_STATUS

    metrics = calculate_ecosystem_metrics(data["girth_cm"], data["height_m"])
    data["metrics"] = metrics
    data["co2_kg"] = metrics["co2_sequestered_kg"]
    data["photo_url"] = resolve_static_media_url(data.get("photo_path"))
    data["has_photo"] = file_exists_in_static(data.get("photo_path"))
    data["qr_exists"] = file_exists_in_static(data.get("qr_path"))
    data["qr_url"] = resolve_static_media_url(data.get("qr_path")) if data["qr_exists"] else ""
    data["botanical_links"] = build_botanical_links(
        data["scientific_name"], data["gbif_usage_key"] or None
    )
    data["navigate_url"] = (
        f"https://www.google.com/maps/dir/?api=1&destination={data['latitude']:.6f},{data['longitude']:.6f}"
    )
    return data


def compute_canopy_summary(
    trees: list[dict[str, Any]],
    planting_zones: list[dict[str, Any]],
    pending_reports_count: int = 0,
) -> dict[str, Any]:
    active_trees = [t for t in trees if not t["is_lost"]]
    lost_trees = [t for t in trees if t["is_lost"]]

    healthy_count = sum(1 for t in active_trees if t["health_status"] == "Healthy")
    attention_count = sum(1 for t in active_trees if t["health_status"] == "Needs Attention")
    critical_count = sum(1 for t in active_trees if t["health_status"] == "Critical / Dry")
    lost_count = len(lost_trees)

    active_total = len(active_trees)
    healthy_pct = round((healthy_count / active_total) * 100.0, 1) if active_total else 0.0

    active_co2_kg = round(sum(t["metrics"]["co2_sequestered_kg"] for t in active_trees), 2)
    active_co2_tons = round(active_co2_kg / 1000.0, 3)
    active_biomass_kg = round(sum(t["metrics"]["total_biomass_kg"] for t in active_trees), 2)
    active_carbon_kg = round(sum(t["metrics"]["carbon_stored_kg"] for t in active_trees), 2)
    lost_co2_kg = round(sum(t["metrics"]["co2_sequestered_kg"] for t in lost_trees), 2)
    lost_carbon_kg = round(sum(t["metrics"]["carbon_stored_kg"] for t in lost_trees), 2)

    species_counts = {cat: 0 for cat in SPECIES_CATEGORIES}
    for t in active_trees:
        cat = t.get("species_category") or "Native"
        species_counts[cat] = species_counts.get(cat, 0) + 1

    native_vs_exotic = {
        "Native": sum(1 for t in active_trees if t.get("species_category") in ("Native", "Medicinal")),
        "Exotic": sum(1 for t in active_trees if t.get("species_category") == "Exotic"),
        "Ornamental": sum(1 for t in active_trees if t.get("species_category") == "Ornamental"),
    }

    # Species-wise distribution (common names)
    species_name_map: dict[str, int] = {}
    zone_map: dict[str, int] = {}
    for t in trees:
        nm = t["common_name"].split("/")[0].strip()
        species_name_map[nm] = species_name_map.get(nm, 0) + 1
        zn = t["zone_name"] or "Unspecified"
        zone_map[zn] = zone_map.get(zn, 0) + 1

    sorted_species = sorted(species_name_map.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    sorted_zones = sorted(zone_map.items(), key=lambda kv: (-kv[1], kv[0]))

    native_count = species_counts.get("Native", 0) + species_counts.get("Medicinal", 0)
    native_pct = round((native_count / active_total) * 100.0, 1) if active_total else 0.0
    verified_count = sum(1 for t in trees if not t["is_sample"])
    sample_count = sum(1 for t in trees if t["is_sample"])
    high_priority_zones = sum(1 for z in planting_zones if z.get("priority") == "High")

    return {
        "total_records": len(trees),
        "active_trees": active_total,
        "verified_count": verified_count,
        "sample_count": sample_count,
        "healthy_count": healthy_count,
        "healthy_pct": healthy_pct,
        "attention_count": attention_count,
        "critical_count": critical_count,
        "attention_and_critical": attention_count + critical_count,
        "lost_count": lost_count,
        "lost_co2_kg": lost_co2_kg,
        "lost_carbon_kg": lost_carbon_kg,
        "active_co2_kg": active_co2_kg,
        "active_co2_tons": active_co2_tons,
        "active_biomass_kg": active_biomass_kg,
        "active_carbon_kg": active_carbon_kg,
        "pending_replanting_zones": len(planting_zones),
        "high_priority_zones": high_priority_zones,
        "pending_reports_count": pending_reports_count,
        "species_counts": species_counts,
        "native_vs_exotic": native_vs_exotic,
        "native_pct": native_pct,
        "health_chart": {
            "labels": ["Healthy", "Needs Attention", "Critical / Dry", "No More (Removed/Fallen)"],
            "values": [healthy_count, attention_count, critical_count, lost_count],
        },
        "species_wise_chart": {
            "labels": [k for k, _ in sorted_species],
            "values": [v for _, v in sorted_species],
        },
        "zone_chart": {
            "labels": [k for k, _ in sorted_zones],
            "values": [v for _, v in sorted_zones],
        },
        "car_km_equivalent": round(active_co2_kg / 0.192, 0) if active_co2_kg else 0,
    }


# ---------------------------------------------------------------------------
# Template Context & Filters
# ---------------------------------------------------------------------------


@app.template_filter("num")
def format_num(value: Any, decimals: int = 2) -> str:
    val = safe_float(value, 0.0)
    return f"{val:,.{decimals}f}"


@app.template_filter("status_slug")
def status_slug(status: str | None) -> str:
    s = (status or "").lower()
    if "no more" in s or "removed" in s or "fallen" in s:
        return "lost"
    if "critical" in s or "dry" in s:
        return "critical"
    if "attention" in s:
        return "attention"
    return "healthy"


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
        "APP_TITLE": "EcoCanopy — Tree Health Inventory & Geotagging System",
        "MAP_CENTER_LAT": MAP_CENTER_LAT,
        "MAP_CENTER_LNG": MAP_CENTER_LNG,
        "SPECIES_CATEGORIES": SPECIES_CATEGORIES,
        "HEALTH_STATUSES": HEALTH_STATUSES,
        "ACTIVE_HEALTH_STATUSES": ACTIVE_HEALTH_STATUSES,
        "LOST_STATUS": LOST_STATUS,
        "LOSS_REASONS": LOSS_REASONS,
        "MICRO_ENVIRONMENTS": MICRO_ENVIRONMENTS,
        "AIR_QUALITY_CONTEXTS": AIR_QUALITY_CONTEXTS,
        "ISSUE_TYPES": ISSUE_TYPES,
        "COMMON_ZONES": COMMON_ZONES,
        "NAV_PENDING_REPORTS": pending_reports,
        "TODAY_ISO": date.today().isoformat(),
        "CURRENT_USER": get_current_user(),
        "HAS_USERS": has_any_users(),
        "AI_STATUS": get_ai_provider_status(),
        "STORAGE_INFO": get_storage_backend_info(DB_PATH, DATABASE_URL),
        "csrf_token": get_csrf_token,
        "resolve_media_url": resolve_static_media_url,
    }


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------


@app.errorhandler(404)
def handle_404(_err: Any) -> tuple[str, int]:
    return (
        render_template(
            "error.html",
            code=404,
            title="Page or Record Not Found",
            message="The requested tree record or page could not be found.",
        ),
        404,
    )


@app.errorhandler(RequestEntityTooLarge)
def handle_413(_err: Any) -> tuple[str, int]:
    return (
        render_template(
            "error.html",
            code=413,
            title="Image Too Large",
            message="Please upload an image smaller than 10 MB (JPG, JPEG, PNG, or WEBP).",
        ),
        413,
    )


@app.errorhandler(500)
def handle_500(_err: Any) -> tuple[str, int]:
    return (
        render_template(
            "error.html",
            code=500,
            title="Unexpected Server Error",
            message="Something went wrong while processing your request. Please try again.",
        ),
        500,
    )


# ---------------------------------------------------------------------------
# Authentication & Role Management Routes
# ---------------------------------------------------------------------------


@app.route("/setup", methods=["GET", "POST"])
def setup_admin() -> str | Response:
    """One-time first-run administrator creation (prevents hardcoded passwords)."""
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
                    """
                    INSERT INTO users (username, display_name, password_hash, role, created_at)
                    VALUES (?, ?, ?, 'admin', ?)
                    """,
                    (
                        username,
                        display_name,
                        generate_password_hash(password),
                        datetime.now().strftime("%Y-%m-%d %H:%M"),
                    ),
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
            user = conn.execute(
                "SELECT * FROM users WHERE LOWER(username) = ?", (username,)
            ).fetchone()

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
                            """
                            INSERT INTO users (username, display_name, password_hash, role, created_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                username,
                                display_name,
                                generate_password_hash(password),
                                role,
                                datetime.now().strftime("%Y-%m-%d %H:%M"),
                            ),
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


# ---------------------------------------------------------------------------
# Routes: AI Tree Identification & Botanical Verification APIs
# ---------------------------------------------------------------------------


@app.route("/identify")
def identify_page() -> str:
    """Dedicated mobile-friendly 'Identify Tree Using AI' preview & lookup page."""
    return render_template("identify.html")


@app.route("/api/identify-tree", methods=["POST"])
def api_identify_tree() -> Response:
    """Analyze an uploaded/captured tree photograph using real AI API + GBIF verification."""
    photo = request.files.get("photo")
    if not photo or not photo.filename:
        return jsonify({"error": "Please capture or upload a tree photograph first."}), 400

    try:
        image_bytes, raw_name = validate_original_image(photo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    ext = raw_name.rsplit(".", 1)[1].lower()
    mime_map = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
    mime_type = mime_map.get(ext, "image/jpeg")

    organ = (request.form.get("organ") or "leaf").strip().lower()
    result = identify_tree_image(image_bytes, raw_name, mime_type=mime_type, organ=organ)
    return jsonify(result)


@app.route("/api/botanical/lookup")
def api_botanical_lookup() -> Response:
    """Search verified local botanical KB + live GBIF Backbone Taxonomy."""
    q = (request.args.get("q") or "").strip()
    return jsonify(search_species_catalog_and_gbif(q, limit=10))


@app.route("/api/botanical/verify")
def api_botanical_verify() -> Response:
    """Validate a scientific name against GBIF + return reference links."""
    sci = (request.args.get("scientific_name") or "").strip()
    if not sci:
        return jsonify({"error": "scientific_name is required"}), 400
    gbif = verify_species_with_gbif(sci)
    local = lookup_local_species(sci)
    usage_key = gbif["gbif_usage_key"] if gbif else ""
    return jsonify(
        {
            "scientific_name": (gbif["scientific_name"] if gbif else sci),
            "gbif_verified": bool(gbif),
            "gbif": gbif,
            "local_kb": local,
            "links": build_botanical_links(gbif["scientific_name"] if gbif else sci, usage_key),
        }
    )


# ---------------------------------------------------------------------------
# Routes: Interactive Dashboard & Sample Data Seeder
# ---------------------------------------------------------------------------


@app.route("/")
def dashboard() -> str:
    with get_db() as conn:
        raw_trees = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
        raw_zones = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, id DESC"
        ).fetchall()
        pending_reports_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM citizen_reports WHERE status = 'Pending'"
        ).fetchone()

    trees = [enrich_tree_row(r) for r in raw_trees]
    zones = [dict(z) for z in raw_zones]
    for z in zones:
        z["latitude"] = safe_float(z.get("latitude"), MAP_CENTER_LAT)
        z["longitude"] = safe_float(z.get("longitude"), MAP_CENTER_LNG)
        z["rec_detail"] = recommend_replacement_trees(
            z.get("micro_environment"), z.get("air_quality_context")
        )

    pending_reports_count = int(pending_reports_row["cnt"]) if pending_reports_row else 0
    summary = compute_canopy_summary(trees, zones, pending_reports_count)

    recently_registered = sorted(
        trees, key=lambda t: (t.get("created_at") or "", t["id"]), reverse=True
    )[:5]
    recently_updated = sorted(
        trees, key=lambda t: (t.get("updated_at") or "", t["id"]), reverse=True
    )[:5]

    map_trees = [
        {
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
            "is_sample": t["is_sample"],
            "record_source": t["record_source"],
            "loss_reason": t["loss_reason"],
            "loss_date": t["loss_date"],
            "zone_name": t["zone_name"],
            "micro_environment": t["micro_environment"],
            "ecological_uses": t["ecological_uses"],
            "girth_cm": t["girth_cm"],
            "height_m": t["height_m"],
            "co2_kg": t["metrics"]["co2_sequestered_kg"],
            "latitude": t["latitude"],
            "longitude": t["longitude"],
            "created_at": t.get("created_at") or "",
            "updated_at": t.get("updated_at") or "",
            "photo_url": t["photo_url"],
            "navigate_url": t["navigate_url"],
            "profile_url": url_for("tree_profile", tree_id=t["id"]),
        }
        for t in trees
    ]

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
            "recommended_species": z["recommended_species"],
            "priority": z["priority"],
            "notes": z.get("notes") or "",
            "rationale": z["rec_detail"]["rationale"],
            "planner_url": url_for("planner"),
        }
        for z in zones
    ]

    return render_template(
        "dashboard.html",
        trees=trees,
        zones=zones,
        summary=summary,
        recently_registered=recently_registered,
        recently_updated=recently_updated,
        map_trees=map_trees,
        map_zones=map_zones,
    )


@app.route("/load-sample-data", methods=["POST"])
@admin_required
def load_sample_data() -> Response:
    """Refresh illustrative sample records (clearly tagged record_source='sample')."""
    base_url = request.host_url.rstrip("/")

    sample_trees = [
        ("TREE-001", "ficus religiosa", 215.0, 16.5, "Healthy", None, None, 12.97765, 77.59340, "North Avenue Roadside", "High Dust / Roadside Pollution",
         [("2025-11-12", "Healthy", 209.0, "Baseline audit (sample). Massive fluted trunk and sturdy anchor roots.", "sample_photos/tree_001_before.jpg"),
          ("2026-08-22", "Healthy", 215.0, "Mature sacred fig thriving despite roadside dust (sample).", "sample_photos/tree_001_after.jpg")]),
        ("TREE-002", "azadirachta indica", 148.0, 12.2, "Healthy", None, None, 12.97655, 77.59265, "Central Botanical Lawn", "High Dust / Roadside Pollution",
         [("2025-10-05", "Healthy", 144.0, "Balanced branching and healthy post-monsoon flush (sample).", "sample_photos/tree_002_before.jpg"),
          ("2026-09-14", "Healthy", 148.0, "Dense evergreen crown with no pest damage (sample).", "sample_photos/tree_002_after.jpg")]),
        ("TREE-003", "samanea saman", 280.0, 18.0, "Healthy", None, None, 12.97610, 77.59320, "Central Botanical Lawn", "Open Sunny Lawn",
         [("2025-09-20", "Healthy", 274.0, "Expansive umbrella canopy providing deep lawn shade (sample).", "sample_photos/tree_003_before.jpg"),
          ("2026-10-02", "Healthy", 280.0, "Strong girth expansion and healthy canopy (sample).", "sample_photos/tree_003_after.jpg")]),
        ("TREE-004", "pongamia pinnata", 112.0, 9.8, "Needs Attention", None, None, 12.97730, 77.59195, "North Avenue Roadside", "High Dust / Roadside Pollution",
         [("2025-12-10", "Healthy", 109.0, "Healthy roadside canopy during winter survey (sample).", "sample_photos/tree_004_before.jpg"),
          ("2026-11-04", "Needs Attention", 112.0, "New blossoms present, but lower foliage shows dust stress (sample).", "sample_photos/tree_004_after.jpg")]),
        ("TREE-005", "saraca asoca", 86.0, 8.5, "Healthy", None, None, 12.97625, 77.59095, "West Courtyard", "Shaded / Moist Courtyard",
         [("2026-01-18", "Healthy", 83.0, "Bright orange-red blossoms developing (sample).", "sample_photos/tree_005_before.jpg"),
          ("2026-10-19", "Healthy", 86.0, "Peak vibrant flowering in damp loam bed (sample).", "sample_photos/tree_005_after.jpg")]),
        ("TREE-006", "syzygium cumini", 164.0, 13.4, "Critical / Dry", None, None, 12.97495, 77.59285, "South Heritage Grove", "Open Sunny Lawn",
         [("2025-11-28", "Healthy", 163.0, "Intact green crown before dry summer season (sample).", "sample_photos/tree_006_before.jpg"),
          ("2026-11-20", "Critical / Dry", 164.0, "Severe defoliation and dry upper branches; urgent irrigation advised (sample).", "sample_photos/tree_006_after.jpg")]),
        ("TREE-007", "ficus benghalensis", 245.0, 15.8, "Needs Attention", None, None, 12.97565, 77.59480, "East Lakefront Walk", "Waterlogged / Low-Lying",
         [("2026-02-07", "Healthy", 240.0, "Spreading crown and sturdy aerial prop roots (sample).", "sample_photos/tree_007_before.jpg"),
          ("2026-11-11", "Needs Attention", 245.0, "Interveinal yellowing after prolonged waterlogging (sample).", "sample_photos/tree_007_after.jpg")]),
        ("TREE-008", "delonix regia", 190.0, 13.0, LOST_STATUS, "Storm Damage", "2026-09-18", 12.97520, 77.59165, "South Heritage Grove", "High Dust / Roadside Pollution",
         [("2025-08-15", "Healthy", 189.0, "Broad flowering crown; mild trunk lean noted (sample).", "sample_photos/tree_008_before.jpg"),
          ("2026-09-18", LOST_STATUS, 190.0, "Uprooted during September windstorm; replacement auto-triggered (sample).", "sample_photos/tree_008_after.jpg")]),
    ]

    created_ids: dict[str, int] = {}
    sample_codes_to_refresh = LEGACY_SAMPLE_CODES + CURRENT_SAMPLE_CODES
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    with get_db() as conn:
        ph = ",".join("?" for _ in sample_codes_to_refresh)
        conn.execute(f"DELETE FROM trees WHERE tree_code IN ({ph})", sample_codes_to_refresh)
        conn.execute(f"DELETE FROM planting_zones WHERE previous_tree_code IN ({ph})", sample_codes_to_refresh)
        gap_names = LEGACY_SAMPLE_GAP_NAMES + ["North Avenue Median Gap", "East Lakefront Promenade Gap"]
        gph = ",".join("?" for _ in gap_names)
        conn.execute(f"DELETE FROM planting_zones WHERE origin_type = 'Barren Gap' AND zone_name IN ({gph})", gap_names)

        for code, kb_key, girth, height, status, loss_r, loss_d, lat, lng, zone, micro, insps in sample_trees:
            kb = VERIFIED_SPECIES_KB[kb_key]
            latest_photo = insps[-1][4]
            links = build_botanical_links(kb["scientific_name"])
            cursor = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, girth_cm, height_m, health_status,
                    loss_reason, loss_date, latitude, longitude, zone_name,
                    micro_environment, characteristics, ecological_uses, medicinal_uses,
                    environmental_benefits, photo_path, qr_path, record_source,
                    ai_identified, ai_confidence, ai_provider, botanical_source_url,
                    gbif_usage_key, created_by, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'sample', 0, NULL, '', ?, '', 'sample_seeder', ?, ?)
                """,
                (
                    code, kb["common_name"], kb["scientific_name"], kb["kannada_name"],
                    kb["species_category"], kb["family_name"], girth, height, status,
                    loss_r, loss_d, lat, lng, zone, micro,
                    kb["characteristics"], kb["ecological_importance"], kb["medicinal_uses"],
                    kb["environmental_benefits"], latest_photo, links["gbif"], now_ts, now_ts,
                ),
            )
            tid = int(cursor.lastrowid)
            created_ids[code] = tid
            qr_path = generate_tree_qr(tid, code, base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_path, tid))

            for i_date, i_status, i_girth, i_notes, photo_rel in insps:
                conn.execute(
                    """
                    INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (tid, i_date, i_status, i_girth, i_notes, photo_rel),
                )

            if status == LOST_STATUS:
                mark_tree_as_lost(
                    conn, tree_id=tid, loss_reason=loss_r or "Storm Damage",
                    loss_date=loss_d or "2026-09-18",
                    air_quality_context="High PM2.5 / Vehicle Exhaust",
                    notes="Auto-linked from sample record (not an actual campus survey).",
                    log_inspection=False,
                )

        for gap_name, lat, lng, micro, air, prio, note in [
            ("North Avenue Median Gap", 12.97785, 77.59245, "High Dust / Roadside Pollution", "High PM2.5 / Vehicle Exhaust", "High", "Sample barren gap facing roadside traffic exhaust."),
            ("East Lakefront Promenade Gap", 12.97595, 77.59515, "Waterlogged / Low-Lying", "Moderate Urban Air", "Medium", "Sample low-lying edge suited to riparian natives."),
        ]:
            rec = recommend_replacement_trees(micro, air)
            conn.execute(
                """
                INSERT INTO planting_zones (
                    zone_name, latitude, longitude, micro_environment, air_quality_context,
                    origin_type, previous_tree_code, recommended_species, priority, notes
                ) VALUES (?, ?, ?, ?, ?, 'Barren Gap', NULL, ?, ?, ?)
                """,
                (gap_name, lat, lng, micro, air, rec["recommended_species_text"], prio, note),
            )

        for code, issue, desc, r_at in [
            ("TREE-006", "Dry/Wilting", "Sample alert: Upper canopy looks sparse and bare.", "2026-12-18 14:25"),
            ("TREE-004", "Pest/Disease", "Sample alert: Dust stress noticed along lower roadside branches.", "2026-12-22 09:40"),
        ]:
            tid = created_ids.get(code)
            if tid:
                conn.execute(
                    "INSERT INTO citizen_reports (tree_id, issue_type, description, reported_at, status) VALUES (?, ?, ?, ?, 'Pending')",
                    (tid, issue, desc, r_at),
                )

    flash(
        "Loaded 8 ILLUSTRATIVE SAMPLE tree records (clearly marked 'Sample Data', Wikimedia Commons photos — NOT verified campus survey data).",
        "info",
    )
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------------------
# Routes: Add / Edit / Update Photo / Delete Tree
# ---------------------------------------------------------------------------


@app.route("/add", methods=["GET", "POST"])
@login_required
def add_tree() -> str | Response:
    user = get_current_user()
    with get_db() as conn:
        next_code = generate_next_tree_code(conn)

    if request.method == "POST":
        custom_code = (request.form.get("tree_code") or "").strip().upper()
        common_name = (request.form.get("common_name") or "").strip()
        scientific_name = (request.form.get("scientific_name") or "").strip()
        kannada_name = (request.form.get("kannada_name") or "").strip()
        family_name = (request.form.get("family_name") or "").strip()
        species_category = (request.form.get("species_category") or "Native").strip()
        if species_category not in SPECIES_CATEGORIES:
            species_category = "Native"

        girth_cm = safe_float(request.form.get("girth_cm"), 0.0)
        height_m = safe_float(request.form.get("height_m"), 0.0)
        health_status = (request.form.get("health_status") or "Healthy").strip()
        if health_status not in HEALTH_STATUSES:
            health_status = "Healthy"

        latitude = safe_float(request.form.get("latitude"), MAP_CENTER_LAT)
        longitude = safe_float(request.form.get("longitude"), MAP_CENTER_LNG)
        zone_name = (request.form.get("zone_name") or "Central Botanical Lawn").strip()
        micro_environment = (request.form.get("micro_environment") or MICRO_ENVIRONMENTS[1]).strip()
        if micro_environment not in MICRO_ENVIRONMENTS:
            micro_environment = MICRO_ENVIRONMENTS[1]

        characteristics = (request.form.get("characteristics") or "").strip()
        ecological_uses = (request.form.get("ecological_uses") or "").strip()
        medicinal_uses = (request.form.get("medicinal_uses") or "").strip()
        environmental_benefits = (request.form.get("environmental_benefits") or "").strip()
        ai_identified = 1 if request.form.get("ai_identified") == "1" else 0
        ai_confidence_raw = request.form.get("ai_confidence")
        ai_confidence = safe_float(ai_confidence_raw, None) if ai_confidence_raw else None  # type: ignore[arg-type]
        ai_provider = (request.form.get("ai_provider") or "").strip()
        botanical_source_url = (request.form.get("botanical_source_url") or "").strip()
        gbif_usage_key = (request.form.get("gbif_usage_key") or "").strip()

        loss_reason = (request.form.get("loss_reason") or "").strip() or None
        loss_date = (request.form.get("loss_date") or "").strip() or None
        air_quality_context = (
            request.form.get("air_quality_context")
            or infer_air_quality_from_micro(micro_environment)
        ).strip()

        errors: list[str] = []
        if not common_name:
            errors.append("Common Name is required.")
        if not scientific_name:
            errors.append("Scientific Name is required.")
        if girth_cm <= 0:
            errors.append("Trunk Girth (cm) must be measured and greater than 0.")
        if height_m <= 0:
            errors.append("Estimated Tree Height (m) must be greater than 0.")
        if not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0):
            errors.append("Please enter valid GPS coordinates.")

        with get_db() as conn:
            tree_code = custom_code if custom_code else generate_next_tree_code(conn)
            dup = conn.execute("SELECT id FROM trees WHERE UPPER(tree_code) = ?", (tree_code,)).fetchone()
            if dup:
                errors.append(f"Tree ID '{tree_code}' already exists. Please use a unique ID or leave it auto-generated.")

        photo_path = ""
        if not errors:
            uploaded_file = request.files.get("photo")
            try:
                photo_path = save_original_photo(uploaded_file, UPLOAD_FOLDER, tree_code=tree_code)
            except Exception as exc:
                errors.append(str(exc))

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("add_tree.html", next_code=next_code, form_data=request.form)

        base_url = request.host_url.rstrip("/")
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        created_by = user["username"] if user else ""

        with get_db() as conn:
            cursor = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, girth_cm, height_m, health_status,
                    loss_reason, loss_date, latitude, longitude, zone_name,
                    micro_environment, characteristics, ecological_uses, medicinal_uses,
                    environmental_benefits, photo_path, qr_path, record_source,
                    ai_identified, ai_confidence, ai_provider, botanical_source_url,
                    gbif_usage_key, created_by, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'verified', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, family_name, girth_cm, height_m, health_status,
                    loss_reason if health_status == LOST_STATUS else None,
                    (loss_date or date.today().isoformat()) if health_status == LOST_STATUS else None,
                    latitude, longitude, zone_name, micro_environment,
                    characteristics, ecological_uses, medicinal_uses, environmental_benefits,
                    photo_path, ai_identified, ai_confidence, ai_provider,
                    botanical_source_url, gbif_usage_key, created_by, now_ts, now_ts,
                ),
            )
            tree_id = int(cursor.lastrowid)
            qr_path = generate_tree_qr(tree_id, tree_code, base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_path, tree_id))
            conn.execute(
                """
                INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    tree_id,
                    loss_date if (health_status == LOST_STATUS and loss_date) else date.today().isoformat(),
                    health_status,
                    girth_cm,
                    "Verified field registration entry logged via EcoCanopy.",
                    photo_path,
                ),
            )
            if health_status == LOST_STATUS:
                mark_tree_as_lost(
                    conn, tree_id=tree_id, loss_reason=loss_reason or "Other",
                    loss_date=loss_date or date.today().isoformat(),
                    air_quality_context=air_quality_context,
                    notes="Logged directly as lost historical record during survey.",
                    log_inspection=False,
                )

        flash(f"Verified tree record {tree_code} ({common_name}) saved permanently with QR plaque!", "success")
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
        species_category = (request.form.get("species_category") or tree["species_category"]).strip()
        if species_category not in SPECIES_CATEGORIES:
            species_category = "Native"
        girth_cm = safe_float(request.form.get("girth_cm"), tree["girth_cm"])
        height_m = safe_float(request.form.get("height_m"), tree["height_m"])
        health_status = (request.form.get("health_status") or tree["health_status"]).strip()
        if health_status not in HEALTH_STATUSES:
            health_status = tree["health_status"]
        latitude = safe_float(request.form.get("latitude"), tree["latitude"])
        longitude = safe_float(request.form.get("longitude"), tree["longitude"])
        zone_name = (request.form.get("zone_name") or tree["zone_name"]).strip()
        micro_environment = (request.form.get("micro_environment") or tree["micro_environment"]).strip()
        characteristics = (request.form.get("characteristics") or "").strip()
        ecological_uses = (request.form.get("ecological_uses") or "").strip()
        medicinal_uses = (request.form.get("medicinal_uses") or "").strip()
        environmental_benefits = (request.form.get("environmental_benefits") or "").strip()
        record_source = (request.form.get("record_source") or tree["record_source"]).strip().lower()
        if record_source not in ("verified", "sample"):
            record_source = "verified"

        errors = []
        if not common_name or not scientific_name:
            errors.append("Common Name and Scientific Name are required.")
        if girth_cm <= 0 or height_m <= 0:
            errors.append("Girth and Height must be positive numbers.")
        with get_db() as conn:
            dup = conn.execute(
                "SELECT id FROM trees WHERE UPPER(tree_code) = ? AND id != ?",
                (tree_code, tree_id),
            ).fetchone()
            if dup:
                errors.append(f"Tree ID '{tree_code}' is already assigned to another tree.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("edit_tree.html", tree=tree)

        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        with get_db() as conn:
            conn.execute(
                """
                UPDATE trees
                SET tree_code = ?, common_name = ?, scientific_name = ?, kannada_name = ?,
                    family_name = ?, species_category = ?, girth_cm = ?, height_m = ?,
                    health_status = ?, latitude = ?, longitude = ?, zone_name = ?,
                    micro_environment = ?, characteristics = ?, ecological_uses = ?,
                    medicinal_uses = ?, environmental_benefits = ?, record_source = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    tree_code, common_name, scientific_name, kannada_name,
                    family_name, species_category, girth_cm, height_m,
                    health_status, latitude, longitude, zone_name,
                    micro_environment, characteristics, ecological_uses,
                    medicinal_uses, environmental_benefits, record_source,
                    now_ts, tree_id,
                ),
            )
            if health_status == LOST_STATUS and tree["health_status"] != LOST_STATUS:
                mark_tree_as_lost(
                    conn, tree_id=tree_id,
                    loss_reason=(request.form.get("loss_reason") or "Other").strip(),
                    loss_date=date.today().isoformat(),
                    air_quality_context=infer_air_quality_from_micro(micro_environment),
                    notes="Status updated via Edit Tree form.",
                    log_inspection=True,
                )

        flash(f"Tree record {tree_code} updated.", "success")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    return render_template("edit_tree.html", tree=tree)


@app.route("/tree/<int:tree_id>/photo", methods=["POST"])
@login_required
def update_tree_photo(tree_id: int) -> Response:
    """Allow authorized Surveyor/Admin users to update a tree's original photograph."""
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

    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    user = get_current_user()
    who = user["username"] if user else "authorized user"

    with get_db() as conn:
        conn.execute(
            "UPDATE trees SET photo_path = ?, updated_at = ? WHERE id = ?",
            (new_path, now_ts, tree_id),
        )
        conn.execute(
            """
            INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tree_id,
                date.today().isoformat(),
                tree["health_status"],
                safe_float(tree["girth_cm"]),
                f"Original tree photograph updated by {who}.",
                new_path,
            ),
        )

    flash("Original tree photograph updated and linked to the health timeline.", "success")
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
# Routes: Smart Tree Profile & QR Landing Page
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
            "SELECT * FROM inspections WHERE tree_id = ? ORDER BY inspection_date ASC, id ASC",
            (tree_id,),
        ).fetchall()
        raw_reports = conn.execute(
            "SELECT * FROM citizen_reports WHERE tree_id = ? ORDER BY reported_at DESC, id DESC",
            (tree_id,),
        ).fetchall()
        linked_zone_row = conn.execute(
            "SELECT * FROM planting_zones WHERE previous_tree_code = ? ORDER BY id DESC LIMIT 1",
            (raw_tree["tree_code"],),
        ).fetchone()

    tree = enrich_tree_row(raw_tree)
    inspections: list[dict[str, Any]] = []
    for row in raw_inspections:
        item = dict(row)
        item["girth_cm"] = safe_float(item.get("girth_cm"))
        item["photo_url"] = resolve_static_media_url(item.get("photo_path"))
        item["has_photo"] = file_exists_in_static(item.get("photo_path"))
        item["notes"] = item.get("notes") or ""
        inspections.append(item)

    inspections_desc = list(reversed(inspections))
    reports = [dict(r) for r in raw_reports]
    linked_zone = dict(linked_zone_row) if linked_zone_row else None
    air_ctx = (
        linked_zone.get("air_quality_context")
        if linked_zone
        else infer_air_quality_from_micro(tree["micro_environment"])
    )
    replacement_rec = recommend_replacement_trees(tree["micro_environment"], air_ctx)
    before_insp = inspections[0] if len(inspections) >= 1 else None
    after_insp = inspections[-1] if len(inspections) >= 2 else before_insp
    girth_delta = (
        round(after_insp["girth_cm"] - before_insp["girth_cm"], 1)
        if (before_insp and after_insp and before_insp["id"] != after_insp["id"])
        else 0.0
    )

    return render_template(
        "tree_profile.html",
        tree=tree,
        inspections=inspections,
        inspections_desc=inspections_desc,
        reports=reports,
        linked_zone=linked_zone,
        replacement_rec=replacement_rec,
        default_air_context=air_ctx,
        before_insp=before_insp,
        after_insp=after_insp,
        girth_delta=girth_delta,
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


@app.route("/tree/<int:tree_id>/inspect", methods=["POST"])
@login_required
def add_inspection(tree_id: int) -> Response:
    with get_db() as conn:
        tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not tree:
            abort(404)

    inspection_date = (request.form.get("inspection_date") or date.today().isoformat()).strip()
    health_status = (request.form.get("health_status") or tree["health_status"]).strip()
    if health_status not in HEALTH_STATUSES:
        health_status = tree["health_status"]
    girth_cm = safe_float(request.form.get("girth_cm"), safe_float(tree["girth_cm"]))
    notes = (request.form.get("notes") or "").strip()

    try:
        photo_path = save_original_photo(request.files.get("photo"), UPLOAD_FOLDER, tree_code=tree["tree_code"])
    except Exception as exc:
        flash(str(exc), "danger")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tree_id, inspection_date, health_status, girth_cm,
                notes or "Routine tree health check logged.",
                photo_path or tree["photo_path"] or "",
            ),
        )
        if photo_path:
            conn.execute(
                "UPDATE trees SET girth_cm = ?, photo_path = ?, health_status = ?, updated_at = ? WHERE id = ?",
                (girth_cm if girth_cm > 0 else tree["girth_cm"], photo_path, health_status, now_ts, tree_id),
            )
        else:
            conn.execute(
                "UPDATE trees SET girth_cm = ?, health_status = ?, updated_at = ? WHERE id = ?",
                (girth_cm if girth_cm > 0 else tree["girth_cm"], health_status, now_ts, tree_id),
            )

        if health_status == LOST_STATUS:
            mark_tree_as_lost(
                conn, tree_id=tree_id,
                loss_reason=(request.form.get("loss_reason") or "Other").strip(),
                loss_date=inspection_date,
                air_quality_context=request.form.get("air_quality_context"),
                notes=notes, photo_path=photo_path or None, log_inspection=False,
            )
            flash("Inspection recorded as lost tree. High-Priority replacement zone auto-pinned!", "warning")
        else:
            flash("New inspection logged and health timeline updated.", "success")

    return redirect(url_for("tree_profile", tree_id=tree_id))


@app.route("/tree/<int:tree_id>/mark-lost", methods=["POST"])
@admin_required
def mark_lost_route(tree_id: int) -> Response:
    loss_reason = (request.form.get("loss_reason") or "Storm Damage").strip()
    loss_date = (request.form.get("loss_date") or date.today().isoformat()).strip()
    air_quality_context = (request.form.get("air_quality_context") or "").strip()
    notes = (request.form.get("notes") or "").strip()

    with get_db() as conn:
        tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not tree:
            abort(404)
        mark_tree_as_lost(
            conn, tree_id=tree_id, loss_reason=loss_reason, loss_date=loss_date,
            air_quality_context=air_quality_context, notes=notes, log_inspection=True,
        )

    flash("Tree preserved as a historical loss record. High-Priority replanting zone created!", "warning")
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

    flash("Thank you for reporting! Maintenance staff can now review this alert in the Planner.", "success")
    return redirect(url_for("tree_profile", tree_id=tree_id))


# ---------------------------------------------------------------------------
# Routes: Maintenance & Environmental Replanting Planner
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
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, id DESC"
        ).fetchall()

    trees = [enrich_tree_row(t) for t in raw_trees]
    attention_trees = sorted(
        [t for t in trees if t["health_status"] in ("Critical / Dry", "Needs Attention")],
        key=lambda t: (0 if t["health_status"] == "Critical / Dry" else 1, t["tree_code"]),
    )
    lost_trees = [t for t in trees if t["is_lost"]]
    reports = [dict(r) for r in raw_reports]
    pending_reports = [r for r in reports if r.get("status") == "Pending"]

    zones = [dict(z) for z in raw_zones]
    for z in zones:
        z["latitude"] = safe_float(z.get("latitude"), MAP_CENTER_LAT)
        z["longitude"] = safe_float(z.get("longitude"), MAP_CENTER_LNG)
        z["rec_detail"] = recommend_replacement_trees(z.get("micro_environment"), z.get("air_quality_context"))

    default_rec = recommend_replacement_trees(MICRO_ENVIRONMENTS[0], AIR_QUALITY_CONTEXTS[0])
    map_context = {
        "trees": [{"id": t["id"], "tree_code": t["tree_code"], "common_name": t["common_name"], "health_status": t["health_status"], "is_lost": t["is_lost"], "latitude": t["latitude"], "longitude": t["longitude"]} for t in trees],
        "zones": [{"id": z["id"], "zone_name": z["zone_name"], "priority": z["priority"], "origin_type": z["origin_type"], "previous_tree_code": z.get("previous_tree_code") or "", "recommended_species": z["recommended_species"], "latitude": z["latitude"], "longitude": z["longitude"]} for z in zones],
        "lostTrees": [{"id": t["id"], "tree_code": t["tree_code"], "common_name": t["common_name"], "zone_name": t["zone_name"], "micro_environment": t["micro_environment"], "latitude": t["latitude"], "longitude": t["longitude"], "loss_reason": t["loss_reason"], "loss_date": t["loss_date"]} for t in lost_trees],
    }

    return render_template(
        "planner.html",
        attention_trees=attention_trees,
        lost_trees=lost_trees,
        reports=reports,
        pending_reports=pending_reports,
        zones=zones,
        default_rec=default_rec,
        map_context=map_context,
    )


@app.route("/api/recommend")
def api_recommend() -> Response:
    return jsonify(recommend_replacement_trees(
        request.args.get("micro_environment", ""),
        request.args.get("air_quality_context", ""),
    ))


@app.route("/planner/zones", methods=["POST"])
@admin_required
def create_planting_zone() -> Response:
    zone_name = (request.form.get("zone_name") or "").strip()
    latitude = safe_float(request.form.get("latitude"), 0.0)
    longitude = safe_float(request.form.get("longitude"), 0.0)
    micro_environment = (request.form.get("micro_environment") or MICRO_ENVIRONMENTS[0]).strip()
    air_quality_context = (request.form.get("air_quality_context") or AIR_QUALITY_CONTEXTS[0]).strip()
    origin_type = (request.form.get("origin_type") or "Barren Gap").strip()
    if origin_type not in ("Barren Gap", "Lost Tree Replacement"):
        origin_type = "Barren Gap"
    previous_tree_code = (request.form.get("previous_tree_code") or "").strip() or None
    priority = (request.form.get("priority") or "Medium").strip()
    if priority not in ("High", "Medium"):
        priority = "Medium"
    notes = (request.form.get("notes") or "").strip()

    if not zone_name:
        flash("Please enter a Zone Name.", "danger")
        return redirect(url_for("planner"))
    if latitude == 0.0 or longitude == 0.0 or not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
        flash("Please pick valid GPS coordinates on the map or choose a lost tree site.", "danger")
        return redirect(url_for("planner"))

    rec = recommend_replacement_trees(micro_environment, air_quality_context)
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO planting_zones (
                zone_name, latitude, longitude, micro_environment, air_quality_context,
                origin_type, previous_tree_code, recommended_species, priority, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                zone_name, latitude, longitude, micro_environment, air_quality_context,
                origin_type, previous_tree_code if origin_type == "Lost Tree Replacement" else None,
                rec["recommended_species_text"], priority, notes,
            ),
        )
    flash(f"Saved '{zone_name}' as a {priority}-priority Plantation Zone.", "success")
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
                log_inspection=True,
            )
            flash("Tree marked 'No More (Removed/Fallen)' and High-Priority replanting zone created!", "warning")
        else:
            conn.execute("UPDATE citizen_reports SET status = 'Resolved' WHERE id = ?", (report_id,))
            flash("Citizen alert marked as resolved.", "success")
    return redirect(url_for("planner"))


# ---------------------------------------------------------------------------
# Routes: Reports & CSV/Excel Exports
# ---------------------------------------------------------------------------


def _query_filtered_trees(
    category: str = "",
    status: str = "",
    zone: str = "",
    source: str = "",
    query_text: str = "",
) -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()

    trees = [enrich_tree_row(r) for r in rows]
    q = query_text.strip().lower()
    result = []
    for t in trees:
        if category and category != "All" and t["species_category"] != category:
            continue
        if status and status != "All" and t["health_status"] != status:
            continue
        if zone and zone != "All" and t["zone_name"] != zone:
            continue
        if source and source != "All" and t["record_source"] != source:
            continue
        if q:
            # Search strictly by Tree Name (common, scientific, Kannada) and Tree ID only.
            hay = " ".join([
                t["tree_code"], t["common_name"], t["scientific_name"], t["kannada_name"],
            ]).lower()
            if q not in hay:
                continue
        result.append(t)
    return result


@app.route("/reports")
def reports() -> str:
    category = (request.args.get("category") or "All").strip()
    status = (request.args.get("status") or "All").strip()
    zone = (request.args.get("zone") or "All").strip()
    source = (request.args.get("source") or "All").strip()
    q = (request.args.get("q") or "").strip()

    with get_db() as conn:
        all_rows = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
        zone_rows = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, id DESC"
        ).fetchall()
        pending_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM citizen_reports WHERE status = 'Pending'"
        ).fetchone()

    all_trees = [enrich_tree_row(r) for r in all_rows]
    filtered_trees = _query_filtered_trees(category, status, zone, source, q)
    lost_trees = [t for t in all_trees if t["is_lost"]]
    planting_zones = [dict(z) for z in zone_rows]
    available_zones = sorted({t["zone_name"] for t in all_trees if t["zone_name"]})
    summary = compute_canopy_summary(all_trees, planting_zones, int(pending_row["cnt"]) if pending_row else 0)

    return render_template(
        "reports.html",
        filtered_trees=filtered_trees,
        lost_trees=lost_trees,
        planting_zones=planting_zones,
        available_zones=available_zones,
        summary=summary,
        filters={"category": category, "status": status, "zone": zone, "source": source, "q": q},
        generated_on=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )


def _csv_response(filename: str, headers: list[str], rows: list[list[Any]]) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows(rows)
    data = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    return Response(
        data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/reports/export/trees.csv")
def export_trees_csv() -> Response:
    trees = _query_filtered_trees(
        (request.args.get("category") or "All").strip(),
        (request.args.get("status") or "All").strip(),
        (request.args.get("zone") or "All").strip(),
        (request.args.get("source") or "All").strip(),
        (request.args.get("q") or "").strip(),
    )
    headers = [
        "Tree Code", "Record Source", "Common Name", "Scientific Name", "Local / Kannada Name",
        "Family", "Species Category", "Health Status", "Zone Name", "Micro-Environment",
        "Girth (cm)", "Height (m)", "DBH (m)", "AGB (kg)", "BGB (kg)", "Total Biomass (kg)",
        "Carbon Stored (kg)", "CO2 Sequestered (kg)", "AI Identified", "AI Confidence (%)",
        "AI Provider", "Loss Reason", "Loss Date", "Latitude", "Longitude",
        "Ecological Uses", "Medicinal Uses", "Environmental Benefits", "Created At", "Updated At",
    ]
    rows = [
        [
            t["tree_code"], t["record_source"], t["common_name"], t["scientific_name"], t["kannada_name"],
            t["family_name"], t["species_category"], t["health_status"], t["zone_name"], t["micro_environment"],
            t["girth_cm"], t["height_m"], t["metrics"]["dbh_m"], t["metrics"]["agb_kg"], t["metrics"]["bgb_kg"],
            t["metrics"]["total_biomass_kg"], t["metrics"]["carbon_stored_kg"], t["metrics"]["co2_sequestered_kg"],
            "Yes" if t["ai_identified"] else "No",
            t["ai_confidence"] if t["ai_confidence"] is not None else "",
            t["ai_provider"], t["loss_reason"], t["loss_date"], t["latitude"], t["longitude"],
            t["ecological_uses"], t["medicinal_uses"], t["environmental_benefits"],
            t.get("created_at") or "", t.get("updated_at") or "",
        ]
        for t in trees
    ]
    return _csv_response("ecocanopy_tree_inventory.csv", headers, rows)


@app.route("/reports/export/lost.csv")
def export_lost_csv() -> Response:
    with get_db() as conn:
        rows_db = conn.execute(
            "SELECT * FROM trees WHERE health_status = ? ORDER BY loss_date DESC, tree_code ASC",
            (LOST_STATUS,),
        ).fetchall()
    lost_trees = [enrich_tree_row(r) for r in rows_db]
    headers = [
        "Tree Code", "Record Source", "Common Name", "Scientific Name", "Local / Kannada Name",
        "Zone Name", "Micro-Environment", "Loss Reason", "Loss Date",
        "Historical CO2 Lost (kg)", "Historical Carbon Lost (kg)", "Latitude", "Longitude",
    ]
    rows = [
        [
            t["tree_code"], t["record_source"], t["common_name"], t["scientific_name"], t["kannada_name"],
            t["zone_name"], t["micro_environment"], t["loss_reason"], t["loss_date"],
            t["metrics"]["co2_sequestered_kg"], t["metrics"]["carbon_stored_kg"], t["latitude"], t["longitude"],
        ]
        for t in lost_trees
    ]
    return _csv_response("ecocanopy_lost_trees_audit.csv", headers, rows)


@app.route("/reports/export/replanting.csv")
def export_replanting_csv() -> Response:
    with get_db() as conn:
        rows_db = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, id DESC"
        ).fetchall()
    headers = [
        "Zone ID", "Zone Name", "Origin Type", "Previous Tree Code", "Priority",
        "Micro-Environment", "Air Quality Context", "Latitude", "Longitude",
        "Recommended Native Species", "Notes",
    ]
    rows = [
        [
            r["id"], r["zone_name"], r["origin_type"], r["previous_tree_code"] or "", r["priority"],
            r["micro_environment"], r["air_quality_context"], r["latitude"], r["longitude"],
            r["recommended_species"], r["notes"] or "",
        ]
        for r in rows_db
    ]
    return _csv_response("ecocanopy_replanting_plan.csv", headers, rows)


init_db()


if __name__ == "__main__":
    init_db()
    debug_mode = os.environ.get("FLASK_DEBUG", "1") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
