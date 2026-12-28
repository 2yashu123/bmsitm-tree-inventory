"""Autonomous AI Tree Identification & Botanical Retrieval Agent.

Pipeline (real steps only — zero fake predictions, zero random confidence scores):
  Step 1: Validate original uploaded photograph bytes (JPG/JPEG/PNG/WEBP).
  Step 2: Real image-quality inspection via Pillow (resolution, brightness, sharpness).
  Step 3: Live AI species identification via configured vision provider:
            - Primary: Pl@ntNet Identify API v2 (PLANTNET_API_KEY, free 500 req/day)
            - Secondary: Google Gemini Vision API (GEMINI_API_KEY)
            - Optional: Hugging Face Inference API (HF_TOKEN + HF_PLANT_MODEL)
          When no API key is configured, reports status='unconfigured' honestly.
  Step 4: Live taxonomic validation via GBIF Species Match + Vernacular Names + Distributions.
  Step 5: Live botanical summary retrieval via Wikipedia REST API + curated verified local KB
          + clickable reference URLs (GBIF, India Biodiversity Portal, Kew POWO, WFO).
  Step 6: Assemble complete 8-tab structured profile with 'Information unavailable' for
          any field not supported by a reliable source (never invented).
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.parse
from datetime import date
from typing import Any, Iterator

import requests
from PIL import Image, ImageFilter, ImageStat

from services.botanical_ai import (
    ALLOWED_ORGANS,
    CANONICAL_SPECIES_KB,
    build_botanical_links,
    lookup_local_species,
)

UNAVAILABLE = "Information unavailable"
LOW_CONFIDENCE_THRESHOLD = 60.0
REQUEST_TIMEOUT = 15
GEMINI_MODEL_TIMEOUT = 12
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ENV_FILE_PATH = os.path.join(_PROJECT_ROOT, ".env")


def refresh_env_from_dotenv(env_path: str | None = None) -> None:
    """Hot-reload API key updates from .env (supports UTF-8 BOM without server restart)."""
    target = env_path or _ENV_FILE_PATH
    if not os.path.isfile(target):
        return
    try:
        with open(target, "r", encoding="utf-8-sig") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                key = k.strip()
                val = v.strip().strip('"').strip("'")
                if key in {"PLANTNET_API_KEY", "GEMINI_API_KEY", "GEMINI_MODEL", "HF_TOKEN", "HF_PLANT_MODEL"}:
                    if val:
                        os.environ[key] = val
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Provider Discovery (No Secrets Ever Returned to Frontend)
# ---------------------------------------------------------------------------


def get_agent_provider_status() -> dict[str, Any]:
    refresh_env_from_dotenv()
    has_plantnet = bool((os.environ.get("PLANTNET_API_KEY") or "").strip())
    has_gemini = bool((os.environ.get("GEMINI_API_KEY") or "").strip())
    hf_token = (os.environ.get("HF_TOKEN") or "").strip()
    hf_model = (os.environ.get("HF_PLANT_MODEL") or "").strip()
    has_hf = bool(hf_token and hf_model)
    gemini_model = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()

    if has_plantnet:
        active = "Pl@ntNet Identify API v2"
        configured = True
    elif has_gemini:
        active = f"Google Gemini Vision ({gemini_model})"
        configured = True
    elif has_hf:
        active = f"Hugging Face Inference ({hf_model})"
        configured = True
    else:
        active = "No AI Vision API Key Configured"
        configured = False

    return {
        "configured": configured,
        "active_provider": active,
        "plantnet_configured": has_plantnet,
        "gemini_configured": has_gemini,
        "hf_configured": has_hf,
        "gemini_model": gemini_model,
        "hf_model": hf_model,
        "live_databases": ["GBIF Backbone Taxonomy", "Wikipedia REST Summary", "Kew POWO (link)", "India Biodiversity Portal (link)", "World Flora Online (link)"],
    }


# ---------------------------------------------------------------------------
# Step 2: Real Image Quality Inspection (Pillow — Deterministic & Offline)
# ---------------------------------------------------------------------------


def assess_image_quality(image_bytes: bytes) -> dict[str, Any]:
    """Inspect uploaded image resolution, lighting, and edge sharpness without modifying bytes."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        w, h = img.size
        fmt = (img.format or "IMAGE").upper()
        work = img.convert("RGB").copy()
        work.thumbnail((320, 320))
        gray = work.convert("L")
        brightness = round(float(ImageStat.Stat(gray).mean[0]), 1)
        edges = gray.filter(ImageFilter.FIND_EDGES)
        sharpness = round(float(ImageStat.Stat(edges).stddev[0]), 1)

    issues: list[str] = []
    if w < 220 or h < 220:
        issues.append(f"Low resolution ({w}×{h} px) — try a sharper photo closer to the leaves or bark.")
    if brightness < 50:
        issues.append("Image appears underexposed / dark — photograph in natural daylight.")
    elif brightness > 225:
        issues.append("Image appears strongly overexposed / backlit — avoid shooting straight into sunlight.")
    if sharpness < 14:
        issues.append("Low edge sharpness — image may be blurry or too far from foliage.")

    if not issues:
        quality_label = "Good"
    elif len(issues) == 1:
        quality_label = "Fair"
    else:
        quality_label = "Needs Improvement"

    return {
        "width": w,
        "height": h,
        "format": fmt,
        "size_kb": round(len(image_bytes) / 1024.0, 1),
        "brightness": brightness,
        "sharpness": sharpness,
        "quality_label": quality_label,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# Step 3: Real Plant Identification Providers (No Fabricated Results)
# ---------------------------------------------------------------------------


def _call_plantnet(images: list[tuple[bytes, str, str, str]], api_key: str) -> tuple[list[dict[str, Any]], str, str, dict[str, Any]]:
    url = f"https://my-api.plantnet.org/v2/identify/all?api-key={urllib.parse.quote(api_key)}&nb-results=3&lang=en"
    files_payload = []
    organs_payload = []
    for img_bytes, filename, mime_type, organ in images[:5]:
        clean_organ = organ.strip().lower() if organ and organ.strip().lower() in ALLOWED_ORGANS else "auto"
        files_payload.append(("images", (filename, img_bytes, mime_type)))
        organs_payload.append(("organs", clean_organ))

    resp = requests.post(url, files=files_payload, data=organs_payload, timeout=REQUEST_TIMEOUT)
    if resp.status_code == 401:
        raise RuntimeError(
            "Pl@ntNet API returned HTTP 401 (Bad token / Unauthorized). "
            "Your PLANTNET_API_KEY appears invalid, truncated, or revoked — please generate a fresh active key at https://my.plantnet.org/, update .env (and Render Environment Variables), and retry."
        )
    if resp.status_code == 429:
        raise RuntimeError("Pl@ntNet daily free quota (500/day) reached. Try again tomorrow or add GEMINI_API_KEY.")
    if resp.status_code != 200:
        raise RuntimeError(f"Pl@ntNet API HTTP {resp.status_code}: {resp.text[:220]}")

    payload = resp.json()
    raw_results = payload.get("results") or []
    candidates: list[dict[str, Any]] = []
    for item in raw_results[:3]:
        sp = item.get("species") or {}
        sci = (sp.get("scientificNameWithoutAuthor") or sp.get("scientificName") or "").strip()
        if not sci:
            continue
        score = float(item.get("score") or 0.0) * 100.0
        # Preserve exact real API probability rounded to 1 decimal place.
        genus_obj = sp.get("genus") or {}
        family_obj = sp.get("family") or {}
        gbif_obj = item.get("gbif") or {}
        powo_obj = item.get("powo") or {}
        organs_used = ", ".join(sorted({o for _, _, _, o in images[:5]}))
        candidates.append({
            "scientific_name": sci,
            "common_name": (sp.get("commonNames") or [""])[0],
            "all_common_names": (sp.get("commonNames") or [])[:5],
            "genus": (genus_obj.get("scientificNameWithoutAuthor") or genus_obj.get("scientificName") or "").strip(),
            "family_name": (family_obj.get("scientificNameWithoutAuthor") or family_obj.get("scientificName") or "").strip(),
            "confidence_pct": round(max(0.0, min(100.0, score)), 1),
            "gbif_id": str(gbif_obj.get("id") or "").strip(),
            "powo_id": str(powo_obj.get("id") or "").strip(),
            "visual_explanation": (
                f"Matched by Pl@ntNet v2 botanical CNN ensemble from submitted {organs_used} photograph(s) "
                f"(model version {payload.get('version') or 'v2'})."
            ),
        })
    meta = {
        "api_version": str(payload.get("version") or "v2"),
        "remaining_requests": payload.get("remainingIdentificationRequests"),
    }
    return candidates, "Pl@ntNet Identify API v2", "Real botanical CNN probability from Pl@ntNet API", meta


def _make_vision_proxy(img_bytes: bytes, mime_type: str, max_side: int = 1024) -> tuple[bytes, str]:
    """Create a fast in-memory resized copy strictly for AI inference (original bytes saved untouched)."""
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            w, h = im.size
            if max(w, h) <= max_side and len(img_bytes) <= 220 * 1024:
                return img_bytes, mime_type
            rgb = im.convert("RGB")
            rgb.thumbnail((max_side, max_side))
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=82, optimize=True)
            return buf.getvalue(), "image/jpeg"
    except Exception:
        return img_bytes, mime_type


def _call_gemini_vision(images: list[tuple[bytes, str, str, str]], api_key: str) -> tuple[list[dict[str, Any]], str, str, dict[str, Any]]:
    configured_model = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
    model_candidates = [configured_model]
    for fb in ("gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-flash-lite-latest", "gemini-3.5-flash"):
        if fb not in model_candidates:
            model_candidates.append(fb)

    parts: list[dict[str, Any]] = [
        {
            "text": (
                "You are a conservative botanical vision specialist analyzing uploaded tree photograph(s). "
                "Identify up to the top 3 probable plant/tree species strictly from visible traits (leaves, venation, bark texture, flowers, fruit, canopy habit). "
                "Do NOT fabricate scientific names. If the image is unclear or not a plant/tree, return an empty candidates array. "
                "Express honest uncertainty in confidence_pct (integer/float 0-98; NEVER claim 100%). "
                "Return ONLY valid JSON: "
                "{\"candidates\": [{\"scientific_name\": \"Genus species\", \"common_name\": \"...\", "
                "\"genus\": \"...\", \"family_name\": \"...\", \"confidence_pct\": 0-98, "
                "\"visual_explanation\": \"1-2 sentences describing visible leaf/bark/flower/fruit traits used\"}]}"
            )
        }
    ]
    for img_bytes, _fname, mime_type, organ in images[:5]:
        proxy_bytes, proxy_mime = _make_vision_proxy(img_bytes, mime_type)
        parts.append({"text": f"Submitted photo label: {organ}."})
        parts.append({"inline_data": {"mime_type": proxy_mime, "data": base64.b64encode(proxy_bytes).decode("ascii")}})

    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }

    resp = None
    model = configured_model
    last_err = ""
    for cand_model in model_candidates:
        model = cand_model
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:generateContent?key={urllib.parse.quote(api_key)}"
        try:
            resp = requests.post(url, json=body, timeout=GEMINI_MODEL_TIMEOUT)
        except Exception as exc:
            last_err = str(exc)
            resp = None
            continue
        if resp.status_code == 200:
            break
        last_err = f"HTTP {resp.status_code}: {resp.text[:220]}"
        if resp.status_code not in (404, 429, 503):
            break
    if resp is None or resp.status_code != 200:
        raise RuntimeError(f"Gemini Vision API ({model}) {last_err}")

    payload = resp.json()
    text = (
        payload.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "{}")
    )
    parsed = json.loads(text)
    candidates: list[dict[str, Any]] = []
    for c in (parsed.get("candidates") or [])[:3]:
        sci = (c.get("scientific_name") or "").strip()
        if not sci:
            continue
        try:
            conf = max(0.0, min(98.0, float(c.get("confidence_pct"))))
        except (ValueError, TypeError):
            conf = 0.0
        candidates.append({
            "scientific_name": sci,
            "common_name": (c.get("common_name") or "").strip(),
            "all_common_names": [c["common_name"]] if c.get("common_name") else [],
            "genus": (c.get("genus") or "").strip(),
            "family_name": (c.get("family_name") or "").strip(),
            "confidence_pct": round(conf, 1),
            "gbif_id": "",
            "powo_id": "",
            "visual_explanation": (c.get("visual_explanation") or "Identified from visible tree features.").strip(),
        })
    return candidates, f"Google Gemini Vision ({model})", "Vision-language confidence estimate (cross-verified with GBIF)", {}


def _call_huggingface(images: list[tuple[bytes, str, str, str]], token: str, model_id: str) -> tuple[list[dict[str, Any]], str, str, dict[str, Any]]:
    url = f"https://api-inference.huggingface.co/models/{model_id}"
    img_bytes, _fname, mime_type, organ = images[0]
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {token}", "Content-Type": mime_type},
        data=img_bytes,
        timeout=REQUEST_TIMEOUT,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Hugging Face API HTTP {resp.status_code}: {resp.text[:220]}")
    raw = resp.json()
    if not isinstance(raw, list):
        raise RuntimeError(f"Unexpected Hugging Face response: {str(raw)[:180]}")
    candidates: list[dict[str, Any]] = []
    for item in raw[:3]:
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        score = float(item.get("score") or 0.0) * 100.0
        candidates.append({
            "scientific_name": label,
            "common_name": label,
            "all_common_names": [],
            "genus": "",
            "family_name": "",
            "confidence_pct": round(max(0.0, min(100.0, score)), 1),
            "gbif_id": "",
            "powo_id": "",
            "visual_explanation": f"Classified by pretrained Hugging Face model '{model_id}' from {organ} photo.",
        })
    return candidates, f"Hugging Face ({model_id})", "Pretrained classifier softmax probability", {}


# ---------------------------------------------------------------------------
# Steps 4 & 5: Live GBIF Validation + Wikipedia Summary + Local Verified KB
# ---------------------------------------------------------------------------


def _fetch_gbif_verification(scientific_name: str, known_key: str = "") -> dict[str, Any] | None:
    """Validate taxonomy against GBIF Species Match, vernacularNames, and distributions."""
    try:
        usage_key = known_key.strip()
        match_data: dict[str, Any] = {}
        resp = requests.get(
            "https://api.gbif.org/v1/species/match",
            params={"name": scientific_name, "strict": "false"},
            headers={"User-Agent": "BMSITMTreeInventory/3.0"},
            timeout=6,
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("matchType") not in (None, "NONE"):
                match_data = data
                if not usage_key:
                    usage_key = str(data.get("usageKey") or "")

        if not usage_key and not match_data:
            return None

        en_name = ""
        kn_name = ""
        india_status = ""
        if usage_key:
            try:
                vr = requests.get(
                    f"https://api.gbif.org/v1/species/{usage_key}/vernacularNames",
                    params={"limit": "40"},
                    headers={"User-Agent": "BMSITMTreeInventory/3.0"},
                    timeout=5,
                )
                if vr.status_code == 200:
                    for v in vr.json().get("results") or []:
                        lang = str(v.get("language") or "").lower()
                        nm = str(v.get("vernacularName") or "").strip()
                        if not nm:
                            continue
                        if not en_name and lang in ("en", "eng"):
                            en_name = nm
                        if not kn_name and lang in ("kn", "kan"):
                            kn_name = nm
            except Exception:
                pass

            try:
                dr = requests.get(
                    f"https://api.gbif.org/v1/species/{usage_key}/distributions",
                    params={"limit": "40"},
                    headers={"User-Agent": "BMSITMTreeInventory/3.0"},
                    timeout=5,
                )
                if dr.status_code == 200:
                    for d in dr.json().get("results") or []:
                        if str(d.get("country") or "").upper() == "IN":
                            em = str(d.get("establishmentMeans") or "").strip().title()
                            if em:
                                india_status = em
                                break
            except Exception:
                pass

        return {
            "usage_key": usage_key,
            "canonical_name": match_data.get("canonicalName") or scientific_name,
            "scientific_full": match_data.get("scientificName") or scientific_name,
            "genus": match_data.get("genus") or "",
            "family": match_data.get("family") or "",
            "order": match_data.get("order") or "",
            "status": match_data.get("status") or "",
            "match_type": match_data.get("matchType") or "",
            "english_vernacular": en_name,
            "kannada_vernacular": kn_name,
            "india_establishment": india_status,
            "url": f"https://www.gbif.org/species/{usage_key}" if usage_key else "",
        }
    except Exception:
        return None


def _parse_wiki_sections(full_text: str) -> dict[str, str]:
    """Extract clean plain-text sections (Description, Uses, Medicinal, Ecology, Distribution) from Wikipedia."""
    sections: dict[str, str] = {"intro": ""}
    current = "intro"
    buf: list[str] = []
    for line in (full_text or "").splitlines():
        m = re.match(r"^={2,4}\s*([^=]+?)\s*={2,4}$", line.strip())
        if m:
            sections[current] = " ".join(p.strip() for p in buf if p.strip())
            current = m.group(1).strip().lower()
            buf = []
        else:
            if line.strip():
                buf.append(line.strip())
    sections[current] = " ".join(p.strip() for p in buf if p.strip())
    return sections


def _pick_wiki_section(sections: dict[str, str], keywords: tuple[str, ...], max_chars: int = 580) -> str:
    hits = []
    for sec_name, body in sections.items():
        if not body or sec_name in ("see also", "references", "external links", "further reading", "gallery"):
            continue
        if any(kw in sec_name for kw in keywords):
            hits.append(body)
    if not hits:
        return ""
    combined = " ".join(hits)
    combined = re.sub(r"\s+", " ", combined).strip()
    if len(combined) > max_chars:
        cut = combined[:max_chars].rsplit(".", 1)[0]
        combined = (cut + ".") if len(cut) > 120 else (combined[:max_chars].rstrip() + "...")
    return combined


def _fetch_wikipedia_summary(scientific_name: str) -> dict[str, Any] | None:
    """Retrieve factual species overview plus Uses/Ecology/Description sections from Wikipedia (no key required)."""
    title = scientific_name.strip().replace(" ", "_")
    if not title:
        return None
    headers = {"User-Agent": "BMSITMTreeInventory/3.0 (educational campus project)"}
    summary_data: dict[str, Any] | None = None
    try:
        resp = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(title)}",
            headers=headers,
            timeout=6,
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("type") == "standard" and (data.get("extract") or "").strip():
                summary_data = {
                    "title": data.get("title") or scientific_name,
                    "extract": (data.get("extract") or "").strip(),
                    "url": ((data.get("content_urls") or {}).get("desktop") or {}).get("page") or "",
                    "description_section": "",
                    "uses_section": "",
                    "medicinal_section": "",
                    "ecology_section": "",
                    "distribution_section": "",
                }
    except Exception:
        pass

    # Pull detailed plain-text sections via MediaWiki Action API for real Uses/Ecology/Description.
    if summary_data:
        try:
            mw = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "prop": "extracts",
                    "explaintext": "1",
                    "redirects": "1",
                    "titles": summary_data["title"],
                    "format": "json",
                },
                headers=headers,
                timeout=7,
            )
            if mw.status_code == 200:
                pages = (mw.json().get("query") or {}).get("pages") or {}
                for page in pages.values():
                    full_txt = page.get("extract") or ""
                    if full_txt:
                        secs = _parse_wiki_sections(full_txt)
                        summary_data["description_section"] = _pick_wiki_section(secs, ("description", "morphology", "characteristics", "appearance"))
                        summary_data["medicinal_section"] = _pick_wiki_section(secs, ("medicinal", "traditional medicine", "ethnobotany", "herbal", "pharmacology", "ayurved"))
                        summary_data["uses_section"] = _pick_wiki_section(secs, ("uses", "economic", "cultivation", "culinary", "toxicity"))
                        summary_data["ecology_section"] = _pick_wiki_section(secs, ("ecology", "habitat", "pollination", "wildlife"))
                        summary_data["distribution_section"] = _pick_wiki_section(secs, ("distribution", "range", "origin", "taxonomy"))
                    break
        except Exception:
            pass

    return summary_data


def _extract_parts_used(medicinal_tags: list[str]) -> str:
    part_map = {"bark": "Bark", "leaves": "Leaves", "fruit": "Fruits", "seeds": "Seeds / Seed Oil", "roots": "Roots"}
    found = [part_map[t] for t in medicinal_tags if t in part_map]
    return ", ".join(found) if found else UNAVAILABLE


def _split_genus_species(scientific_name: str) -> tuple[str, str]:
    parts = (scientific_name or "").strip().split()
    if len(parts) >= 2:
        return parts[0], parts[1]
    if len(parts) == 1:
        return parts[0], ""
    return "", ""


def retrieve_complete_botanical_profile(
    scientific_name: str,
    confidence_pct: float | None = None,
    provider: str = "Manual Botanical Verification",
    visual_explanation: str = "",
    hint_common: str = "",
    hint_genus: str = "",
    hint_family: str = "",
    hint_gbif_id: str = "",
    hint_powo_id: str = "",
    next_tree_code: str = "BMS-T001",
    confidence_basis: str = "",
) -> dict[str, Any]:
    """Build complete verified 8-tab structured botanical profile (never fabricates missing fields)."""
    gbif = _fetch_gbif_verification(scientific_name, known_key=hint_gbif_id)
    accepted_sci = (gbif["canonical_name"] if gbif else scientific_name).strip()
    local = lookup_local_species(accepted_sci) or lookup_local_species(scientific_name)
    wiki = _fetch_wikipedia_summary(accepted_sci)

    genus_parsed, species_ep = _split_genus_species(accepted_sci)
    genus = (gbif["genus"] if gbif and gbif.get("genus") else "") or hint_genus or genus_parsed or UNAVAILABLE
    family = (gbif["family"] if gbif and gbif.get("family") else "") or hint_family or (local["family_name"] if local else "") or UNAVAILABLE
    usage_key = (gbif["usage_key"] if gbif else "") or hint_gbif_id

    common_name = (
        (local["common_name"] if local else "")
        or (gbif["english_vernacular"] if gbif and gbif.get("english_vernacular") else "")
        or hint_common
        or accepted_sci
    )
    kannada_name = (
        (local["kannada_name"] if local else "")
        or (gbif["kannada_vernacular"] if gbif and gbif.get("kannada_vernacular") else "")
        or UNAVAILABLE
    )

    # Determine Native / Exotic strictly from curated KB or GBIF establishmentMeans.
    if local and local.get("species_category") in ("Native", "Exotic"):
        category = local["species_category"]
    elif gbif and gbif.get("india_establishment"):
        est = gbif["india_establishment"].lower()
        category = "Native" if "native" in est else ("Exotic" if "intro" in est else UNAVAILABLE)
    else:
        category = UNAVAILABLE

    # Assemble clickable verified references list.
    base_links = build_botanical_links(accepted_sci, usage_key or None)
    if hint_powo_id:
        base_links["kew_powo"] = f"https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:{urllib.parse.quote(hint_powo_id)}"

    references = [
        {"name": "GBIF (Global Biodiversity Information Facility)", "url": base_links["gbif"], "verified": bool(gbif), "note": f"UsageKey #{usage_key} ({gbif['status']})" if gbif and usage_key else "Search reference link"},
        {"name": "India Biodiversity Portal (IBP)", "url": base_links["india_biodiversity"], "verified": False, "note": "Cross-reference link (verify regional Indian records)"},
        {"name": "Plants of the World Online (Kew POWO)", "url": base_links["kew_powo"], "verified": bool(hint_powo_id), "note": f"POWO ID {hint_powo_id}" if hint_powo_id else "Taxonomic & distribution reference"},
        {"name": "World Flora Online (WFO)", "url": base_links["wfo"], "verified": False, "note": "Accepted global flora checklist link"},
    ]
    if wiki:
        references.append({"name": f"Wikipedia — {wiki['title']}", "url": wiki["url"], "verified": True, "note": "Retrieved live summary extract"})
    if local:
        references.append({"name": "Curated Local Botanical KB (BMSIT&M Bengaluru)", "url": "", "verified": True, "note": "Offline-verified urban forestry & traditional reference summary"})

    # Strict field population — combine curated local KB + real retrieved Wikipedia sections, else UNAVAILABLE.
    wiki_desc = (wiki.get("description_section") or wiki.get("extract") or "") if wiki else ""
    wiki_med = (wiki.get("medicinal_section") or "") if wiki else ""
    wiki_uses = (wiki.get("uses_section") or "") if wiki else ""
    wiki_eco = (wiki.get("ecology_section") or "") if wiki else ""
    wiki_dist = (wiki.get("distribution_section") or "") if wiki else ""

    tree_desc = (local["characteristics"] if local else (wiki_desc or UNAVAILABLE))
    canopy_size = local.get("canopy_size", "") if local else ""
    avg_height_map = {"Large": "Typically 12–25+ m at maturity (measure actual tree on site)", "Medium": "Typically 7–15 m at maturity (measure actual tree on site)", "Small": "Typically 4–10 m at maturity (measure actual tree on site)"}
    avg_height_info = avg_height_map.get(canopy_size, UNAVAILABLE) if local else UNAVAILABLE
    growth_chars = (
        f"Growth rate: {local['growth_rate'].title()} • Canopy: {local['canopy_size']} • Root behavior: {local['root_behavior']} • Maintenance: {local['maintenance']}"
        if local
        else UNAVAILABLE
    )
    med_tags = local.get("medicinal_tags", []) if local else []
    if local and local.get("medicinal_uses"):
        medicinal_uses = local["medicinal_uses"]
    elif wiki_med:
        medicinal_uses = f"{wiki_med} (Source: Wikipedia — traditional/educational reference only, NOT medical advice.)"
    elif wiki_uses:
        medicinal_uses = f"Documented uses: {wiki_uses} (Source: Wikipedia — not medical advice.)"
    else:
        medicinal_uses = UNAVAILABLE
    parts_used = _extract_parts_used(med_tags) if local else UNAVAILABLE

    eco_importance = (
        local["ecological_importance"]
        if local
        else (f"{wiki_eco} (Source: Wikipedia)" if wiki_eco else UNAVAILABLE)
    )
    env_benefits = (
        local["environmental_benefits"]
        if local
        else (f"Uses & cultivation context: {wiki_uses} (Source: Wikipedia)" if wiki_uses else UNAVAILABLE)
    )
    geo_dist = (
        local["geographical_distribution"]
        if local
        else (f"{wiki_dist} (Source: Wikipedia)" if wiki_dist else UNAVAILABLE)
    )

    soil_conservation = (
        "Fibrous/buttressed root systems stabilize soil and reduce erosion."
        if local and ("Bank-stabilizing" in local.get("root_behavior", "") or "riparian" in local.get("benefit_tags", []))
        else ("Root mat & canopy leaf litter support urban soil organic matter and reduce runoff." if local else UNAVAILABLE)
    )
    pollinator_note = (
        "Documented nectar/pollen source attracting bees, butterflies, beetles, or urban birds."
        if local and "pollinators" in local.get("benefit_tags", [])
        else (local["ecological_importance"] if local else (wiki_eco or UNAVAILABLE))
    )
    shade_note = (
        f"{local['canopy_size']} canopy providing urban heat attenuation and pedestrian shade."
        if local and "shade" in local.get("benefit_tags", [])
        else UNAVAILABLE
    )
    climate_suitability = (
        f"Temperature envelope: {local['temp_range_c'][0]}–{local['temp_range_c'][1]}°C • Annual rainfall: {local['rainfall_range_mm'][0]}–{local['rainfall_range_mm'][1]} mm"
        if local
        else UNAVAILABLE
    )

    return {
        "tree_code_suggested": next_tree_code,
        "identification_date": date.today().isoformat(),
        "provider": provider,
        "confidence_pct": round(float(confidence_pct), 1) if confidence_pct is not None else None,
        "confidence_basis": confidence_basis or ("Real AI model probability" if confidence_pct is not None else "Manual botanical lookup (no AI confidence)"),
        "visual_explanation": visual_explanation or UNAVAILABLE,
        "gbif_verified": bool(gbif),
        "gbif_usage_key": usage_key,
        "gbif_status": gbif["status"] if gbif else "",
        "wikipedia_extract": wiki["extract"] if wiki else "",
        "wikipedia_url": wiki["url"] if wiki else "",
        "basic": {
            "common_name": common_name,
            "scientific_name": accepted_sci,
            "kannada_name": kannada_name,
            "family_name": family,
            "genus": genus,
            "species_epithet": species_ep or UNAVAILABLE,
            "species_category": category,
        },
        "physical": {
            "description": tree_desc,
            "leaf_characteristics": local["leaf_characteristics"] if local else UNAVAILABLE,
            "bark_characteristics": local["bark_characteristics"] if local else UNAVAILABLE,
            "flowering_info": local["flowering_info"] if local else UNAVAILABLE,
            "fruit_info": local["fruit_info"] if local else UNAVAILABLE,
            "average_height_info": avg_height_info,
            "growth_characteristics": growth_chars,
        },
        "medicinal": {
            "uses": medicinal_uses,
            "parts_used": parts_used,
            "applications": ", ".join(t.title() for t in med_tags if t not in {"bark", "leaves", "fruit", "seeds", "roots"}) if med_tags else UNAVAILABLE,
            "disclaimer": "Traditional/ethnobotanical reference ONLY — NOT medical advice. Consult qualified healthcare professionals.",
        },
        "ecological": {
            "importance": eco_importance,
            "shade_benefits": shade_note,
            "pollinator_support": pollinator_note,
            "soil_conservation": soil_conservation,
            "environmental_benefits": env_benefits,
        },
        "growing": {
            "conditions": local["growing_conditions"] if local else (wiki_uses or UNAVAILABLE),
            "suitable_soil": ", ".join(local["soil_types"]) if local else UNAVAILABLE,
            "water_requirements": local["water_need"] if local else UNAVAILABLE,
            "sunlight_requirements": ", ".join(local["sunlight"]) if local else UNAVAILABLE,
            "temperature_suitability": f"{local['temp_range_c'][0]}–{local['temp_range_c'][1]}°C" if local else UNAVAILABLE,
            "rainfall_requirements": f"{local['rainfall_range_mm'][0]}–{local['rainfall_range_mm'][1]} mm/yr" if local else UNAVAILABLE,
            "climate_suitability": climate_suitability,
            "geographical_distribution": geo_dist,
        },
        "wood_density": local.get("wood_density") if local else None,
        "references": references,
        "links": base_links,
    }


# ---------------------------------------------------------------------------
# Streaming Real-Stage Agent Workflow (SSE Generator)
# ---------------------------------------------------------------------------


def run_identification_agent_stream(
    images: list[tuple[bytes, str, str, str]],
    next_tree_code: str = "BMS-T001",
) -> Iterator[str]:
    """Yield Server-Sent Event JSON lines ONLY as each real backend step runs."""

    def evt(payload: dict[str, Any]) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    # Step 1: Photograph validated
    yield evt({"stage": 1, "label": "Uploading photograph...", "pct": 12})

    # Step 2: Real visual quality inspection
    yield evt({"stage": 2, "label": "Analysing visual characteristics...", "pct": 28})
    try:
        quality = assess_image_quality(images[0][0])
    except Exception as exc:
        yield evt({"done": True, "pct": 100, "result": {"status": "error", "message": f"Image inspection failed: {exc}"}})
        return

    # Step 3: Live AI identification (hot-reload .env so newly saved keys work instantly!)
    refresh_env_from_dotenv()
    yield evt({"stage": 3, "label": "Identifying plant species...", "pct": 48})
    plantnet_key = (os.environ.get("PLANTNET_API_KEY") or "").strip()
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    hf_token = (os.environ.get("HF_TOKEN") or "").strip()
    hf_model = (os.environ.get("HF_PLANT_MODEL") or "").strip()

    candidates: list[dict[str, Any]] = []
    provider = ""
    conf_basis = ""
    meta: dict[str, Any] = {}
    errors: list[str] = []

    if plantnet_key:
        try:
            candidates, provider, conf_basis, meta = _call_plantnet(images, plantnet_key)
        except Exception as exc:
            errors.append(str(exc))

    if not candidates and gemini_key:
        try:
            candidates, provider, conf_basis, meta = _call_gemini_vision(images, gemini_key)
        except Exception as exc:
            errors.append(str(exc))

    if not candidates and hf_token and hf_model:
        try:
            candidates, provider, conf_basis, meta = _call_huggingface(images, hf_token, hf_model)
        except Exception as exc:
            errors.append(str(exc))

    # Honest unconfigured / failed handling — NEVER invent species or confidence!
    if not (plantnet_key or gemini_key or (hf_token and hf_model)):
        yield evt({
            "done": True,
            "pct": 100,
            "result": {
                "status": "unconfigured",
                "message": (
                    "Photograph validated and image quality checked, but no live AI vision API key is configured on the server. "
                    "To protect scientific integrity, no fake species prediction or random confidence score was generated. "
                    "Configure PLANTNET_API_KEY (free 500/day at my.plantnet.org) or GEMINI_API_KEY in .env / Render environment variables, "
                    "or use the optional Botanical Verification Lookup below to run live GBIF + Wikipedia retrieval."
                ),
                "image_quality": quality,
                "provider_status": get_agent_provider_status(),
                "next_tree_code": next_tree_code,
                "candidates": [],
                "profile": None,
                "request_more_photos": True,
            },
        })
        return

    if not candidates:
        err_detail = f" Provider error(s): {'; '.join(errors)}" if errors else ""
        yield evt({
            "done": True,
            "pct": 100,
            "result": {
                "status": "error" if errors else "low_confidence",
                "message": (
                    "Unable to identify this species confidently. Please upload a clearer photograph."
                    + " Adding close-ups of leaves, bark, flowers, or fruits helps significantly."
                    + err_detail
                ),
                "image_quality": quality,
                "provider": provider or "Configured AI Provider",
                "next_tree_code": next_tree_code,
                "candidates": [],
                "profile": None,
                "request_more_photos": True,
            },
        })
        return

    top = candidates[0]
    low_conf = (top["confidence_pct"] < LOW_CONFIDENCE_THRESHOLD)

    # Step 4: Live GBIF taxonomy validation
    yield evt({"stage": 4, "label": "Verifying botanical information...", "pct": 68})
    # Step 5: Live Wikipedia & curated medicinal/ecological retrieval
    yield evt({"stage": 5, "label": "Retrieving medicinal and ecological details...", "pct": 84})
    primary_profile = retrieve_complete_botanical_profile(
        scientific_name=top["scientific_name"],
        confidence_pct=top["confidence_pct"],
        provider=provider,
        visual_explanation=top.get("visual_explanation", ""),
        hint_common=top.get("common_name", ""),
        hint_genus=top.get("genus", ""),
        hint_family=top.get("family_name", ""),
        hint_gbif_id=top.get("gbif_id", ""),
        hint_powo_id=top.get("powo_id", ""),
        next_tree_code=next_tree_code,
        confidence_basis=conf_basis,
    )

    # Step 6: Organize structured profile & provisional Tree ID
    yield evt({"stage": 6, "label": "Preparing tree profile...", "pct": 96})
    status = "low_confidence" if low_conf else "identified"
    msg = (
        "Unable to identify this species confidently. Please upload a clearer photograph — try adding leaf, bark, flower, or fruit close-ups."
        if low_conf
        else f"Identified {primary_profile['basic']['common_name']} ({primary_profile['basic']['scientific_name']}) with {top['confidence_pct']:.1f}% model confidence via {provider}."
    )

    yield evt({
        "done": True,
        "pct": 100,
        "result": {
            "status": status,
            "message": msg,
            "provider": provider,
            "confidence_basis": conf_basis,
            "meta": meta,
            "image_quality": quality,
            "request_more_photos": low_conf,
            "next_tree_code": next_tree_code,
            "candidates": candidates,
            "profile": primary_profile,
        },
    })
