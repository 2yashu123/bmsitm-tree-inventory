# Dataset Sources & Transparency (`DATASET_SOURCES.md`)

> **Critical Disclosure:** This repository does **NOT** contain an actual, field-surveyed BMSIT&M campus tree inventory dataset. All bundled demo records are explicitly tagged `record_source = 'sample'` in the database and display an amber **Sample Data** badge across the Dashboard, Map, Profile, Search, and Reports.

---

## 1. Existing Repository Findings (Audited Before Upgrade)

- **Repository:** `https://github.com/2yashu123/bmsitm-tree-inventory`
- **Deployed URL:** `https://bmsitm-tree-inventory.onrender.com/`
- **Previous PPT claims vs. actual source code:**
  - PPT specified Python, Flask, SQLite, Leaflet.js, and OpenStreetMap.
  - **Confirmed in actual code:** Yes — Python 3.12, Flask 3.x, SQLite 3 (plus optional PostgreSQL via `DATABASE_URL`), Leaflet.js 1.9.4, OpenStreetMap tiles (plus Esri World Imagery satellite layer), Chart.js 4.4.4, Pillow, and `qrcode`.
- **Original campus dataset?** **No CSV/Excel/JSON campus tree survey dataset exists in the repository.** Only 8 illustrative sample entries are programmatically inserted when an Admin clicks **Load Sample Data** (`POST /load-sample-data`).

---

## 2. Bundled Sample Dataset (`record_source = 'sample'`)

| Attribute | Value |
|---|---|
| **Dataset Name** | Built-in Illustrative Campus Demo Dataset (`sample_trees` in `app.py`) |
| **Provider / Origin** | Hand-authored programmatic seeder (for UI/workflow demonstration only) |
| **Record Count** | 8 illustrative trees (`BMS-T001` to `BMS-T008`) + 2 sample replanting gaps + 2 sample citizen alerts |
| **GPS Coordinates** | Illustrative points around BMSIT&M Yelahanka area (`13.1331°N, 77.5685°E`) — **NOT surveyed individual tree positions** |
| **Actual BMSIT&M Data?** | **No.** Real campus trees must be added via field survey (`/add` or **Identify Tree Using AI**) and are automatically tagged `record_source = 'verified'`. |

---

## 3. Image Dataset (Sample Demonstration Photos)

| Attribute | Value |
|---|---|
| **Location in Repo** | `static/sample_photos/tree_001_before.jpg` through `tree_008_after.jpg` (16 files) |
| **Source** | Open-licensed real botanical photographs collected from **Wikimedia Commons** (https://commons.wikimedia.org/) |
| **Usage Scope** | Strictly illustrative sample thumbnails for demo records and matching species cards in the replanting tool |
| **Production Campus Photos** | Surveyors capture or upload **original, unmodified** campus tree photographs via mobile camera or file picker (`/add`, `/tree/<id>/photo`, `/tree/<id>/inspect`). Original photos are **never** replaced with stock or AI-generated images. |
| **Licensing & Attribution** | Wikimedia Commons media is licensed under individual Creative Commons / Public Domain licenses; verify individual file pages on Wikimedia Commons before redistribution in publications. |

---

## 4. Curated Local Botanical Knowledge Base (`CANONICAL_SPECIES_KB`)

- **File:** `services/botanical_ai.py`
- **Coverage:** 22 canonical urban/campus tree species common to Bengaluru & the Deccan Plateau (plus taxonomic aliases such as *Michelia champaca* → *Magnolia champaca* and *Polyalthia longifolia* → *Monoon longifolium*).
- **Fields:** Common English name, accepted scientific name, Kannada name, botanical family, Native/Exotic category, tree/leaf/bark characteristics, flowering & fruit info, traditional medicinal references (explicitly marked *not medical advice*), ecological importance, environmental benefits, growing conditions, geographical distribution, wood density midpoint (indicative g/cm³), and multi-factor replanting suitability traits.
- **Offline Availability:** Works 100% offline with zero API keys.

---

## 5. Evaluation of External Botanical Reference Databases

| Database | Official URL | How This Project Uses It | Contains BMSIT&M Campus Records? |
|---|---|---|---|
| **GBIF (Global Biodiversity Information Facility)** | https://www.gbif.org/ | **Live API validation** (`https://api.gbif.org/v1/species/match` & `suggest`) — free, no API key required. Validates accepted scientific names, families, and `usageKey`. | **No** |
| **India Biodiversity Portal (IBP)** | https://indiabiodiversity.org/ | Generated direct cross-reference verification link per species (`search/index?query=<species>`). | **No** |
| **Plants of the World Online (Kew POWO)** | https://powo.science.kew.org/ | Generated direct taxonomic & distribution verification link per species (`results?q=<species>`). | **No** |
| **World Flora Online (WFO)** | https://www.worldfloraonline.org/ | Generated direct taxonomic cross-check link per species (`search?query=<species>`). | **No** |

> **Verification Note:** None of these four global/national botanical databases store BMSIT&M-specific geotagged campus survey records. They are strictly used to validate botanical taxonomy and provide verifiable references.

---

## 6. Environmental Calculation References

- **Chave, J. et al. (2014).** *Improved allometric models to estimate the aboveground biomass of tropical trees.* Global Change Biology, 20(10), 3177–3190. https://doi.org/10.1111/gcb.12629
- **Mokany, K., Raison, R. J., & Prokushkin, A. S. (2006).** *Critical analysis of root:shoot ratios in terrestrial biomes.* Global Change Biology, 12(1), 84–96. https://doi.org/10.1111/j.1365-2486.2005.001043.x
- **IPCC (2006).** *Guidelines for National Greenhouse Gas Inventories, Vol. 4 (AFOLU), Chapter 4.* https://www.ipcc-nggip.iges.or.jp/public/2006gl/vol4.html
- **Nowak, D. J., Hoehn, R., & Crane, D. E. (2007).** *Oxygen production by urban trees in the United States.* Arboriculture & Urban Forestry, 33(3), 220–226. https://doi.org/10.48044/jauf.2007.026
