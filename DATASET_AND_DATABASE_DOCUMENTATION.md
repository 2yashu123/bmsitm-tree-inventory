# Dataset, Database & AI Model Documentation

This document provides complete transparency on where data comes from, how records and original photographs are stored, how the AI identification workflow operates, and how to ensure permanent persistence on Render.

---

## A. Database Transparency

| Property | Default (Local / No Env Vars) | Render Persistent Disk (`DATA_DIR`) | Managed Cloud DB (`DATABASE_URL`) |
|---|---|---|---|
| **Database Engine** | **SQLite 3** (`sqlite3`) | **SQLite 3** | **PostgreSQL** (`psycopg` v3) |
| **File / Host Location** | `<project_root>/trees.db` | `<DATA_DIR>/trees.db` (e.g., `/var/data/trees.db`) | Managed host (Render Postgres / Supabase / Neon) |
| **Persistence on Render Free Restart** | **No** (ephemeral container disk resets on restart/redeploy) | **Yes** (requires paid Render Persistent Disk) | **Yes** (persistent across restarts & redeploys) |
| **Auto-Initialization** | Automatic via `init_db()` / `services/db.py` on import & startup | Same | Same |
| **Foreign Key Enforcement** | `PRAGMA foreign_keys = ON;` (`ON DELETE CASCADE`) | Same | Native PostgreSQL foreign keys (`ON DELETE CASCADE`) |
| **Migrations** | Idempotent additive `ALTER TABLE` column checks | Same | Same (`ADD COLUMN IF NOT EXISTS`) |

### Database Tables (`services/db.py`)

1. **`trees`** — Master tree inventory:
   - Identity & Taxonomy: `id` (PK), `tree_code` (UNIQUE, e.g., `TREE-001`), `common_name`, `scientific_name`, `kannada_name`, `species_category`, `family_name`
   - Field Measurements: `girth_cm`, `height_m`, `health_status`, `loss_reason`, `loss_date`, `latitude`, `longitude`, `zone_name`, `micro_environment`
   - Botanical Details: `characteristics`, `ecological_uses`, `medicinal_uses`, `environmental_benefits`
   - Media & Links: `photo_path` (local `uploads/...`, `sample_photos/...`, or external `https://...`), `qr_path` (`qrcodes/...`)
   - Transparency & Provenance: `record_source` (`'sample'` vs `'verified'`), `ai_identified` (`0`/`1`), `ai_confidence` (nullable %), `ai_provider`, `botanical_source_url`, `gbif_usage_key`, `created_by`, `created_at`, `updated_at`
2. **`inspections`** — Longitudinal health & photo timeline:
   - `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `inspection_date`, `health_status`, `girth_cm`, `notes`, `photo_path`
3. **`citizen_reports`** — Public QR-scan issue reports:
   - `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `issue_type`, `description`, `reported_at`, `status` (`Pending` / `Resolved` / `Dismissed`)
4. **`planting_zones`** — Barren-gap & automated lost-tree replacement planner:
   - `id` (PK), `zone_name`, `latitude`, `longitude`, `micro_environment`, `air_quality_context`, `origin_type`, `previous_tree_code`, `recommended_species`, `priority`, `notes`
5. **`users`** — Role-based authentication accounts:
   - `id` (PK), `username` (UNIQUE), `display_name`, `password_hash` (Werkzeug `scrypt`/`pbkdf2`), `role` (`admin` / `surveyor`), `created_at`

### Original Photograph Storage & Tree ID Linkage

- **Local Development:** Exact unmodified bytes of uploaded JPG/JPEG/PNG/WEBP files (validated by Pillow `Image.verify()`, max `10 MB`) are saved to `static/uploads/<TREE_CODE>_<timestamp>_<uuid>_<secure_filename>` and served via `/media/uploads/<filename>`.
- **Render Persistent Disk (`DATA_DIR=/var/data`):** Saved permanently to `/var/data/uploads/` and QR codes to `/var/data/qrcodes/`, served via `/media/uploads/` and `/media/qrcodes/`.
- **Cloudinary CDN (Render Free Tier Persistent Photos):** If `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` are set, original unmodified bytes are uploaded directly to Cloudinary (`folder=ecocanopy_trees`) and the returned `https://res.cloudinary.com/...` URL is stored in `trees.photo_path` and `inspections.photo_path`.
- **Linkage:** Every tree record stores its current photo path in `trees.photo_path`, and every historical/updated photo is also recorded in `inspections` linked by foreign key `inspections.tree_id -> trees.id`.
- **No Stock Replacement:** User-uploaded tree photos are never replaced by stock photos or AI-generated images.

---

## B. Dataset Transparency

> **Important Disclosure:** This repository does **NOT** include an actual, verified BMSIT&M campus tree inventory dataset.

### 1. Bundled Sample Dataset (`record_source = 'sample'`)
- **How generated:** Created programmatically when an Administrator clicks **Load Sample Data** (`POST /load-sample-data`).
- **Real campus data?** **No.** Coordinates are illustrative sample coordinates placed around **Cubbon Park / MG Road, Bengaluru (`12.9763, 77.5929`)** — not surveyed BMSIT&M campus coordinates.
- **How distinguished:** Every sample record is explicitly tagged `record_source = 'sample'` and displays an amber **`Sample Data`** badge across the Dashboard, Map Detail Panel, Tree Profile, Reports, and CSV exports.
- **Sample Photo Source:** 16 open-licensed real botanical photographs sourced from **Wikimedia Commons** (https://commons.wikimedia.org/), resized and bundled locally in `static/sample_photos/` strictly for offline/demo illustration:
  - Peepal (*Ficus religiosa*), Neem (*Azadirachta indica*), Rain Tree (*Samanea saman*), Pongamia (*Pongamia pinnata*), Ashoka (*Saraca asoca*), Jamun (*Syzygium cumini*), Banyan (*Ficus benghalensis*), Gulmohar (*Delonix regia*), plus chlorosis, dry tree, and storm-uprooted tree reference photos.

### 2. Verified Field Survey Records (`record_source = 'verified'`)
- Created manually or via AI-assisted registration (`/add`) by authenticated **Surveyor** or **Admin** users.
- Tagged automatically as `record_source = 'verified'` with a green **`Verified Field`** badge and `created_by` username attribution.

---

## C. AI Tree Identification Model & Botanical Sources

| Component | Provider / API | Cost / Tier | API Key Required? | Internet Required? |
|---|---|---|---|---|
| **Primary AI Tree ID** | **Pl@ntNet Identify API v2** (`https://my-api.plantnet.org/v2/identify/all`) | Free tier: **500 identifications/day** (paid plans above quota) | Yes (`PLANTNET_API_KEY`) | Yes |
| **Optional Vision AI** | **Google Gemini Vision REST API** (`gemini-2.0-flash`, configurable via `GEMINI_MODEL`) | Free tier / pay-as-you-go per Google AI Studio quota | Yes (`GEMINI_API_KEY`) | Yes |
| **Taxonomy Verification** | **GBIF Species Match & Suggest API** (`https://api.gbif.org/v1/species/match`) | **Free** (open biodiversity data) | **No** | Yes |
| **Local Botanical Reference KB** | `VERIFIED_SPECIES_KB` in `services/botanical_ai.py` (22 curated Indian/Bengaluru tree species) | **Free** (bundled locally) | **No** | **No** (works offline) |

### What Happens If No AI API Key Is Configured?
- The server does **NOT** fabricate fake species guesses or fake confidence scores.
- `POST /api/identify-tree` validates the uploaded image, honestly reports `mode: "unconfigured_ai"`, and displays:
  1. Live **GBIF + Local Botanical Reference Search** (`GET /api/botanical/lookup`) to auto-fill verified botanical details.
  2. Curated manual reference options clearly labeled **Manual Selection — NOT an AI Guess**.

### Verified External Botanical Cross-Check Sources (Used as Links & Taxonomy Validation)
- **GBIF (Global Biodiversity Information Facility):** https://www.gbif.org/ *(used live via `api.gbif.org/v1/species/match` & `suggest` — confirmed `Ficus religiosa` → `usageKey: 5361935`, `family: Moraceae`, status `ACCEPTED`)*
- **India Biodiversity Portal:** https://indiabiodiversity.org/ *(cross-reference link generated per species)*
- **Plants of the World Online (Kew):** https://powo.science.kew.org/ *(cross-reference link generated per species)*
- **World Flora Online:** https://www.worldfloraonline.org/ *(cross-reference link generated per species)*

> **Disclaimer:** None of GBIF, India Biodiversity Portal, Kew POWO, or World Flora Online contain BMSIT&M campus-specific tree survey records. They are used solely to validate botanical taxonomy and species metadata.

### Known Limitations of AI Identification
1. **Cannot assess tree health reliably** from species identification alone — surveyors must inspect leaf wilt, rot, pests, and lean manually.
2. **Cannot measure physical trunk girth or height** from an ordinary smartphone photo without calibrated scale references/LiDAR.
3. **Photo quality sensitivity:** Blurred, backlit, or distant full-tree shots lower confidence; close-ups of leaves, bark, flowers, or fruit improve Pl@ntNet accuracy.
4. **Requires internet connectivity** for Pl@ntNet, Gemini Vision, and live GBIF verification.
5. **Local KB coverage:** Curated Kannada names and documented medicinal uses currently cover 22 common Bengaluru/Indian urban species; unlisted species still resolve via live GBIF with links to IBP, Kew POWO, and WFO.

---

## D. Authentication & Role Matrix

No hardcoded default passwords exist in source code. On a fresh database, visit `/setup` (or click **Setup Admin** in the navbar) to create the first Administrator account — or set `ADMIN_USERNAME` and `ADMIN_PASSWORD` environment variables.

| Action | Public / Citizen | Surveyor | Admin |
|---|:---:|:---:|:---:|
| View Dashboard, Map, Tree Profiles, QR Plaques | Yes | Yes | Yes |
| Submit Public Citizen Issue Report (`POST /tree/<id>/report`) | Yes | Yes | Yes |
| Use AI Identify Preview & GBIF Lookup | Yes | Yes | Yes |
| View Reports & Export CSVs | Yes | Yes | Yes |
| Register New Tree (`/add`) & Auto-Fill from AI | — | Yes | Yes |
| Edit Tree Details (`/tree/<id>/edit`) & Update Photo (`/tree/<id>/photo`) | — | Yes | Yes |
| Log Health Inspections (`/tree/<id>/inspect`) | — | Yes | Yes |
| Mark Tree Lost, Resolve Citizen Alerts, Manage Replanting Zones | — | — | Yes |
| Delete Tree Records, Load Sample Data, Manage Users (`/admin/users`) | — | — | Yes |
