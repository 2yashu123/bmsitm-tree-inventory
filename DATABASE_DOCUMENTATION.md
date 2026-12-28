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
trees (1) ──< (N) inspections            [ON DELETE CASCADE]
trees (1) ──< (N) tree_photos            [ON DELETE CASCADE]
trees (1) ──< (N) gps_locations          [ON DELETE CASCADE]
trees (1) ──< (N) environmental_records  [ON DELETE CASCADE]
trees (1) ──< (N) citizen_reports        [ON DELETE CASCADE]
inspections (1) ──< (N) tree_photos      [ON DELETE SET NULL]
trees.id         <──  planting_zones.previous_tree_id   (logical link)
trees.tree_code  <──  planting_zones.previous_tree_code (logical link)
trees.id         <──  planting_zones.planted_tree_id    (logical link)
users                                    (standalone RBAC table)
```

### Table 1: `trees`
- Identity & taxonomy: `id` (PK), `tree_code` (UNIQUE, auto-generated `BMS-T001`+), `common_name`, `scientific_name`, `kannada_name`, `species_category` (`Native`/`Exotic`), `family_name`, `genus`, `species_epithet`
- Physical measurements: `girth_cm`, `height_m`, `dbh_cm`, `wood_density` (nullable indicative g/cm³), `measurements_verified`
- Health & loss audit: `health_status` (`Healthy`, `Needs Attention`, `Critical`, `Dry / Dead`, `Lost / Removed`), `loss_reason`, `loss_date`, `last_inspection_date`, `field_data_status`
- Geolocation: `latitude` (nullable DOUBLE/REAL), `longitude` (nullable DOUBLE/REAL), `gps_accuracy_m`, `gps_source` (`GPS`/`Manual`/blank), `gps_verified`, `zone_name`, `location_description`, `micro_environment`
- Botanical & site requirements: `characteristics`, `leaf_characteristics`, `bark_characteristics`, `flowering_info`, `fruit_info`, `average_height_info`, `growth_characteristics`, `ecological_uses`, `medicinal_uses`, `parts_used`, `environmental_benefits`, `soil_conservation`, `growing_conditions`, `soil_requirements`, `sunlight_requirements`, `water_requirements`, `climate_requirements`, `climate_suitability`, `geographical_distribution`, `visual_explanation`, `botanical_sources_json`, `identification_date`
- Media & QR: `photo_path` (current primary photo path or Cloudinary HTTPS URL), `qr_path` (generated PNG path under `qrcodes/`)
- Verification & provenance: `record_source` (`verified`/`sample`), `is_verified`, `confirmed_by`, `confirmed_at`, `remarks`, `ai_identified` (`0`/`1`), `ai_confidence`, `ai_provider`, `botanical_source_url`, `gbif_usage_key`, `created_by`, `created_at`, `updated_at`

### Table 2: `inspections`
- `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `inspection_date`, `health_status`, `girth_cm`, `notes`, `photo_path`
- Extended monitoring fields: `visible_damage`, `disease_symptoms`, `dryness_level`, `leaf_condition`, `branch_damage`, `trunk_condition`, `inspector_name`, `ai_health_summary`, `ai_health_priority`, `ai_health_confidence`

### Table 3: `tree_photos` (Complete Original Photo History)
- `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `inspection_id` (FK → `inspections.id` SET NULL)
- `photo_path`, `photo_type` (`full_tree`, `leaf`, `bark`, `flower`, `fruit`, `inspection`), `caption`, `uploaded_by`, `created_at`

### Table 4: `citizen_reports`
- `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `issue_type`, `description`, `reported_at`, `status` (`Pending`/`Resolved`/`Dismissed`)

### Table 5: `planting_zones`
- `id` (PK), `zone_name`, `latitude` (nullable), `longitude` (nullable), `micro_environment`, `air_quality_context`
- Origin & replacement linkage: `origin_type` (`Barren Gap` / `Lost Tree Replacement`), `previous_tree_code`, `previous_tree_id`, `selected_species`, `recommended_species`, `suitability_score`, `recommendation_explanation`, `priority` (`High`/`Medium`/`Low`), `plantation_status` (`Proposed`/`Scheduled`/`Planted`/`Monitoring`/`Cancelled`), `planted_date`, `planted_tree_id`, `notes`
- Environmental parameters: `sunlight`, `soil_type`, `soil_moisture`, `water_availability`, `planting_space`, `root_clearance`, `avg_temp_c`, `rainfall_mm`, `created_at`, `updated_at`

### Table 6: `gps_locations` (Location Capture History)
- `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `latitude` (NOT NULL), `longitude` (NOT NULL), `campus_zone`, `location_description`, `gps_accuracy_m` (nullable), `capture_date`, `location_source` (`GPS` or `Manual`)

### Table 7: `environmental_records` (Explicitly Estimated Snapshots)
- `id` (PK), `tree_id` (FK → `trees.id` CASCADE), `dbh_cm`, `agb_kg`, `bgb_kg`, `biomass_estimate_kg`, `carbon_stock_kg`, `co2_equivalent_kg`, `annual_co2_kg`, `annual_o2_kg`, `estimation_method`, `is_estimated` (`1`), `calculation_date`

### Table 8: `users`
- `id` (PK), `username` (UNIQUE), `display_name`, `password_hash` (Werkzeug `scrypt`/`pbkdf2`), `role` (`admin`/`surveyor`), `created_at`

### Indexes
`idx_trees_code`, `idx_trees_common`, `idx_trees_scientific`, `idx_trees_kannada`, `idx_trees_status`, `idx_trees_zone`, `idx_trees_source`, `idx_inspections_tree`, `idx_photos_tree`, `idx_gps_tree_date`, `idx_env_tree_date`, `idx_reports_status`, `idx_zones_prev_code`, `idx_zones_status`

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

- **Automatic Rolling SQLite Backups:** `create_auto_sqlite_backup()` uses SQLite's online `.backup()` API to save up to 5 rolling snapshots under `<DATA_DIR or project_root>/backups/trees_auto_*.db` whenever inventory data exists.
- **JSON Backup (Admin):** `GET /admin/backup/json` (schema v4.0) exports `trees`, `inspections`, `tree_photos`, `gps_locations`, `environmental_records`, `citizen_reports`, and `planting_zones` (excluding password hashes).
- **SQLite Backup (Admin):** `GET /admin/backup/sqlite` downloads the live `.db` file when running on SQLite.
- **JSON Restore (Admin):** `POST /admin/restore/json` imports tree records safely, automatically skipping duplicate `tree_code` values, preserving nullable GPS, populating `gps_locations`/`environmental_records`, and regenerating QR tags.
