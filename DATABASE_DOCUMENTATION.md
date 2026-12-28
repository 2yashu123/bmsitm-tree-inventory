# Database Documentation (`DATABASE_DOCUMENTATION.md`)

## 1. Dual-Backend Database Technology

Implemented in [`services/db.py`](services/db.py). The application automatically switches backends via environment variables:

| Environment | Engine | Location / Connection | Persistence on Render Free Tier |
|---|---|---|---|
| **Local Default** | SQLite 3 (`WAL` mode + `PRAGMA foreign_keys = ON`) | `<project_root>/trees.db` | Ephemeral if deployed without disk/Postgres |
| **Render Persistent Disk** | SQLite 3 | `<DATA_DIR>/trees.db` (e.g., `/var/data/trees.db`) | **Persistent** (paid Render disk required) |
| **Managed PostgreSQL** | PostgreSQL (`psycopg` v3) | `DATABASE_URL` env var (Render Postgres / Supabase / Neon) | **Persistent** across restarts & redeploys |

> **Schema Migration Safety:** `init_schema()` runs automatically on startup and uses idempotent `ALTER TABLE ADD COLUMN` (SQLite) / `ADD COLUMN IF NOT EXISTS` (PostgreSQL). Existing records are preserved during upgrades (including legacy `TREE-xxx` codes, `Critical / Dry`, and `No More (Removed/Fallen)` statuses).

---

## 2. Database Schema & Relationships

```text
trees (1) ──< (N) inspections       [ON DELETE CASCADE]
trees (1) ──< (N) tree_photos       [ON DELETE CASCADE]
trees (1) ──< (N) citizen_reports   [ON DELETE CASCADE]
inspections (1) ──< (N) tree_photos [ON DELETE SET NULL]
trees.tree_code  <──  planting_zones.previous_tree_code (logical link)
trees.id         <──  planting_zones.planted_tree_id    (logical link)
users                               (standalone RBAC table)
```

### Table 1: `trees`
- Identity & taxonomy: `id` (PK), `tree_code` (UNIQUE, auto-generated `BMS-T001`+), `common_name`, `scientific_name`, `kannada_name`, `species_category` (`Native`/`Exotic`), `family_name`
- Physical measurements: `girth_cm`, `height_m`, `wood_density` (nullable indicative g/cm³)
- Health & loss audit: `health_status` (`Healthy`, `Needs Attention`, `Critical`, `Dry / Dead`, `Lost / Removed`), `loss_reason`, `loss_date`, `last_inspection_date`
- Geolocation: `latitude` (DOUBLE/REAL), `longitude` (DOUBLE/REAL), `zone_name`, `micro_environment`
- Botanical details: `characteristics`, `leaf_characteristics`, `bark_characteristics`, `flowering_info`, `fruit_info`, `ecological_uses`, `medicinal_uses`, `environmental_benefits`, `growing_conditions`, `geographical_distribution`
- Media & QR: `photo_path` (current primary photo path or Cloudinary HTTPS URL), `qr_path` (generated PNG path under `qrcodes/`)
- Provenance: `record_source` (`verified`/`sample`), `ai_identified` (`0`/`1`), `ai_confidence`, `ai_provider`, `botanical_source_url`, `gbif_usage_key`, `created_by`, `created_at`, `updated_at`

### Table 2: `inspections`
- `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `inspection_date`, `health_status`, `girth_cm`, `notes`, `photo_path`
- Extended monitoring fields: `visible_damage`, `disease_symptoms`, `dryness_level`, `leaf_condition`, `branch_damage`, `trunk_condition`, `inspector_name`, `ai_health_summary`, `ai_health_priority`, `ai_health_confidence`

### Table 3: `tree_photos` (Complete Original Photo History)
- `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `inspection_id` (FK → `inspections.id` SET NULL)
- `photo_path`, `photo_type` (`full_tree`, `leaf`, `bark`, `flower`, `fruit`, `inspection`), `caption`, `uploaded_by`, `created_at`

### Table 4: `citizen_reports`
- `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `issue_type`, `description`, `reported_at`, `status` (`Pending`/`Resolved`/`Dismissed`)

### Table 5: `planting_zones`
- `id` (PK), `zone_name`, `latitude`, `longitude`, `micro_environment`, `air_quality_context`
- Origin & replacement linkage: `origin_type` (`Barren Gap` / `Lost Tree Replacement`), `previous_tree_code`, `selected_species`, `recommended_species`, `priority` (`High`/`Medium`/`Low`), `plantation_status` (`Proposed`/`Scheduled`/`Planted`/`Monitoring`/`Cancelled`), `planted_date`, `planted_tree_id`, `notes`
- Environmental parameters: `sunlight`, `soil_type`, `soil_moisture`, `water_availability`, `planting_space`, `root_clearance`, `avg_temp_c`, `rainfall_mm`, `created_at`, `updated_at`

### Table 6: `users`
- `id` (PK), `username` (UNIQUE), `display_name`, `password_hash` (Werkzeug `scrypt`/`pbkdf2`), `role` (`admin`/`surveyor`), `created_at`

---

## 3. Photograph, QR & GPS Storage

- **Original Photographs:** Validated with Pillow `Image.verify()` (JPG/JPEG/PNG/WEBP, 16 MB request limit). Exact **unmodified bytes** are saved to:
  1. **Cloudinary CDN** (when `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` are set — recommended for Render Free Tier), storing the returned `https://res.cloudinary.com/...` URL in `trees.photo_path`, `inspections.photo_path`, and `tree_photos.photo_path`.
  2. **Render Persistent Disk** (`<DATA_DIR>/uploads/`), served via `/media/uploads/<filename>`.
  3. **Local Filesystem** (`static/uploads/`), served via `/media/uploads/<filename>`.
- **QR Codes:** Generated locally via `qrcode` (`ERROR_CORRECT_H`) linking to `<PUBLIC_BASE_URL>/tree/<id>` (or request host), stored in `<DATA_DIR>/qrcodes/` or `static/qrcodes/`, served via `/media/qrcodes/<filename>`. Automatically regenerated if missing on disk.
- **GPS Coordinates:** Stored as decimal WGS84 floats (`latitude`, `longitude`) captured from browser `navigator.geolocation` or user map clicks — never randomly generated.

---

## 4. Backup & Recovery

- **JSON Backup (Admin):** `GET /admin/backup/json` exports all inventory, inspection, photo history, citizen report, and planting zone rows (excluding password hashes).
- **SQLite Backup (Admin):** `GET /admin/backup/sqlite` downloads the live `.db` file when running on SQLite.
- **JSON Restore (Admin):** `POST /admin/restore/json` imports tree records safely, automatically skipping duplicate `tree_code` values and regenerating QR tags.
