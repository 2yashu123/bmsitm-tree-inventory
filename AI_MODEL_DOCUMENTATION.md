# AI Model & Computer Vision Documentation (`AI_MODEL_DOCUMENTATION.md`)

> **Transparency Principle:** This application never fabricates species predictions, fake confidence percentages, or unvalidated disease diagnoses. When external AI API keys are absent, the UI reports the fallback mode honestly.

---

## 1. AI Tree Species Identification (Module 1)

| Property | Primary Provider: Pl@ntNet Identify API v2 | Secondary Provider: Google Gemini Vision API |
|---|---|---|
| **Endpoint** | `https://my-api.plantnet.org/v2/identify/all` | `https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent` |
| **Model Type** | Pretrained botanical CNN ensemble (Pl@ntNet) | Pretrained multimodal vision-language LLM (`gemini-2.5-flash` default, configurable) |
| **Training Data** | Pl@ntNet citizen-science & botanical flora observations worldwide (managed by CIRAD / INRAE / Inria / IRD) | Google proprietary multimodal pretraining corpus |
| **Env Variable** | `PLANTNET_API_KEY` | `GEMINI_API_KEY` (optional `GEMINI_MODEL`) |
| **Internet Required?** | Yes | Yes |
| **API Cost** | Free tier: **500 identifications/day** at https://my.plantnet.org/ (paid above quota) | Free tier / pay-as-you-go per Google AI Studio pricing |
| **Multi-Photo Support** | Up to 5 organ photos (`leaf`, `bark`, `flower`, `fruit`, `auto`) in one API call | Up to 5 inline images with organ labels |
| **Output** | Top 3 probable species + probability confidence (%) cross-checked against live GBIF API | Top 3 probable species + honest visual confidence (%) cross-checked against live GBIF API |
| **Fallback When Unconfigured** | Returns `mode: "unconfigured_ai"` with **zero fabricated AI guesses**, displaying live GBIF search + 10 verified local reference species clearly labeled *Manual Choice*. | Same |

### Accuracy & Limitations
- Never 100% accurate — confidence `< 60%` explicitly triggers a warning requesting additional close-up photos (leaves, bark, flowers, fruits, whole tree).
- Sensitive to blur, backlighting, occlusion, and distant full-tree shots.
- Cannot measure physical trunk girth (`cm`) or tree height (`m`) from standard smartphone photos without calibrated references or LiDAR.
- Species identification is **strictly separated** from tree health assessment.

---

## 2. Preliminary Tree Health Visual Screening (Module 7)

| Property | Mode A: Google Gemini Vision | Mode B: Local Fallback (No API Key) |
|---|---|---|
| **Trigger** | `GEMINI_API_KEY` is configured | No `GEMINI_API_KEY` set (or API call fails) |
| **Method** | Constrained vision-language prompt returning structured visible indicators (leaf discoloration, defoliation, dry branches, crown condition, visible trunk damage) | Deterministic **Pillow RGB/HSV pixel-ratio color screening** (`green_canopy_pct`, `yellow_discoloration_pct`, `brown_dry_pct`, `dark_gap_pct`, mean brightness, edge sharpness) |
| **Validated Disease Model?** | **No** — preliminary visual screening only | **No** — basic heuristic color screening only |
| **Internet / Cost** | Yes / Google AI Studio tier | **No (100% offline) / Free** |
| **Safety Guardrail** | Prompt forbids claiming confirmed pathogens, fungal species, or viral diseases as fact. Always distinguishes preliminary AI observations from verified expert assessment. | Returns `confidence_pct: null` (never invents ML probability!). Clearly discloses that bark, walls, soil, and sunlight affect pixel color ratios. |

---

## 3. Image Datasets & User Photographs

- **No custom model training is shipped in this repository.** Both Pl@ntNet and Gemini Vision are external pretrained APIs; the local fallback uses deterministic pixel statistics (no neural network weights).
- **Training/reference image attribution:** Pl@ntNet's flora database is maintained by the Pl@ntNet consortium (https://plantnet.org/). Bundled sample display thumbnails in `static/sample_photos/` originate from Wikimedia Commons (https://commons.wikimedia.org/).

---

## 4. Natural-Language Search & Smart Replantation Scoring

- **Module 4 Smart Search (`smart_search_trees`):** Deterministic stop-word removal + curated botanical/traditional-medicine/environmental intent synonym expansion over actual database records (NOT an LLM hallucinating answers).
- **Module 8 Replacement Planner (`recommend_replacement_trees_v2`):** Transparent deterministic 7-category weighted scoring algorithm (Sunlight 18%, Soil & Moisture 16%, Water & Climate 14%, Space & Root Clearance 18%, Native Biodiversity 16%, Maintenance & Urban Air Resilience 10%, Est. CO2/Shade Potential 8%) — explicitly balanced so species are never ranked solely by CO2 absorption.

## 5. Automated AI Tree Identification Agent (`services/ai_agent.py`)

Both `/add` and `/identify` now render the dark-forest-green glassmorphism **AI Tree Identification Studio** (`templates/ai_identify.html`), powered by a real Server-Sent Events streaming pipeline (`POST /api/ai-agent/identify-stream`):

1. **Stage 1 (`Uploading photograph...`)** — Validates untouched original image bytes (JPG/JPEG/PNG/WEBP).
2. **Stage 2 (`Analysing visual characteristics...`)** — Deterministic Pillow image-quality inspection (resolution, brightness, edge sharpness).
3. **Stage 3 (`Identifying plant species...`)** — Live vision call using the first configured provider: `PLANTNET_API_KEY` (Pl@ntNet v2), `GEMINI_API_KEY` (Google Gemini Vision), or `HF_TOKEN` + `HF_PLANT_MODEL` (Hugging Face Inference API). If none are configured, stops honestly at `status: "unconfigured"`.
4. **Stage 4 (`Verifying botanical information...`)** — Live GBIF Species Match + `/vernacularNames` + `/distributions` API checks.
5. **Stage 5 (`Retrieving medicinal and ecological details...`)** — Live English Wikipedia REST summary API + curated verified local KB + clickable IBP / Kew POWO / WFO references. Missing unsupported fields explicitly display `"Information unavailable"`.
6. **Stage 6 (`Preparing tree profile...`)** — Assigns provisional sequential `BMS-Txxx` ID and populates the 8-tab digital profile ready for one-click `Save to Campus Inventory` (`POST /api/ai-agent/save`), with optional GPS/height/girth stored honestly as **`Pending Field Survey`** when omitted (never fabricated).

All secret API keys stay strictly in backend environment variables (or a local `.env` file loaded by the stdlib loader in `app.py`, never committed to Git).
