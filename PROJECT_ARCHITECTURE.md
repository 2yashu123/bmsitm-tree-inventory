# Project Architecture (`PROJECT_ARCHITECTURE.md`)

## 1. High-Level Architecture

```text
Mobile / Tablet / Desktop Browser
  ├── Leaflet.js 1.9.4 (OpenStreetMap + Esri Satellite tiles)
  ├── Chart.js 4.4.4 (7 clickable dashboard charts + profile/recovery charts)
  └── Vanilla ES5/ES6 JS modules (dashboard, identify, add_tree, search, tree_profile, planner)
            │
            ▼  HTTPS + CSRF Protection (ProxyFix on Render)
Flask 3.x Application (`app.py` — Gunicorn WSGI)
  ├── Auth & RBAC (Public / Surveyor / Admin; Werkzeug scrypt/pbkdf2 hashes)
  ├── services/db.py            → Dual backend SQLite 3 / PostgreSQL + Cloudinary / Disk photos + Backup
  ├── services/botanical_ai.py  → Multi-organ AI ID (Pl@ntNet/Gemini) + Health Screening + Smart Search + 12-Factor Replacer + GBIF
  ├── services/ecology.py       → Chave 2014 AGB + IPCC 2006 / Mokany 2006 BGB & C + Nowak 2007 O2 + Recovery Curve
  └── services/reports.py       → 9 Reports × CSV (UTF-8 BOM), Excel (.xlsx), PDF with embedded photos (ReportLab)
            │
            ├── External Optional APIs: Pl@ntNet v2, Google Gemini Vision, Cloudinary CDN
            └── External Free API: GBIF Species Match & Suggest API
```

## 2. Directory Layout

```text
c:\Users\Dell\EVS\
├── app.py                          # Main Flask routes, RBAC, CSRF, dashboard analytics, sample seeder
├── services/
│   ├── __init__.py
│   ├── db.py                       # SQLite/PostgreSQL compat wrapper, migrations, photo storage, backups
│   ├── botanical_ai.py             # 22-species KB, AI ID, health screening, smart search, Top-5 replacer
│   ├── ecology.py                  # Scientific biomass/carbon/CO2/O2 formulas & 25-year recovery model
│   └── reports.py                  # 9 reports in CSV, Excel (.xlsx), and PDF (with photo thumbnails)
├── templates/                      # Jinja2 green-and-white responsive templates (14 HTML files)
│   ├── base.html, dashboard.html, search.html, identify.html, add_tree.html, edit_tree.html
│   ├── tree_profile.html, planner.html, reports.html, transparency.html
│   ├── qr_tag.html, qr_batch.html, auth_login.html, admin_users.html, error.html
├── static/
│   ├── css/style.css               # Botanical green-and-white design system + print styles
│   ├── js/                         # common.js, dashboard.js, identify.js, add_tree.js, search.js, tree_profile.js, planner.js
│   ├── images/tree-placeholder.svg
│   └── sample_photos/              # 16 Wikimedia Commons demo photos (clearly tagged sample)
├── tests/                          # Automated pytest verification suite
├── requirements.txt
├── Procfile
├── render.yaml
├── .env.example
├── DATASET_SOURCES.md
├── DATABASE_DOCUMENTATION.md
├── AI_MODEL_DOCUMENTATION.md
└── PROJECT_ARCHITECTURE.md
```

## 3. Key API Endpoints

| Method & Route | Auth | Purpose |
|---|---|---|
| `GET /` | Public | Interactive dashboard, campus GIS map, 7 clickable charts, KPIs & alerts |
| `GET /search`, `GET /api/search`, `GET /api/search/suggest` | Public | Advanced natural-language search & live autocomplete |
| `GET /identify`, `POST /api/identify-tree` | Public | Multi-organ AI tree identification (1–5 photos) + GBIF cross-check |
| `POST /api/analyze-health` | Public | Preliminary visual tree health screening |
| `GET /api/botanical/lookup`, `/api/botanical/verify` | Public | Local botanical KB + live GBIF lookup/verification |
| `GET /api/recommend`, `GET /api/recommend/v2` | Public | Legacy & 12-factor Top-5 smart replacement engine |
| `GET/POST /add` | Surveyor/Admin | Editable AI-populated tree registration + GPS + original photo |
| `GET /tree/<id>`, `POST /tree/<id>/report` | Public | Digital profile, gallery, QR landing & public citizen report |
| `GET/POST /tree/<id>/edit`, `POST /tree/<id>/photo`, `/inspect` | Surveyor/Admin | Edit metadata, upload photo history, log health inspections |
| `POST /tree/<id>/mark-lost`, `/delete` | Admin | Historical loss tracking + auto-replacement / permanent delete |
| `GET /planner`, `POST /planner/zones`, `/<id>/status`, `/<id>/delete` | Public / Admin | Green-cover priority & plantation lifecycle tracker |
| `GET /tree/<id>/qr-tag`, `GET /qr-tags` | Public | Single printable QR plaque & batch campus QR sheet |
| `GET /reports`, `GET /reports/export/<type>.<csv\|xlsx\|pdf>` | Public | 9 campus reports across CSV, Excel & PDF (with photos) |
| `GET /transparency` | Public | Live DB/storage/AI/formula transparency page |
| `GET /admin/backup/json`, `/sqlite`, `POST /admin/restore/json` | Admin | Lossless backup export & duplicate-safe restore |
| `GET/POST /setup`, `/login`, `POST /logout`, `/admin/users` | Public / Admin | First-run admin setup & RBAC account management |

## 4. Render Deployment Guide

1. Push the repository to GitHub (`2yashu123/bmsitm-tree-inventory`).
2. Render builds automatically with `pip install -r requirements.txt` and starts with `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120`.
3. **For permanent persistence on Render:**
   - **Database:** Provision Render PostgreSQL (or Supabase / Neon) and set `DATABASE_URL`, **OR** attach a paid Render Persistent Disk and set `DATA_DIR=/var/data`.
   - **Original Photos:** Create a free Cloudinary account and set `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` (required on Render Free Tier so uploaded photos survive restarts).
4. **For live AI features:**
   - Set `PLANTNET_API_KEY` (free 500 req/day at https://my.plantnet.org/) for primary tree species ID.
   - Set `GEMINI_API_KEY` (optional `GEMINI_MODEL=gemini-2.5-flash`) for Vision species ID fallback and Gemini Vision preliminary health screening.
5. **Security:** Set `SECRET_KEY` (auto-generated via `render.yaml`), `FORCE_HTTPS_COOKIES=1`, and either set `ADMIN_USERNAME`/`ADMIN_PASSWORD` or visit `/setup` once on first boot.
