"""BMSIT&M Campus Tree Health Inventory & Geotagging System.

Flask + SQLite application with Leaflet.js GIS mapping, QR code generation,
scientific CO2 sequestration calculations, and rule-based Deccan Plateau
replanting recommendations.
"""

from __future__ import annotations

import csv
import io
import math
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterator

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
    url_for,
)
from PIL import Image, ImageDraw, ImageFont
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

# ---------------------------------------------------------------------------
# Configuration & Directory Initialization
# ---------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "trees.db")
STATIC_DIR = os.path.join(BASE_DIR, "static")
UPLOAD_FOLDER = os.path.join(STATIC_DIR, "uploads")
QR_FOLDER = os.path.join(STATIC_DIR, "qrcodes")
PLACEHOLDER_REL = "images/tree-placeholder.svg"

# Ensure required runtime directories always exist.
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(QR_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}
CAMPUS_CENTER_LAT = 13.1339
CAMPUS_CENTER_LNG = 77.5674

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
    "Moderate Campus Air",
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
    "Main Block",
    "Admin Lawn",
    "Hostel Road",
    "Roadside Gate",
    "Library Courtyard",
    "Sports Complex Edge",
    "Low-Lying Retention Basin",
    "Auditorium South Lawn",
    "Parking Bay",
]

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "bmsitm-tree-inventory-2026-secret"
)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB uploads
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["QR_FOLDER"] = QR_FOLDER


# ---------------------------------------------------------------------------
# Database Layer
# ---------------------------------------------------------------------------


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with Row access and automatic commit/close."""
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create all required tables if they do not already exist."""
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(QR_FOLDER, exist_ok=True)

    with get_db() as conn:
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

            CREATE INDEX IF NOT EXISTS idx_trees_status
                ON trees(health_status);
            CREATE INDEX IF NOT EXISTS idx_inspections_tree
                ON inspections(tree_id, inspection_date);
            CREATE INDEX IF NOT EXISTS idx_reports_status
                ON citizen_reports(status);
            CREATE INDEX IF NOT EXISTS idx_zones_prev_code
                ON planting_zones(previous_tree_code);
            """
        )


# ---------------------------------------------------------------------------
# Scientific Calculations & Botanical Recommendation Engine
# ---------------------------------------------------------------------------


def safe_float(value: Any, default: float = 0.0) -> float:
    """Safely parse a float without throwing ValueError or TypeError."""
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
    """Calculate biomass, carbon storage, and CO2 sequestration.

    Formula:
        dbh_m = (girth_cm / 100.0) / 3.14159
        agb = 0.25 * (dbh_m ** 2) * height_m * 600   (kg, wood density 600 kg/m3)
        bgb = 0.26 * agb
        total_biomass = agb + bgb
        carbon_stored = 0.50 * total_biomass
        co2_sequestered_kg = carbon_stored * 3.6663
    """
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
            "for dense, dust-trapping leaf surfaces, particulate capture, and "
            "strong oxygen output along Yelahanka roadside corridors."
        ),
        "species": [
            {
                "common_name": "Peepal",
                "scientific_name": "Ficus religiosa",
                "kannada_name": "Arali",
                "apti_rating": "Very High APTI",
                "benefit": (
                    "Heart-shaped glossy leaves trap fine PM2.5 dust and emit "
                    "sustained oxygen; sacred keystone species for birds."
                ),
            },
            {
                "common_name": "Neem",
                "scientific_name": "Azadirachta indica",
                "kannada_name": "Bevu",
                "apti_rating": "High APTI",
                "benefit": (
                    "Resilient drought-hardy canopy that filters vehicle exhaust, "
                    "offers natural antibacterial properties, and cools pavements."
                ),
            },
            {
                "common_name": "Honge / Indian Beech",
                "scientific_name": "Pongamia pinnata",
                "kannada_name": "Honge",
                "apti_rating": "High APTI",
                "benefit": (
                    "Bengaluru avenue classic with high dust-retention foliage, "
                    "nitrogen-fixing roots, and tolerance to compacted roadside soil."
                ),
            },
            {
                "common_name": "Banyan",
                "scientific_name": "Ficus benghalensis",
                "kannada_name": "Ala",
                "apti_rating": "Very High APTI",
                "benefit": (
                    "Thick leathery leaves trap heavy roadside dust while massive "
                    "oxygen output and aerial roots anchor wide-open spaces."
                ),
            },
        ],
    },
    "heat_island": {
        "label": "Broad-Canopy Shade & Urban Cooling",
        "summary": (
            "Wide-crowned shade and cooling trees ideal for open sunny lawns "
            "and high-UV campus zones to reduce surface heat-island temperatures."
        ),
        "species": [
            {
                "common_name": "Rain Tree",
                "scientific_name": "Samanea saman",
                "kannada_name": "Male Mara",
                "apti_rating": "High Shade Index",
                "benefit": (
                    "Umbrella canopy dramatically lowers afternoon ambient heat "
                    "and provides wide microclimate cooling over lawns and walkways."
                ),
            },
            {
                "common_name": "Tamarind",
                "scientific_name": "Tamarindus indica",
                "kannada_name": "Hunase",
                "apti_rating": "High Drought Tolerance",
                "benefit": (
                    "Dense evergreen foliage resists high UV and Deccan heat, "
                    "supporting long-term carbon sequestration and campus biodiversity."
                ),
            },
            {
                "common_name": "Jamun",
                "scientific_name": "Syzygium cumini",
                "kannada_name": "Nerale",
                "apti_rating": "High Shade & Carbon",
                "benefit": (
                    "Deep cool canopy with fruit-bearing value for campus birds "
                    "and pollinators; strong tolerance to sunny red-soil plots."
                ),
            },
            {
                "common_name": "Butterfly Tree",
                "scientific_name": "Bauhinia purpurea",
                "kannada_name": "Basavanapada",
                "apti_rating": "Moderate-High UV Tolerance",
                "benefit": (
                    "Fast-establishing native flowering tree creating dappled "
                    "shade and attracting bees and butterflies."
                ),
            },
        ],
    },
    "shaded_courtyard": {
        "label": "Medicinal & Flowering Courtyard Natives",
        "summary": (
            "Medium-canopy fragrant and medicinal native species suited to "
            "shaded, moist academic courtyards with filtered sunlight."
        ),
        "species": [
            {
                "common_name": "Sampige / Champaca",
                "scientific_name": "Michelia champaca",
                "kannada_name": "Sampige",
                "apti_rating": "Medium Canopy",
                "benefit": (
                    "Bengaluru heritage tree prized for fragrant blossoms, "
                    "moist-soil adaptability, and serene courtyard cooling."
                ),
            },
            {
                "common_name": "Ashoka",
                "scientific_name": "Saraca asoca",
                "kannada_name": "Ashoka",
                "apti_rating": "Shade Loving",
                "benefit": (
                    "Thrives in filtered shade with bright seasonal blooms and "
                    "high traditional medicinal and biodiversity value."
                ),
            },
            {
                "common_name": "Bakula",
                "scientific_name": "Mimusops elengi",
                "kannada_name": "Pagade",
                "apti_rating": "Evergreen Shade",
                "benefit": (
                    "Compact rounded crown with glossy evergreen leaves, scented "
                    "flowers, and strong suitability for pedestrian courtyards."
                ),
            },
            {
                "common_name": "Indian Gooseberry / Amla",
                "scientific_name": "Phyllanthus emblica",
                "kannada_name": "Nelli",
                "apti_rating": "Medicinal Native",
                "benefit": (
                    "Feathery light-filtering foliage, high medicinal significance, "
                    "and low root invasiveness near courtyard paving."
                ),
            },
        ],
    },
    "waterlogged": {
        "label": "Moisture-Tolerant Riparian Natives",
        "summary": (
            "Flood- and waterlogging-tolerant Deccan riparian species that "
            "stabilize banks, absorb runoff, and prevent root-rot mortality."
        ),
        "species": [
            {
                "common_name": "Arjun",
                "scientific_name": "Terminalia arjuna",
                "kannada_name": "Holematti",
                "apti_rating": "High Water Tolerance",
                "benefit": (
                    "Thrives in seasonal waterlogged soils with deep stabilizing "
                    "buttress roots and renowned medicinal bark properties."
                ),
            },
            {
                "common_name": "Indian Willow",
                "scientific_name": "Salix tetrasperma",
                "kannada_name": "Neeru Hatti",
                "apti_rating": "Riparian Specialist",
                "benefit": (
                    "Rapidly establishes along drainage basins and moist edges, "
                    "filtering stormwater runoff and preventing erosion."
                ),
            },
            {
                "common_name": "Bamboo",
                "scientific_name": "Bambusa bambos",
                "kannada_name": "Bidiru",
                "apti_rating": "Rapid Bio-Filter",
                "benefit": (
                    "Ultra-fast carbon absorption and fibrous root mats that "
                    "soak excess standing water in low-lying campus zones."
                ),
            },
        ],
    },
}


def recommend_replacement_trees(
    micro_environment: str | None,
    air_quality_context: str | None,
) -> dict[str, Any]:
    """Return rule-based native Bengaluru / Deccan Plateau species suggestions."""
    micro = (micro_environment or "").strip()
    air = (air_quality_context or "").strip()

    matched_keys: list[str] = []
    if (
        micro == "High Dust / Roadside Pollution"
        or air == "High PM2.5 / Vehicle Exhaust"
    ):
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
    seen_scientific: set[str] = set()
    matched_labels: list[str] = []
    rationale_parts: list[str] = []

    for key in matched_keys:
        group = RECOMMENDATION_CATALOG[key]
        matched_labels.append(group["label"])
        rationale_parts.append(group["summary"])
        for item in group["species"]:
            if item["scientific_name"] not in seen_scientific:
                seen_scientific.add(item["scientific_name"])
                entry = dict(item)
                entry["category_reason"] = group["label"]
                species_list.append(entry)

    species_summary = ", ".join(
        f"{item['scientific_name']} ({item['common_name']} / {item['kannada_name']})"
        for item in species_list
    )

    return {
        "micro_environment": micro or "Open Sunny Lawn",
        "air_quality_context": air or "Moderate Campus Air",
        "matched_labels": matched_labels,
        "rationale": " ".join(rationale_parts),
        "species": species_list,
        "recommended_species_text": species_summary,
    }


def infer_air_quality_from_micro(micro_environment: str | None) -> str:
    """Infer a sensible default air-quality context from micro-environment."""
    micro = (micro_environment or "").strip()
    if micro == "High Dust / Roadside Pollution":
        return "High PM2.5 / Vehicle Exhaust"
    if micro == "Open Sunny Lawn":
        return "Heat Island / High UV"
    return "Moderate Campus Air"


# ---------------------------------------------------------------------------
# File Upload, QR Generation & Media Helpers
# ---------------------------------------------------------------------------


def allowed_file(filename: str) -> bool:
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def save_uploaded_photo(file_storage: Any) -> str:
    """Save an uploaded photo safely with timestamp prefix, returning static-relative path."""
    if not file_storage or not getattr(file_storage, "filename", ""):
        return ""

    raw_name = file_storage.filename
    if not allowed_file(raw_name):
        raise ValueError(
            "Unsupported image format. Please upload PNG, JPG, JPEG, WEBP, or GIF."
        )

    cleaned = secure_filename(raw_name) or "tree_photo.jpg"
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    unique_suffix = uuid.uuid4().hex[:6]
    filename = f"{timestamp}_{unique_suffix}_{cleaned}"

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    full_path = os.path.join(UPLOAD_FOLDER, filename)
    file_storage.save(full_path)
    return f"uploads/{filename}"


def resolve_static_media_url(rel_path: str | None) -> str:
    """Return URL for a static media path, falling back cleanly if missing."""
    if rel_path:
        normalized = str(rel_path).replace("\\", "/").lstrip("/")
        if ".." not in normalized:
            abs_target = os.path.normpath(os.path.join(STATIC_DIR, normalized))
            if abs_target.startswith(os.path.normpath(STATIC_DIR)) and os.path.isfile(
                abs_target
            ):
                return url_for("static", filename=normalized)
    return url_for("static", filename=PLACEHOLDER_REL)


def file_exists_in_static(rel_path: str | None) -> bool:
    if not rel_path:
        return False
    normalized = str(rel_path).replace("\\", "/").lstrip("/")
    if ".." in normalized:
        return False
    abs_target = os.path.normpath(os.path.join(STATIC_DIR, normalized))
    return abs_target.startswith(os.path.normpath(STATIC_DIR)) and os.path.isfile(
        abs_target
    )


def generate_tree_qr(tree_id: int, tree_code: str, base_url: str | None = None) -> str:
    """Generate a high-contrast QR PNG linking to /tree/<tree_id>."""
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
    img = qr.make_image(fill_color="#1b4332", back_color="white").convert("RGB")
    img.save(full_path)
    return f"qrcodes/{filename}"


def generate_next_tree_code(conn: sqlite3.Connection) -> str:
    """Return the next sequential BMS-TXXX identifier safely."""
    rows = conn.execute("SELECT tree_code FROM trees").fetchall()
    max_num = 0
    for row in rows:
        code = str(row["tree_code"] or "")
        match = re.search(r"(\d+)$", code)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"BMS-T{max_num + 1:03d}"


def mark_tree_as_lost(
    conn: sqlite3.Connection,
    tree_id: int,
    loss_reason: str,
    loss_date: str | None = None,
    air_quality_context: str | None = None,
    notes: str | None = None,
    photo_path: str | None = None,
    log_inspection: bool = True,
) -> dict[str, Any]:
    """Mark a tree as No More and auto-create a High-Priority replanting zone."""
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

    conn.execute(
        """
        UPDATE trees
        SET health_status = ?, loss_reason = ?, loss_date = ?
        WHERE id = ?
        """,
        (LOST_STATUS, clean_reason, clean_date, tree_id),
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
                air_quality_context = ?, recommended_species = ?, priority = 'High',
                notes = ?
            WHERE id = ?
            """,
            (
                tree["zone_name"] or "Campus Loss Site",
                safe_float(tree["latitude"], CAMPUS_CENTER_LAT),
                safe_float(tree["longitude"], CAMPUS_CENTER_LNG),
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
                tree["zone_name"] or "Campus Loss Site",
                safe_float(tree["latitude"], CAMPUS_CENTER_LAT),
                safe_float(tree["longitude"], CAMPUS_CENTER_LNG),
                tree["micro_environment"],
                clean_air,
                tree["tree_code"],
                rec["recommended_species_text"],
                zone_notes,
            ),
        )
        zone_id = int(cursor.lastrowid)

    return {"zone_id": zone_id, "recommendation": rec, "loss_date": clean_date}


def enrich_tree_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """Convert a SQLite row to a template-safe dict with computed metrics."""
    data = dict(row)
    data["girth_cm"] = safe_float(data.get("girth_cm"))
    data["height_m"] = safe_float(data.get("height_m"))
    data["latitude"] = safe_float(data.get("latitude"), CAMPUS_CENTER_LAT)
    data["longitude"] = safe_float(data.get("longitude"), CAMPUS_CENTER_LNG)
    data["common_name"] = data.get("common_name") or "Unnamed Tree"
    data["scientific_name"] = data.get("scientific_name") or "Unidentified"
    data["kannada_name"] = data.get("kannada_name") or ""
    data["zone_name"] = data.get("zone_name") or "General Campus"
    data["ecological_uses"] = data.get("ecological_uses") or ""
    data["loss_reason"] = data.get("loss_reason") or ""
    data["loss_date"] = data.get("loss_date") or ""
    data["is_lost"] = data.get("health_status") == LOST_STATUS
    metrics = calculate_ecosystem_metrics(data["girth_cm"], data["height_m"])
    data["metrics"] = metrics
    data["co2_kg"] = metrics["co2_sequestered_kg"]
    data["photo_url"] = resolve_static_media_url(data.get("photo_path"))
    data["has_photo"] = file_exists_in_static(data.get("photo_path"))
    data["qr_exists"] = file_exists_in_static(data.get("qr_path"))
    data["qr_url"] = (
        url_for("static", filename=str(data["qr_path"]).replace("\\", "/"))
        if data["qr_exists"]
        else ""
    )
    return data


def compute_campus_summary(
    trees: list[dict[str, Any]],
    planting_zones: list[dict[str, Any]],
    pending_reports_count: int = 0,
) -> dict[str, Any]:
    """Compute dashboard KPI totals, charts data, and SDG impact figures."""
    active_trees = [t for t in trees if not t["is_lost"]]
    lost_trees = [t for t in trees if t["is_lost"]]

    healthy_count = sum(1 for t in active_trees if t["health_status"] == "Healthy")
    attention_count = sum(
        1 for t in active_trees if t["health_status"] == "Needs Attention"
    )
    critical_count = sum(
        1 for t in active_trees if t["health_status"] == "Critical / Dry"
    )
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

    native_count = species_counts.get("Native", 0) + species_counts.get("Medicinal", 0)
    native_pct = round((native_count / active_total) * 100.0, 1) if active_total else 0.0

    high_priority_zones = sum(1 for z in planting_zones if z.get("priority") == "High")

    return {
        "total_records": len(trees),
        "active_trees": active_total,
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
        "native_pct": native_pct,
        "health_chart": {
            "labels": ["Healthy", "Needs Attention", "Critical / Dry", "No More (Lost)"],
            "values": [healthy_count, attention_count, critical_count, lost_count],
        },
        "car_km_equivalent": round(active_co2_kg / 0.192, 0) if active_co2_kg else 0,
    }


# ---------------------------------------------------------------------------
# Sample Illustration Generator (Offline-Safe Realistic Mock Photos)
# ---------------------------------------------------------------------------


def _create_sample_snapshot_png(
    filename: str,
    title: str,
    subtitle: str,
    status: str,
    snapshot_label: str,
    canopy_scale: float = 1.0,
) -> str:
    """Create a crisp botanical illustration PNG for sample Before/After comparison."""
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    full_path = os.path.join(UPLOAD_FOLDER, filename)
    if os.path.isfile(full_path):
        return f"uploads/{filename}"

    width, height = 640, 420
    palettes = {
        "Healthy": {
            "sky_top": (214, 240, 224),
            "sky_bot": (239, 248, 242),
            "ground": (116, 198, 157),
            "hill": (149, 213, 178),
            "leaf_dark": (27, 67, 50),
            "leaf_mid": (45, 106, 79),
            "leaf_light": (82, 183, 136),
            "badge": (27, 67, 50),
        },
        "Needs Attention": {
            "sky_top": (254, 243, 199),
            "sky_bot": (255, 251, 235),
            "ground": (196, 181, 120),
            "hill": (219, 207, 150),
            "leaf_dark": (146, 64, 14),
            "leaf_mid": (180, 83, 9),
            "leaf_light": (217, 119, 6),
            "badge": (180, 83, 9),
        },
        "Critical / Dry": {
            "sky_top": (254, 226, 226),
            "sky_bot": (255, 241, 242),
            "ground": (196, 155, 120),
            "hill": (216, 184, 150),
            "leaf_dark": (127, 29, 29),
            "leaf_mid": (153, 27, 27),
            "leaf_light": (194, 65, 12),
            "badge": (153, 27, 27),
        },
        LOST_STATUS: {
            "sky_top": (229, 231, 235),
            "sky_bot": (243, 244, 246),
            "ground": (156, 163, 175),
            "hill": (186, 191, 198),
            "leaf_dark": (55, 65, 81),
            "leaf_mid": (75, 85, 99),
            "leaf_light": (107, 114, 128),
            "badge": (31, 41, 55),
        },
    }
    p = palettes.get(status, palettes["Healthy"])

    img = Image.new("RGB", (width, height), p["sky_bot"])
    draw = ImageDraw.Draw(img)

    # Vertical sky gradient
    for y in range(320):
        t = y / 320.0
        r = int(p["sky_top"][0] * (1 - t) + p["sky_bot"][0] * t)
        g = int(p["sky_top"][1] * (1 - t) + p["sky_bot"][1] * t)
        b = int(p["sky_top"][2] * (1 - t) + p["sky_bot"][2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # Sun / cloud accent
    if status != LOST_STATUS:
        draw.ellipse((496, 36, 580, 120), fill=(255, 247, 204))

    # Campus ground hills
    draw.ellipse((-80, 276, 440, 440), fill=p["hill"])
    draw.ellipse((240, 268, 760, 450), fill=p["ground"])
    draw.rectangle((0, 326, width, height), fill=p["ground"])

    cx = 320
    if status == LOST_STATUS:
        # Fallen trunk / stump illustration for historical loss record
        draw.rectangle((245, 274, 290, 338), fill=(92, 61, 36))
        draw.ellipse((245, 266, 290, 286), fill=(196, 155, 114))
        draw.polygon(
            [(298, 306), (488, 286), (496, 316), (304, 334)],
            fill=(107, 72, 42),
        )
        draw.line([(468, 290), (506, 264)], fill=(92, 61, 36), width=8)
        draw.line([(450, 312), (498, 326)], fill=(92, 61, 36), width=6)
        # Subtle cross marker badge on ground
        draw.ellipse((502, 232, 548, 278), fill=(31, 41, 55))
        draw.line([(514, 244), (536, 266)], fill=(255, 255, 255), width=4)
        draw.line([(536, 244), (514, 266)], fill=(255, 255, 255), width=4)
    else:
        # Living tree trunk and layered canopy
        trunk_w = int(26 * canopy_scale)
        draw.rectangle((cx - trunk_w // 2, 224, cx + trunk_w // 2, 336), fill=(101, 67, 33))
        draw.line([(cx - 4, 250), (cx - 44, 212)], fill=(101, 67, 33), width=8)
        draw.line([(cx + 4, 256), (cx + 48, 216)], fill=(101, 67, 33), width=8)

        rx = int(112 * canopy_scale)
        ry = int(76 * canopy_scale)
        draw.ellipse((cx - rx, 178 - ry, cx + rx, 178 + ry), fill=p["leaf_dark"])
        draw.ellipse(
            (cx - int(rx * 1.08), 184 - int(ry * 0.65), cx - int(rx * 0.08), 184 + int(ry * 0.65)),
            fill=p["leaf_mid"],
        )
        draw.ellipse(
            (cx + int(rx * 0.06), 188 - int(ry * 0.6), cx + int(rx * 1.06), 188 + int(ry * 0.6)),
            fill=p["leaf_mid"],
        )
        draw.ellipse(
            (cx - int(rx * 0.62), 144 - int(ry * 0.68), cx + int(rx * 0.62), 144 + int(ry * 0.6)),
            fill=p["leaf_light"],
        )

    # Bottom caption strip
    draw.rectangle((0, 344, width, height), fill=(20, 36, 29))
    font_lg = ImageFont.load_default()
    font_sm = ImageFont.load_default()
    try:
        font_lg = ImageFont.truetype("arial.ttf", 20)
        font_sm = ImageFont.truetype("arial.ttf", 14)
    except OSError:
        pass

    draw.text((22, 355), title, fill=(255, 255, 255), font=font_lg)
    draw.text((22, 384), subtitle, fill=(209, 250, 229), font=font_sm)

    # Top-left snapshot tag
    draw.rounded_rectangle((18, 18, 258, 52), radius=10, fill=p["badge"])
    draw.text((30, 27), snapshot_label, fill=(255, 255, 255), font=font_sm)

    img.save(full_path, format="PNG")
    return f"uploads/{filename}"


# ---------------------------------------------------------------------------
# Template Context & Filters
# ---------------------------------------------------------------------------


@app.template_filter("num")
def format_num(value: Any, decimals: int = 2) -> str:
    """Safely format numeric values in Jinja2 templates."""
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
    except sqlite3.Error:
        pending_reports = 0

    return {
        "APP_TITLE": "BMSIT&M Campus Tree Health Inventory & Geotagging System",
        "CAMPUS_CENTER_LAT": CAMPUS_CENTER_LAT,
        "CAMPUS_CENTER_LNG": CAMPUS_CENTER_LNG,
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
            message="The requested campus tree record or page could not be found.",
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
            message="Please upload an image smaller than 10 MB.",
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
# Routes: Dashboard & Sample Data Seeder
# ---------------------------------------------------------------------------


@app.route("/")
def dashboard() -> str:
    with get_db() as conn:
        raw_trees = conn.execute(
            "SELECT * FROM trees ORDER BY tree_code ASC"
        ).fetchall()
        raw_zones = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, id DESC"
        ).fetchall()
        pending_reports_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM citizen_reports WHERE status = 'Pending'"
        ).fetchone()

    trees = [enrich_tree_row(r) for r in raw_trees]
    zones = [dict(z) for z in raw_zones]
    for z in zones:
        z["latitude"] = safe_float(z.get("latitude"), CAMPUS_CENTER_LAT)
        z["longitude"] = safe_float(z.get("longitude"), CAMPUS_CENTER_LNG)
        z["rec_detail"] = recommend_replacement_trees(
            z.get("micro_environment"), z.get("air_quality_context")
        )

    pending_reports_count = int(pending_reports_row["cnt"]) if pending_reports_row else 0
    summary = compute_campus_summary(trees, zones, pending_reports_count)

    map_trees = [
        {
            "id": t["id"],
            "tree_code": t["tree_code"],
            "common_name": t["common_name"],
            "scientific_name": t["scientific_name"],
            "kannada_name": t["kannada_name"],
            "species_category": t["species_category"],
            "health_status": t["health_status"],
            "is_lost": t["is_lost"],
            "loss_reason": t["loss_reason"],
            "loss_date": t["loss_date"],
            "zone_name": t["zone_name"],
            "micro_environment": t["micro_environment"],
            "girth_cm": t["girth_cm"],
            "height_m": t["height_m"],
            "co2_kg": t["metrics"]["co2_sequestered_kg"],
            "latitude": t["latitude"],
            "longitude": t["longitude"],
            "photo_url": t["photo_url"],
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
        map_trees=map_trees,
        map_zones=map_zones,
    )


@app.route("/load-sample-data", methods=["POST"])
def load_sample_data() -> Response:
    """Populate 8 realistic BMSIT&M Yelahanka trees, inspections, alerts, and zones."""
    base_url = request.host_url.rstrip("/")
    sample_trees = [
        {
            "tree_code": "BMS-T001",
            "common_name": "Peepal / Sacred Fig",
            "scientific_name": "Ficus religiosa",
            "kannada_name": "ಅರಳಿ ಮರ (Arali Mara)",
            "species_category": "Native",
            "girth_cm": 215.0,
            "height_m": 16.5,
            "health_status": "Healthy",
            "loss_reason": None,
            "loss_date": None,
            "latitude": 13.13455,
            "longitude": 77.56805,
            "zone_name": "Roadside Gate",
            "micro_environment": "High Dust / Roadside Pollution",
            "ecological_uses": (
                "Keystone biodiversity tree; high PM2.5 dust capture along "
                "Doddaballapur Main Road; sustained oxygen release."
            ),
            "inspections": [
                ("2025-11-12", "Healthy", 209.0, "Baseline monsoon audit. Strong aerial canopy near main entrance gate.", 0.90),
                ("2026-08-22", "Healthy", 215.0, "Thriving foliage despite roadside traffic dust; trunk collar clear.", 1.00),
            ],
        },
        {
            "tree_code": "BMS-T002",
            "common_name": "Neem",
            "scientific_name": "Azadirachta indica",
            "kannada_name": "ಬೇವಿನ ಮರ (Bevina Mara)",
            "species_category": "Medicinal",
            "girth_cm": 148.0,
            "height_m": 12.2,
            "health_status": "Healthy",
            "loss_reason": None,
            "loss_date": None,
            "latitude": 13.13412,
            "longitude": 77.56758,
            "zone_name": "Main Block",
            "micro_environment": "High Dust / Roadside Pollution",
            "ecological_uses": (
                "Medicinal antibacterial foliage; natural air purifier and "
                "shade buffer beside Main Academic Block corridor."
            ),
            "inspections": [
                ("2025-10-05", "Healthy", 144.0, "Balanced branching and vigorous post-monsoon flush.", 0.88),
                ("2026-09-14", "Healthy", 148.0, "No pest damage detected; good leaf density.", 0.96),
            ],
        },
        {
            "tree_code": "BMS-T003",
            "common_name": "Rain Tree",
            "scientific_name": "Samanea saman",
            "kannada_name": "ಮಳೆ ಮರ (Male Mara)",
            "species_category": "Exotic",
            "girth_cm": 280.0,
            "height_m": 18.0,
            "health_status": "Healthy",
            "loss_reason": None,
            "loss_date": None,
            "latitude": 13.13372,
            "longitude": 77.56724,
            "zone_name": "Admin Lawn",
            "micro_environment": "Open Sunny Lawn",
            "ecological_uses": (
                "Massive umbrella shade reduces heat-island temperatures across "
                "the central lawn; major campus carbon sink."
            ),
            "inspections": [
                ("2025-09-20", "Healthy", 274.0, "Broad crown providing full lawn shade; minor deadwood pruned.", 0.95),
                ("2026-10-02", "Healthy", 280.0, "Robust girth gain; seating area well shaded.", 1.05),
            ],
        },
        {
            "tree_code": "BMS-T004",
            "common_name": "Honge / Indian Beech",
            "scientific_name": "Pongamia pinnata",
            "kannada_name": "ಹೊಂಗೆ ಮರ (Honge Mara)",
            "species_category": "Native",
            "girth_cm": 112.0,
            "height_m": 9.8,
            "health_status": "Needs Attention",
            "loss_reason": None,
            "loss_date": None,
            "latitude": 13.13322,
            "longitude": 77.56684,
            "zone_name": "Hostel Road",
            "micro_environment": "High Dust / Roadside Pollution",
            "ecological_uses": (
                "Nitrogen-fixing native avenue tree; biofuel seed potential and "
                "dust-tolerant glossy leaves."
            ),
            "inspections": [
                ("2025-12-10", "Healthy", 109.0, "Young avenue specimen healthy along hostel walkway.", 0.85),
                ("2026-11-04", "Needs Attention", 112.0, "Lower bark scuffing and moderate dust coating on lower canopy; recommend mulching.", 0.82),
            ],
        },
        {
            "tree_code": "BMS-T005",
            "common_name": "Sampige / Champaca",
            "scientific_name": "Michelia champaca",
            "kannada_name": "ಸಂಪಿಗೆ ಮರ (Sampige Mara)",
            "species_category": "Ornamental",
            "girth_cm": 86.0,
            "height_m": 8.5,
            "health_status": "Healthy",
            "loss_reason": None,
            "loss_date": None,
            "latitude": 13.13428,
            "longitude": 77.56692,
            "zone_name": "Library Courtyard",
            "micro_environment": "Shaded / Moist Courtyard",
            "ecological_uses": (
                "Fragrant heritage flowering tree; attracts pollinators and "
                "enhances microclimate humidity in courtyard."
            ),
            "inspections": [
                ("2026-01-18", "Healthy", 83.0, "Moist loam bed maintained; budding nicely.", 0.84),
                ("2026-10-19", "Healthy", 86.0, "Full aromatic bloom observed around reading benches.", 0.92),
            ],
        },
        {
            "tree_code": "BMS-T006",
            "common_name": "Jamun / Black Plum",
            "scientific_name": "Syzygium cumini",
            "kannada_name": "ನೇರಳೆ ಮರ (Nerale Mara)",
            "species_category": "Native",
            "girth_cm": 164.0,
            "height_m": 13.4,
            "health_status": "Critical / Dry",
            "loss_reason": None,
            "loss_date": None,
            "latitude": 13.13310,
            "longitude": 77.56792,
            "zone_name": "Sports Complex Edge",
            "micro_environment": "Open Sunny Lawn",
            "ecological_uses": (
                "Fruit source for urban birds; deep-root shade tree with "
                "traditional medicinal bark and seeds."
            ),
            "inspections": [
                ("2025-11-28", "Needs Attention", 163.0, "Early tip dieback and compacted soil around exposed roots.", 0.86),
                ("2026-11-20", "Critical / Dry", 164.0, "Severe leaf wilting and dry outer twigs; urgent deep watering & aeration required.", 0.78),
            ],
        },
        {
            "tree_code": "BMS-T007",
            "common_name": "Arjun Tree",
            "scientific_name": "Terminalia arjuna",
            "kannada_name": "ಹೊಳೆಮತ್ತಿ (Holematti)",
            "species_category": "Medicinal",
            "girth_cm": 135.0,
            "height_m": 11.6,
            "health_status": "Needs Attention",
            "loss_reason": None,
            "loss_date": None,
            "latitude": 13.13282,
            "longitude": 77.56738,
            "zone_name": "Low-Lying Retention Basin",
            "micro_environment": "Waterlogged / Low-Lying",
            "ecological_uses": (
                "Cardio-protective medicinal bark; stabilizes low-lying banks "
                "and tolerates seasonal stormwater pooling."
            ),
            "inspections": [
                ("2026-02-07", "Healthy", 132.0, "Well-adapted to damp soil along storm basin edge.", 0.90),
                ("2026-11-11", "Needs Attention", 135.0, "Post-rain standing water prolonged; monitor root collar for fungal spots.", 0.84),
            ],
        },
        {
            "tree_code": "BMS-T008",
            "common_name": "Gulmohar",
            "scientific_name": "Delonix regia",
            "kannada_name": "ಕೃಷ್ಣಚೂಡಾ (Krishnachuda)",
            "species_category": "Ornamental",
            "girth_cm": 190.0,
            "height_m": 13.0,
            "health_status": LOST_STATUS,
            "loss_reason": "Storm Damage",
            "loss_date": "2026-09-18",
            "latitude": 13.13352,
            "longitude": 77.56642,
            "zone_name": "Hostel Road",
            "micro_environment": "High Dust / Roadside Pollution",
            "ecological_uses": (
                "Former flowering avenue canopy providing seasonal shade along "
                "the hostel approach road (historical loss record)."
            ),
            "inspections": [
                ("2025-08-15", "Needs Attention", 189.0, "Moderate leaning noted during monsoon wind survey; recommended cabling.", 0.88),
                ("2026-09-18", LOST_STATUS, 190.0, "Uprooted during heavy September squall. Stump cleared safely; high-priority native replacement triggered.", 0.80),
            ],
        },
    ]

    inserted_count = 0
    created_ids: dict[str, int] = {}

    with get_db() as conn:
        for item in sample_trees:
            existing = conn.execute(
                "SELECT id FROM trees WHERE tree_code = ?", (item["tree_code"],)
            ).fetchone()
            if existing:
                created_ids[item["tree_code"]] = int(existing["id"])
                continue

            insp_paths: list[tuple[tuple[Any, ...], str]] = []
            for idx, insp in enumerate(item["inspections"]):
                i_date, i_status, i_girth, i_notes, scale = insp
                snap_name = f"sample_{item['tree_code'].lower()}_{idx + 1}.png"
                snap_label = "BEFORE" if idx == 0 else "AFTER"
                if i_status == LOST_STATUS:
                    snap_label = "AFTER (LOST)"
                rel_img = _create_sample_snapshot_png(
                    snap_name,
                    title=f"{item['tree_code']} - {item['common_name']}",
                    subtitle=f"{i_date}  |  {i_status}  |  Girth {i_girth:.0f} cm",
                    status=i_status,
                    snapshot_label=f"{snap_label} • {i_date}",
                    canopy_scale=scale,
                )
                insp_paths.append((insp, rel_img))

            latest_photo = insp_paths[-1][1] if insp_paths else ""
            cursor = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, girth_cm, height_m, health_status,
                    loss_reason, loss_date, latitude, longitude, zone_name,
                    micro_environment, ecological_uses, photo_path, qr_path, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["tree_code"],
                    item["common_name"],
                    item["scientific_name"],
                    item["kannada_name"],
                    item["species_category"],
                    item["girth_cm"],
                    item["height_m"],
                    item["health_status"],
                    item["loss_reason"],
                    item["loss_date"],
                    item["latitude"],
                    item["longitude"],
                    item["zone_name"],
                    item["micro_environment"],
                    item["ecological_uses"],
                    latest_photo,
                    "",
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                ),
            )
            tree_id = int(cursor.lastrowid)
            created_ids[item["tree_code"]] = tree_id
            inserted_count += 1

            qr_path = generate_tree_qr(tree_id, item["tree_code"], base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_path, tree_id))

            for insp, rel_img in insp_paths:
                i_date, i_status, i_girth, i_notes, _scale = insp
                conn.execute(
                    """
                    INSERT INTO inspections (
                        tree_id, inspection_date, health_status, girth_cm, notes, photo_path
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (tree_id, i_date, i_status, i_girth, i_notes, rel_img),
                )

            if item["health_status"] == LOST_STATUS:
                mark_tree_as_lost(
                    conn,
                    tree_id=tree_id,
                    loss_reason=item["loss_reason"] or "Storm Damage",
                    loss_date=item["loss_date"] or "2026-09-18",
                    air_quality_context="High PM2.5 / Vehicle Exhaust",
                    notes="Auto-linked during BMSIT&M baseline audit.",
                    log_inspection=False,
                )

        # Add 2 realistic Barren Gap planting zones if none with those names exist
        barren_gaps = [
            {
                "zone_name": "Main Gate West Median",
                "latitude": 13.13482,
                "longitude": 77.56752,
                "micro_environment": "High Dust / Roadside Pollution",
                "air_quality_context": "High PM2.5 / Vehicle Exhaust",
                "priority": "High",
                "notes": "Open roadside stretch facing Doddaballapur Road bus bay exhaust.",
            },
            {
                "zone_name": "Auditorium South Lawn",
                "latitude": 13.13338,
                "longitude": 77.56822,
                "micro_environment": "Open Sunny Lawn",
                "air_quality_context": "Heat Island / High UV",
                "priority": "Medium",
                "notes": "Exposed concrete edge with afternoon glare; needs broad shade canopy.",
            },
        ]
        for gap in barren_gaps:
            exists = conn.execute(
                "SELECT id FROM planting_zones WHERE zone_name = ? AND origin_type = 'Barren Gap'",
                (gap["zone_name"],),
            ).fetchone()
            if not exists:
                rec = recommend_replacement_trees(
                    gap["micro_environment"], gap["air_quality_context"]
                )
                conn.execute(
                    """
                    INSERT INTO planting_zones (
                        zone_name, latitude, longitude, micro_environment,
                        air_quality_context, origin_type, previous_tree_code,
                        recommended_species, priority, notes
                    )
                    VALUES (?, ?, ?, ?, ?, 'Barren Gap', NULL, ?, ?, ?)
                    """,
                    (
                        gap["zone_name"],
                        gap["latitude"],
                        gap["longitude"],
                        gap["micro_environment"],
                        gap["air_quality_context"],
                        rec["recommended_species_text"],
                        gap["priority"],
                        gap["notes"],
                    ),
                )

        # Add 2 sample pending citizen reports (only if those trees exist and have no reports)
        sample_reports = [
            (
                "BMS-T006",
                "Dry/Wilting",
                "Outer leaves near the sports court look curled and brittle after dry afternoon heat.",
                "2026-12-18 14:25",
            ),
            (
                "BMS-T004",
                "Physical Damage",
                "Small bark scrape spotted on lower trunk facing Hostel Road parking strip.",
                "2026-12-22 09:40",
            ),
        ]
        for code, issue, desc, r_at in sample_reports:
            tid = created_ids.get(code)
            if not tid:
                continue
            existing_rep = conn.execute(
                "SELECT id FROM citizen_reports WHERE tree_id = ? AND issue_type = ?",
                (tid, issue),
            ).fetchone()
            if not existing_rep:
                conn.execute(
                    """
                    INSERT INTO citizen_reports (tree_id, issue_type, description, reported_at, status)
                    VALUES (?, ?, ?, ?, 'Pending')
                    """,
                    (tid, issue, desc, r_at),
                )

    if inserted_count > 0:
        flash(
            f"Loaded {inserted_count} BMSIT&M campus sample trees (including 1 historical loss site with auto-planned replanting), inspection timelines, citizen alerts, and planting zones.",
            "success",
        )
    else:
        flash(
            "Sample BMSIT&M campus dataset is already loaded. No duplicate trees were added.",
            "info",
        )
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------------------
# Routes: Add Tree / Field Data Entry
# ---------------------------------------------------------------------------


@app.route("/add", methods=["GET", "POST"])
def add_tree() -> str | Response:
    with get_db() as conn:
        next_code = generate_next_tree_code(conn)

    if request.method == "POST":
        common_name = (request.form.get("common_name") or "").strip()
        scientific_name = (request.form.get("scientific_name") or "").strip()
        kannada_name = (request.form.get("kannada_name") or "").strip()
        species_category = (request.form.get("species_category") or "Native").strip()
        if species_category not in SPECIES_CATEGORIES:
            species_category = "Native"

        girth_cm = safe_float(request.form.get("girth_cm"), 0.0)
        height_m = safe_float(request.form.get("height_m"), 0.0)
        health_status = (request.form.get("health_status") or "Healthy").strip()
        if health_status not in HEALTH_STATUSES:
            health_status = "Healthy"

        latitude = safe_float(request.form.get("latitude"), CAMPUS_CENTER_LAT)
        longitude = safe_float(request.form.get("longitude"), CAMPUS_CENTER_LNG)
        zone_name = (request.form.get("zone_name") or "General Campus").strip()
        micro_environment = (
            request.form.get("micro_environment") or MICRO_ENVIRONMENTS[1]
        ).strip()
        if micro_environment not in MICRO_ENVIRONMENTS:
            micro_environment = MICRO_ENVIRONMENTS[1]

        ecological_uses = (request.form.get("ecological_uses") or "").strip()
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
            errors.append("Girth (cm) must be greater than 0.")
        if height_m <= 0:
            errors.append("Height (m) must be greater than 0.")
        if not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0):
            errors.append("Please select valid GPS coordinates.")

        photo_path = ""
        if not errors:
            try:
                photo_path = save_uploaded_photo(request.files.get("photo"))
            except ValueError as exc:
                errors.append(str(exc))

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template(
                "add_tree.html",
                next_code=next_code,
                form_data=request.form,
            )

        base_url = request.host_url.rstrip("/")
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M")

        with get_db() as conn:
            tree_code = generate_next_tree_code(conn)
            cursor = conn.execute(
                """
                INSERT INTO trees (
                    tree_code, common_name, scientific_name, kannada_name,
                    species_category, girth_cm, height_m, health_status,
                    loss_reason, loss_date, latitude, longitude, zone_name,
                    micro_environment, ecological_uses, photo_path, qr_path, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tree_code,
                    common_name,
                    scientific_name,
                    kannada_name,
                    species_category,
                    girth_cm,
                    height_m,
                    health_status,
                    loss_reason if health_status == LOST_STATUS else None,
                    (loss_date or date.today().isoformat())
                    if health_status == LOST_STATUS
                    else None,
                    latitude,
                    longitude,
                    zone_name,
                    micro_environment,
                    ecological_uses,
                    photo_path,
                    "",
                    created_at,
                ),
            )
            tree_id = int(cursor.lastrowid)
            qr_path = generate_tree_qr(tree_id, tree_code, base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (qr_path, tree_id))

            conn.execute(
                """
                INSERT INTO inspections (
                    tree_id, inspection_date, health_status, girth_cm, notes, photo_path
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    tree_id,
                    loss_date if (health_status == LOST_STATUS and loss_date) else date.today().isoformat(),
                    health_status,
                    girth_cm,
                    "Initial field registration entry logged via BMSIT&M Geotagging portal.",
                    photo_path,
                ),
            )

            if health_status == LOST_STATUS:
                mark_tree_as_lost(
                    conn,
                    tree_id=tree_id,
                    loss_reason=loss_reason or "Other",
                    loss_date=loss_date or date.today().isoformat(),
                    air_quality_context=air_quality_context,
                    notes="Logged directly as lost historical record during data entry.",
                    log_inspection=False,
                )

        flash(
            f"Tree {tree_code} ({common_name}) saved with QR code and ecosystem metrics!",
            "success",
        )
        return redirect(url_for("tree_profile", tree_id=tree_id))

    return render_template("add_tree.html", next_code=next_code, form_data={})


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

        # Self-heal QR code file if it is missing on disk.
        if not file_exists_in_static(raw_tree["qr_path"]):
            new_qr = generate_tree_qr(tree_id, raw_tree["tree_code"], base_url=base_url)
            conn.execute("UPDATE trees SET qr_path = ? WHERE id = ?", (new_qr, tree_id))
            raw_tree = conn.execute("SELECT * FROM trees WHERE id = ?", (tree_id,)).fetchone()

        raw_inspections = conn.execute(
            """
            SELECT * FROM inspections
            WHERE tree_id = ?
            ORDER BY inspection_date ASC, id ASC
            """,
            (tree_id,),
        ).fetchall()

        raw_reports = conn.execute(
            """
            SELECT * FROM citizen_reports
            WHERE tree_id = ?
            ORDER BY reported_at DESC, id DESC
            """,
            (tree_id,),
        ).fetchall()

        linked_zone_row = conn.execute(
            """
            SELECT * FROM planting_zones
            WHERE previous_tree_code = ?
            ORDER BY id DESC LIMIT 1
            """,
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
    """Dedicated print-ready QR plaque view for laminating and mounting on trees."""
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
        photo_path = save_uploaded_photo(request.files.get("photo"))
    except ValueError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO inspections (tree_id, inspection_date, health_status, girth_cm, notes, photo_path)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tree_id,
                inspection_date,
                health_status,
                girth_cm,
                notes or "Routine campus health check logged.",
                photo_path or tree["photo_path"] or "",
            ),
        )

        # Keep tree's current photo and measurements in sync
        if photo_path:
            conn.execute(
                "UPDATE trees SET girth_cm = ?, photo_path = ?, health_status = ? WHERE id = ?",
                (girth_cm if girth_cm > 0 else tree["girth_cm"], photo_path, health_status, tree_id),
            )
        else:
            conn.execute(
                "UPDATE trees SET girth_cm = ?, health_status = ? WHERE id = ?",
                (girth_cm if girth_cm > 0 else tree["girth_cm"], health_status, tree_id),
            )

        if health_status == LOST_STATUS:
            mark_tree_as_lost(
                conn,
                tree_id=tree_id,
                loss_reason=(request.form.get("loss_reason") or "Other").strip(),
                loss_date=inspection_date,
                air_quality_context=request.form.get("air_quality_context"),
                notes=notes,
                photo_path=photo_path or None,
                log_inspection=False,
            )
            flash(
                "Inspection recorded as lost tree. A High-Priority replacement zone has been auto-pinned on the campus map.",
                "warning",
            )
        else:
            flash("New inspection logged and health timeline updated.", "success")

    return redirect(url_for("tree_profile", tree_id=tree_id))


@app.route("/tree/<int:tree_id>/mark-lost", methods=["POST"])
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
            conn,
            tree_id=tree_id,
            loss_reason=loss_reason,
            loss_date=loss_date,
            air_quality_context=air_quality_context,
            notes=notes,
            log_inspection=True,
        )

    flash(
        "Tree preserved as a historical loss record. High-Priority replanting zone created with native Bengaluru species recommendations!",
        "warning",
    )
    return redirect(url_for("tree_profile", tree_id=tree_id))


@app.route("/tree/<int:tree_id>/report", methods=["POST"])
def submit_citizen_report(tree_id: int) -> Response:
    with get_db() as conn:
        tree = conn.execute("SELECT id, tree_code FROM trees WHERE id = ?", (tree_id,)).fetchone()
        if not tree:
            abort(404)

    issue_type = (request.form.get("issue_type") or "Other").strip()
    if issue_type not in ISSUE_TYPES:
        issue_type = "Other"
    description = (request.form.get("description") or "").strip()

    if not description:
        flash("Please briefly describe what you observed so campus staff can act quickly.", "danger")
        return redirect(url_for("tree_profile", tree_id=tree_id))

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO citizen_reports (tree_id, issue_type, description, reported_at, status)
            VALUES (?, ?, ?, ?, 'Pending')
            """,
            (tree_id, issue_type, description, datetime.now().strftime("%Y-%m-%d %H:%M")),
        )

    flash(
        "Thank you for reporting! Campus sustainability staff can now review this alert in the Maintenance Planner.",
        "success",
    )
    return redirect(url_for("tree_profile", tree_id=tree_id))


# ---------------------------------------------------------------------------
# Routes: Maintenance & Environmental Replanting Planner
# ---------------------------------------------------------------------------


@app.route("/planner")
def planner() -> str:
    with get_db() as conn:
        raw_trees = conn.execute(
            "SELECT * FROM trees ORDER BY tree_code ASC"
        ).fetchall()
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
            """
            SELECT * FROM planting_zones
            ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, id DESC
            """
        ).fetchall()

    trees = [enrich_tree_row(t) for t in raw_trees]
    attention_trees = [
        t for t in trees if t["health_status"] in ("Critical / Dry", "Needs Attention")
    ]
    attention_trees.sort(
        key=lambda t: (0 if t["health_status"] == "Critical / Dry" else 1, t["tree_code"])
    )
    lost_trees = [t for t in trees if t["is_lost"]]
    reports = [dict(r) for r in raw_reports]
    pending_reports = [r for r in reports if r.get("status") == "Pending"]

    zones = [dict(z) for z in raw_zones]
    for z in zones:
        z["latitude"] = safe_float(z.get("latitude"), CAMPUS_CENTER_LAT)
        z["longitude"] = safe_float(z.get("longitude"), CAMPUS_CENTER_LNG)
        z["rec_detail"] = recommend_replacement_trees(
            z.get("micro_environment"), z.get("air_quality_context")
        )

    default_rec = recommend_replacement_trees(
        MICRO_ENVIRONMENTS[0], AIR_QUALITY_CONTEXTS[0]
    )

    lost_trees_json = [
        {
            "id": t["id"],
            "tree_code": t["tree_code"],
            "common_name": t["common_name"],
            "zone_name": t["zone_name"],
            "micro_environment": t["micro_environment"],
            "latitude": t["latitude"],
            "longitude": t["longitude"],
            "loss_reason": t["loss_reason"],
            "loss_date": t["loss_date"],
        }
        for t in lost_trees
    ]

    map_context = {
        "trees": [
            {
                "id": t["id"],
                "tree_code": t["tree_code"],
                "common_name": t["common_name"],
                "health_status": t["health_status"],
                "is_lost": t["is_lost"],
                "latitude": t["latitude"],
                "longitude": t["longitude"],
            }
            for t in trees
        ],
        "zones": [
            {
                "id": z["id"],
                "zone_name": z["zone_name"],
                "priority": z["priority"],
                "origin_type": z["origin_type"],
                "previous_tree_code": z.get("previous_tree_code") or "",
                "recommended_species": z["recommended_species"],
                "latitude": z["latitude"],
                "longitude": z["longitude"],
            }
            for z in zones
        ],
        "lostTrees": lost_trees_json,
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
    """Return rule-based botanical recommendations as JSON."""
    micro = request.args.get("micro_environment", "")
    air = request.args.get("air_quality_context", "")
    return jsonify(recommend_replacement_trees(micro, air))


@app.route("/planner/zones", methods=["POST"])
def create_planting_zone() -> Response:
    zone_name = (request.form.get("zone_name") or "").strip()
    latitude = safe_float(request.form.get("latitude"), 0.0)
    longitude = safe_float(request.form.get("longitude"), 0.0)
    micro_environment = (
        request.form.get("micro_environment") or MICRO_ENVIRONMENTS[0]
    ).strip()
    air_quality_context = (
        request.form.get("air_quality_context") or AIR_QUALITY_CONTEXTS[0]
    ).strip()
    origin_type = (request.form.get("origin_type") or "Barren Gap").strip()
    if origin_type not in ("Barren Gap", "Lost Tree Replacement"):
        origin_type = "Barren Gap"
    previous_tree_code = (request.form.get("previous_tree_code") or "").strip() or None
    priority = (request.form.get("priority") or "Medium").strip()
    if priority not in ("High", "Medium"):
        priority = "Medium"
    notes = (request.form.get("notes") or "").strip()

    if not zone_name:
        flash("Please enter a Zone Name for the plantation site.", "danger")
        return redirect(url_for("planner"))
    if latitude == 0.0 or longitude == 0.0 or not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
        flash("Please click on the map or select a lost tree site to set GPS coordinates.", "danger")
        return redirect(url_for("planner"))

    rec = recommend_replacement_trees(micro_environment, air_quality_context)

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO planting_zones (
                zone_name, latitude, longitude, micro_environment,
                air_quality_context, origin_type, previous_tree_code,
                recommended_species, priority, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                zone_name,
                latitude,
                longitude,
                micro_environment,
                air_quality_context,
                origin_type,
                previous_tree_code if origin_type == "Lost Tree Replacement" else None,
                rec["recommended_species_text"],
                priority,
                notes,
            ),
        )

    flash(
        f"Saved '{zone_name}' as a {priority}-priority Plantation Zone with {len(rec['species'])} tailored native species.",
        "success",
    )
    return redirect(url_for("planner"))


@app.route("/planner/zones/<int:zone_id>/delete", methods=["POST"])
def delete_planting_zone(zone_id: int) -> Response:
    with get_db() as conn:
        conn.execute("DELETE FROM planting_zones WHERE id = ?", (zone_id,))
    flash("Plantation zone removed from the planner.", "info")
    return redirect(url_for("planner"))


@app.route("/report/<int:report_id>/resolve", methods=["POST"])
def resolve_report(report_id: int) -> Response:
    action = (request.form.get("action") or "resolve").strip()
    loss_reason = (request.form.get("loss_reason") or "Storm Damage").strip()
    loss_date = (request.form.get("loss_date") or date.today().isoformat()).strip()
    air_quality_context = (request.form.get("air_quality_context") or "").strip()

    with get_db() as conn:
        report = conn.execute(
            "SELECT * FROM citizen_reports WHERE id = ?", (report_id,)
        ).fetchone()
        if not report:
            abort(404)

        if action == "dismiss":
            conn.execute(
                "UPDATE citizen_reports SET status = 'Dismissed' WHERE id = ?",
                (report_id,),
            )
            flash("Citizen report dismissed.", "info")
        elif action == "confirm_lost":
            conn.execute(
                "UPDATE citizen_reports SET status = 'Resolved' WHERE id = ?",
                (report_id,),
            )
            mark_tree_as_lost(
                conn,
                tree_id=int(report["tree_id"]),
                loss_reason=loss_reason,
                loss_date=loss_date,
                air_quality_context=air_quality_context,
                notes=f"Confirmed from citizen alert #{report_id}: {report['description']}",
                log_inspection=True,
            )
            flash(
                "Tree marked as 'No More (Removed/Fallen)' and a High-Priority replanting zone has been auto-created!",
                "warning",
            )
        else:
            conn.execute(
                "UPDATE citizen_reports SET status = 'Resolved' WHERE id = ?",
                (report_id,),
            )
            flash("Citizen alert marked as resolved.", "success")

    return redirect(url_for("planner"))


# ---------------------------------------------------------------------------
# Routes: Reports, Audit Log & CSV/Excel Exports
# ---------------------------------------------------------------------------


def _query_filtered_trees(
    category: str = "",
    status: str = "",
    zone: str = "",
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
        if q:
            haystack = " ".join(
                [
                    t["tree_code"],
                    t["common_name"],
                    t["scientific_name"],
                    t["kannada_name"],
                    t["zone_name"],
                    t["micro_environment"],
                ]
            ).lower()
            if q not in haystack:
                continue
        result.append(t)
    return result


@app.route("/reports")
def reports() -> str:
    category = (request.args.get("category") or "All").strip()
    status = (request.args.get("status") or "All").strip()
    zone = (request.args.get("zone") or "All").strip()
    q = (request.args.get("q") or "").strip()

    with get_db() as conn:
        all_rows = conn.execute("SELECT * FROM trees ORDER BY tree_code ASC").fetchall()
        zone_rows = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, id DESC"
        ).fetchall()
        pending_reports_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM citizen_reports WHERE status = 'Pending'"
        ).fetchone()

    all_trees = [enrich_tree_row(r) for r in all_rows]
    filtered_trees = _query_filtered_trees(category, status, zone, q)
    active_filtered = [t for t in filtered_trees if not t["is_lost"]]
    lost_trees = [t for t in all_trees if t["is_lost"]]
    planting_zones = [dict(z) for z in zone_rows]
    available_zones = sorted({t["zone_name"] for t in all_trees if t["zone_name"]})

    pending_cnt = int(pending_reports_row["cnt"]) if pending_reports_row else 0
    summary = compute_campus_summary(all_trees, planting_zones, pending_cnt)

    return render_template(
        "reports.html",
        filtered_trees=filtered_trees,
        active_filtered=active_filtered,
        lost_trees=lost_trees,
        planting_zones=planting_zones,
        available_zones=available_zones,
        summary=summary,
        filters={"category": category, "status": status, "zone": zone, "q": q},
        generated_on=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )


def _csv_response(filename: str, headers: list[str], rows: list[list[Any]]) -> Response:
    """Return UTF-8-SIG CSV response so Kannada text opens cleanly in Excel."""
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
    category = (request.args.get("category") or "All").strip()
    status = (request.args.get("status") or "All").strip()
    zone = (request.args.get("zone") or "All").strip()
    q = (request.args.get("q") or "").strip()

    trees = _query_filtered_trees(category, status, zone, q)
    headers = [
        "Tree Code",
        "Common Name",
        "Scientific Name",
        "Kannada Name",
        "Species Category",
        "Health Status",
        "Zone Name",
        "Micro-Environment",
        "Girth (cm)",
        "Height (m)",
        "DBH (m)",
        "AGB (kg)",
        "BGB (kg)",
        "Total Biomass (kg)",
        "Carbon Stored (kg)",
        "CO2 Sequestered (kg)",
        "Loss Reason",
        "Loss Date",
        "Latitude",
        "Longitude",
        "Ecological Uses",
        "Created At",
    ]
    rows = [
        [
            t["tree_code"],
            t["common_name"],
            t["scientific_name"],
            t["kannada_name"],
            t["species_category"],
            t["health_status"],
            t["zone_name"],
            t["micro_environment"],
            t["girth_cm"],
            t["height_m"],
            t["metrics"]["dbh_m"],
            t["metrics"]["agb_kg"],
            t["metrics"]["bgb_kg"],
            t["metrics"]["total_biomass_kg"],
            t["metrics"]["carbon_stored_kg"],
            t["metrics"]["co2_sequestered_kg"],
            t["loss_reason"],
            t["loss_date"],
            t["latitude"],
            t["longitude"],
            t["ecological_uses"],
            t.get("created_at") or "",
        ]
        for t in trees
    ]
    return _csv_response("bmsitm_tree_inventory.csv", headers, rows)


@app.route("/reports/export/lost.csv")
def export_lost_csv() -> Response:
    with get_db() as conn:
        rows_db = conn.execute(
            "SELECT * FROM trees WHERE health_status = ? ORDER BY loss_date DESC, tree_code ASC",
            (LOST_STATUS,),
        ).fetchall()
    lost_trees = [enrich_tree_row(r) for r in rows_db]
    headers = [
        "Tree Code",
        "Common Name",
        "Scientific Name",
        "Kannada Name",
        "Zone Name",
        "Micro-Environment",
        "Loss Reason",
        "Loss Date",
        "Historical CO2 Lost (kg)",
        "Historical Carbon Lost (kg)",
        "Latitude",
        "Longitude",
    ]
    rows = [
        [
            t["tree_code"],
            t["common_name"],
            t["scientific_name"],
            t["kannada_name"],
            t["zone_name"],
            t["micro_environment"],
            t["loss_reason"],
            t["loss_date"],
            t["metrics"]["co2_sequestered_kg"],
            t["metrics"]["carbon_stored_kg"],
            t["latitude"],
            t["longitude"],
        ]
        for t in lost_trees
    ]
    return _csv_response("bmsitm_lost_trees_audit.csv", headers, rows)


@app.route("/reports/export/replanting.csv")
def export_replanting_csv() -> Response:
    with get_db() as conn:
        rows_db = conn.execute(
            "SELECT * FROM planting_zones ORDER BY CASE priority WHEN 'High' THEN 0 ELSE 1 END, id DESC"
        ).fetchall()
    headers = [
        "Zone ID",
        "Zone Name",
        "Origin Type",
        "Previous Tree Code",
        "Priority",
        "Micro-Environment",
        "Air Quality Context",
        "Latitude",
        "Longitude",
        "Recommended Native Species",
        "Notes",
    ]
    rows = [
        [
            r["id"],
            r["zone_name"],
            r["origin_type"],
            r["previous_tree_code"] or "",
            r["priority"],
            r["micro_environment"],
            r["air_quality_context"],
            r["latitude"],
            r["longitude"],
            r["recommended_species"],
            r["notes"] or "",
        ]
        for r in rows_db
    ]
    return _csv_response("bmsitm_replanting_plan.csv", headers, rows)


# Initialize database automatically on import so WSGI/flask-run/python app.py all work cleanly.
init_db()


if __name__ == "__main__":
    init_db()
    debug_mode = os.environ.get("FLASK_DEBUG", "1") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
