"""AI-Based Tree Identification & Reliable Botanical Verification Service.

Design principles:
  - Zero fabricated predictions or imaginary botanical facts.
  - Primary AI provider: Pl@ntNet Identify API (free tier, 500 req/day with PLANTNET_API_KEY).
  - Optional secondary AI provider: Google Gemini Vision API (GEMINI_API_KEY).
  - Live botanical taxonomy verification: GBIF Species Match API (free, no API key required).
  - Direct cross-verification links to GBIF, India Biodiversity Portal, Kew POWO, and World Flora Online.
  - Never assumes tree health status or physical measurements (girth/height) from species ID.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.parse
from typing import Any

import requests

# ---------------------------------------------------------------------------
# Curated, Scientifically Documented Reference Knowledge Base (Bengaluru / India)
# ---------------------------------------------------------------------------
# Only well-established botanical facts are included. Any undocumented field is
# explicitly marked rather than invented.

VERIFIED_SPECIES_KB: dict[str, dict[str, Any]] = {
    "ficus religiosa": {
        "common_name": "Peepal / Sacred Fig",
        "scientific_name": "Ficus religiosa",
        "kannada_name": "ಅರಳಿ ಮರ (Arali Mara)",
        "family_name": "Moraceae",
        "species_category": "Native",
        "characteristics": "Large deciduous-to-semi-evergreen fig with broad fluted trunk, pale grey bark, and heart-shaped leaves tapering into long drip tips.",
        "ecological_importance": "Keystone habitat tree supporting fig wasps, bats, hornbills, and urban birds; high root stability along open avenues.",
        "medicinal_uses": "Traditionally used in Ayurveda (bark, leaves, and fruit studied for astringent, anti-inflammatory, and antimicrobial properties).",
        "environmental_benefits": "High Air Pollution Tolerance Index (APTI); traps airborne PM2.5 particulate dust and releases sustained oxygen.",
    },
    "azadirachta indica": {
        "common_name": "Neem",
        "scientific_name": "Azadirachta indica",
        "kannada_name": "ಬೇವಿನ ಮರ (Bevina Mara)",
        "family_name": "Meliaceae",
        "species_category": "Medicinal",
        "characteristics": "Fast-growing evergreen tree with pinnate serrated leaflets, rough fissured brown bark, and small fragrant white flower panicles.",
        "ecological_importance": "Drought-tolerant native avenue tree providing year-round shade, nectar for pollinators, and natural pest suppression.",
        "medicinal_uses": "Leaves, bark, and seed oil contain azadirachtin and nimbin; documented antimicrobial, antifungal, and dermatological uses.",
        "environmental_benefits": "High APTI urban bio-filter; tolerates heat, vehicle exhaust, and dry soils while cooling pavements.",
    },
    "samanea saman": {
        "common_name": "Rain Tree",
        "scientific_name": "Samanea saman",
        "kannada_name": "ಮಳೆ ಮರ (Male Mara)",
        "family_name": "Fabaceae",
        "species_category": "Exotic",
        "characteristics": "Massive umbrella-crowned tree (native to Central/South America) with bipinnate leaves that fold at dusk and pink powder-puff blossoms.",
        "ecological_importance": "Nitrogen-fixing legume supporting epiphytes and providing expansive roosting/nesting canopy in large urban parks.",
        "medicinal_uses": "Leaf and bark extracts studied in traditional herbal medicine for mild antimicrobial activity; primarily cultivated for shade.",
        "environmental_benefits": "Very high shade index and evapotranspiration cooling; stores substantial carbon in large mature trunks.",
    },
    "pongamia pinnata": {
        "common_name": "Pongamia / Indian Beech",
        "scientific_name": "Pongamia pinnata",
        "kannada_name": "ಹೊಂಗೆ ಮರ (Honge Mara)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Medium evergreen tree with glossy imparipinnate leaves, purplish-white pea-like flowers, and woody oblong seed pods.",
        "ecological_importance": "Nitrogen-fixing native staple across Bengaluru avenues; tolerant of compacted urban soil and periodic drought.",
        "medicinal_uses": "Seed oil (karanja oil) has documented traditional topical uses for skin disorders and is used as a biofuel feedstock.",
        "environmental_benefits": "High APTI rating; smooth glossy leaves capture roadside particulate pollution effectively.",
    },
    "saraca asoca": {
        "common_name": "Ashoka",
        "scientific_name": "Saraca asoca",
        "kannada_name": "ಅಶೋಕ ಮರ (Ashoka Mara)",
        "family_name": "Fabaceae",
        "species_category": "Medicinal",
        "characteristics": "Small-to-medium evergreen tree with drooping glossy lanceolate leaves and dense orange-crimson fragrant flower clusters.",
        "ecological_importance": "Understory shade tree attracting butterflies, sunbirds, and bees; listed as Vulnerable (IUCN) in the wild.",
        "medicinal_uses": "Bark is widely documented in Ayurvedic pharmacopoeia (Ashokarishta) for gynecological and astringent applications.",
        "environmental_benefits": "Well-suited to shaded moist courtyards; improves microclimate humidity and supports native biodiversity.",
    },
    "syzygium cumini": {
        "common_name": "Jamun / Black Plum",
        "scientific_name": "Syzygium cumini",
        "kannada_name": "ನೇರಳೆ ಮರ (Nerale Mara)",
        "family_name": "Myrtaceae",
        "species_category": "Native",
        "characteristics": "Large evergreen tree with dense oval leathery leaves, pale flaky bark, and dark purple edible berry clusters.",
        "ecological_importance": "Important urban fruit source for bats, mynas, koels, and squirrels; provides deep evergreen shade.",
        "medicinal_uses": "Seeds and bark contain jamboline and polyphenols; studied for glycemic/antidiabetic and antioxidant support.",
        "environmental_benefits": "Strong carbon sink with good heat and drought tolerance across Deccan red soils.",
    },
    "ficus benghalensis": {
        "common_name": "Banyan",
        "scientific_name": "Ficus benghalensis",
        "kannada_name": "ಆಲದ ಮರ (Alada Mara)",
        "family_name": "Moraceae",
        "species_category": "Native",
        "characteristics": "Massive evergreen fig with broad leathery ovate leaves, thick spreading limbs, and aerial prop roots descending into secondary trunks.",
        "ecological_importance": "India's national tree; keystone ecological anchor hosting diverse birds, bats, epiphytes, and insect guilds.",
        "medicinal_uses": "Latex, aerial roots, and bark are traditionally used in Ayurveda for astringent, wound-care, and anti-inflammatory preparations.",
        "environmental_benefits": "Very high APTI dust-retention canopy, exceptional oxygen production, and broad microclimate cooling.",
    },
    "delonix regia": {
        "common_name": "Gulmohar / Royal Poinciana",
        "scientific_name": "Delonix regia",
        "kannada_name": "ಕೃಷ್ಣಚೂಡಾ (Krishnachuda)",
        "family_name": "Fabaceae",
        "species_category": "Exotic",
        "characteristics": "Wide umbrella-shaped tree (native to Madagascar) with feathery bipinnate foliage, bright scarlet-orange summer blooms, and long flat pods.",
        "ecological_importance": "Provides seasonal nectar for bees and sunbirds; note shallow wide roots can lift narrow pavements.",
        "medicinal_uses": "Limited scientifically documented medicinal use; primarily grown as an ornamental flowering avenue tree.",
        "environmental_benefits": "Broad summer shade canopy mitigating heat-island effects in wide open spaces.",
    },
    "tamarindus indica": {
        "common_name": "Tamarind",
        "scientific_name": "Tamarindus indica",
        "kannada_name": "ಹುಣಸೆ ಮರ (Hunase Mara)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Long-lived evergreen tree with dense spreading crown, rough dark grey bark, feathery pinnate leaves, and brown acidic fruit pods.",
        "ecological_importance": "Supports urban wildlife, roosting birds, and long-term carbon storage over centuries.",
        "medicinal_uses": "Fruit pulp is rich in tartaric acid, antioxidants, and fiber; documented digestive and culinary uses.",
        "environmental_benefits": "High drought resilience and windbreak durability; provides dense cooling shade.",
    },
    "michelia champaca": {
        "common_name": "Champaca / Sampige",
        "scientific_name": "Magnolia champaca",
        "kannada_name": "ಸಂಪಿಗೆ ಮರ (Sampige Mara)",
        "family_name": "Magnoliaceae",
        "species_category": "Native",
        "characteristics": "Medium-to-tall evergreen tree with smooth grey bark, glossy lance-shaped leaves, and strongly fragrant golden-orange petals.",
        "ecological_importance": "Attracts beetles, bees, and garden birds; traditional heritage tree of Bengaluru.",
        "medicinal_uses": "Essential oils and bark extracts studied for anti-inflammatory and aromatic therapeutic properties.",
        "environmental_benefits": "Ideal for shaded courtyards and pedestrian walkways; moderate compact root spread.",
    },
    "magnolia champaca": {
        "common_name": "Champaca / Sampige",
        "scientific_name": "Magnolia champaca",
        "kannada_name": "ಸಂಪಿಗೆ ಮರ (Sampige Mara)",
        "family_name": "Magnoliaceae",
        "species_category": "Native",
        "characteristics": "Medium-to-tall evergreen tree with smooth grey bark, glossy lance-shaped leaves, and strongly fragrant golden-orange petals.",
        "ecological_importance": "Attracts beetles, bees, and garden birds; traditional heritage tree of Bengaluru.",
        "medicinal_uses": "Essential oils and bark extracts studied for anti-inflammatory and aromatic therapeutic properties.",
        "environmental_benefits": "Ideal for shaded courtyards and pedestrian walkways; moderate compact root spread.",
    },
    "terminalia arjuna": {
        "common_name": "Arjun Tree",
        "scientific_name": "Terminalia arjuna",
        "kannada_name": "ಹೊಳೆಮತ್ತಿ (Holematti)",
        "family_name": "Combretaceae",
        "species_category": "Native",
        "characteristics": "Tall riparian tree with buttressed trunk, smooth pinkish-grey flaking bark, oblong leaves, and winged woody fruits.",
        "ecological_importance": "Stabilizes seasonal drainage channels, lake edges, and waterlogged soils against erosion.",
        "medicinal_uses": "Bark is extensively studied in cardiology/Ayurveda for antioxidant and cardioprotective flavonoids.",
        "environmental_benefits": "Flood-tolerant urban bio-filter ideal for low-lying stormwater basins.",
    },
    "mimusops elengi": {
        "common_name": "Bakula / Spanish Cherry",
        "scientific_name": "Mimusops elengi",
        "kannada_name": "ಪಗಡೆ ಮರ (Pagade Mara)",
        "family_name": "Sapotaceae",
        "species_category": "Native",
        "characteristics": "Dense rounded evergreen tree with wavy glossy leaves, star-shaped fragrant cream flowers, and orange-red oval berries.",
        "ecological_importance": "Provides year-round nesting shelter and fruit for urban songbirds.",
        "medicinal_uses": "Bark and flowers have documented traditional astringent and oral-care uses.",
        "environmental_benefits": "Compact urban shade crown suited to courtyards and avenues with limited clearance.",
    },
    "bauhinia purpurea": {
        "common_name": "Butterfly Tree / Purple Orchid Tree",
        "scientific_name": "Bauhinia purpurea",
        "kannada_name": "ಬಸವನಪಾದ (Basavanapada)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Small-to-medium deciduous tree with bilobed 'camel-foot' leaves and fragrant purple-pink orchid-like blooms.",
        "ecological_importance": "Strong nectar source for butterflies, honeybees, and urban sunbirds.",
        "medicinal_uses": "Bark and leaves traditionally studied for astringent and anti-inflammatory properties.",
        "environmental_benefits": "Provides dappled shade and tolerates urban heat and moderate pollution.",
    },
    "phyllanthus emblica": {
        "common_name": "Indian Gooseberry / Amla",
        "scientific_name": "Phyllanthus emblica",
        "kannada_name": "ನೆಲ್ಲಿ ಮರ (Nelli Mara)",
        "family_name": "Phyllanthaceae",
        "species_category": "Medicinal",
        "characteristics": "Small-to-medium deciduous tree with feathery foliage, mottled flaking bark, and pale green tart spherical fruits.",
        "ecological_importance": "Supports urban frugivores and thrives with minimal root disturbance near walkways.",
        "medicinal_uses": "Exceptionally rich in vitamin C, tannins, and polyphenols; well-documented antioxidant and nutritional uses.",
        "environmental_benefits": "Light-filtering courtyard tree adaptable to dry and semi-moist urban soils.",
    },
    "mangifera indica": {
        "common_name": "Mango",
        "scientific_name": "Mangifera indica",
        "kannada_name": "ಮಾವಿನ ಮರ (Mavina Mara)",
        "family_name": "Anacardiaceae",
        "species_category": "Native",
        "characteristics": "Broad evergreen fruit tree with dense rounded canopy, leathery lance-shaped leaves, and panicles of tiny yellowish flowers.",
        "ecological_importance": "Keystone seasonal food source for birds, bats, bees, and insects.",
        "medicinal_uses": "Fruit, bark, and leaves contain mangiferin with documented antioxidant properties.",
        "environmental_benefits": "Thick evergreen foliage provides deep shade and effective dust interception.",
    },
    "polyalthia longifolia": {
        "common_name": "False Ashoka / Mast Tree",
        "scientific_name": "Monoon longifolium",
        "kannada_name": "ಉದ್ದ ಅಶೋಕ (Udda Ashoka)",
        "family_name": "Annonaceae",
        "species_category": "Native",
        "characteristics": "Tall columnar evergreen tree with drooping wavy-edged lance leaves and narrow pyramidal silhouette.",
        "ecological_importance": "Effective acoustic and dust screen along narrow perimeter walls and roadsides.",
        "medicinal_uses": "Leaf and bark extracts studied for antimicrobial activity; widely planted as an ornamental boundary tree.",
        "environmental_benefits": "Compact horizontal footprint with strong roadside noise and particulate buffering.",
    },
    "cassia fistula": {
        "common_name": "Golden Shower / Indian Laburnum",
        "scientific_name": "Cassia fistula",
        "kannada_name": "ಕಕ್ಕೆ ಮರ (Kakke Mara)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Medium deciduous tree famed for pendulous bright yellow flower racemes and long cylindrical dark brown pods.",
        "ecological_importance": "Seasonal nectar powerhouse for carpenter bees and butterflies.",
        "medicinal_uses": "Fruit pulp and bark have documented traditional mild laxative and skin-care applications.",
        "environmental_benefits": "Drought-tolerant native ornamental adaptable to warm urban microclimates.",
    },
    "jacaranda mimosifolia": {
        "common_name": "Jacaranda",
        "scientific_name": "Jacaranda mimosifolia",
        "kannada_name": "ಜಕರಂದ (Jacaranda)",
        "family_name": "Bignoniaceae",
        "species_category": "Exotic",
        "characteristics": "Medium deciduous tree (native to South America) with fern-like bipinnate leaves and striking blue-violet tubular flowers.",
        "ecological_importance": "Popular ornamental avenue tree in Bengaluru providing nectar for bees during spring bloom.",
        "medicinal_uses": "Limited scientifically documented medicinal use; primarily ornamental.",
        "environmental_benefits": "Moderate shade and urban aesthetic cooling along wide avenues.",
    },
    "spathodea campanulata": {
        "common_name": "African Tulip Tree",
        "scientific_name": "Spathodea campanulata",
        "kannada_name": "ನೀರುಕಾಯಿ ಮರ (Neerukayi Mara)",
        "family_name": "Bignoniaceae",
        "species_category": "Exotic",
        "characteristics": "Fast-growing evergreen/semi-deciduous tree (native to tropical Africa) with large orange-scarlet cup-shaped blossoms.",
        "ecological_importance": "Note: considered invasive in some regions; monitor deadwood risk as timber can be brittle in heavy storms.",
        "medicinal_uses": "Traditional bark preparations studied locally in Africa; primarily ornamental in India.",
        "environmental_benefits": "Fast shade cover, though native alternatives are preferred for urban replanting.",
    },
    "peltophorum pterocarpum": {
        "common_name": "Copper Pod / Yellow Flame Tree",
        "scientific_name": "Peltophorum pterocarpum",
        "kannada_name": "ಹಳದಿ ಗುಲ್ಮೊಹರ್",
        "family_name": "Fabaceae",
        "species_category": "Exotic",
        "characteristics": "Broad evergreen-to-deciduous avenue tree with feathery leaves, bright yellow terminal blooms, and copper-red flat pods.",
        "ecological_importance": "Common urban shade canopy supporting bees and nesting birds across Bengaluru.",
        "medicinal_uses": "Limited documented medicinal use; primarily valued as a street shade tree.",
        "environmental_benefits": "Good heat and roadside dust tolerance with wide shade coverage.",
    },
    "tabebuia rosea": {
        "common_name": "Pink Trumpet Tree",
        "scientific_name": "Tabebuia rosea",
        "kannada_name": "ಪಿಂಕ್ ತಬೆಬುಯಾ",
        "family_name": "Bignoniaceae",
        "species_category": "Exotic",
        "characteristics": "Medium avenue tree (native to Central/South America) with palmately compound leaves and spring pink trumpet blossoms.",
        "ecological_importance": "Seasonal nectar resource for bees and butterflies along Bengaluru boulevards.",
        "medicinal_uses": "Limited documented medicinal use; mainly ornamental.",
        "environmental_benefits": "Moderate shade and urban heat attenuation.",
    },
}


def build_botanical_links(scientific_name: str, gbif_usage_key: str | None = None) -> dict[str, str]:
    """Build direct verification URLs to reliable botanical reference databases."""
    sci = (scientific_name or "").strip()
    encoded = urllib.parse.quote(sci)
    gbif_url = (
        f"https://www.gbif.org/species/{gbif_usage_key}"
        if gbif_usage_key
        else f"https://www.gbif.org/species/search?q={encoded}"
    )
    return {
        "gbif": gbif_url,
        "india_biodiversity": f"https://indiabiodiversity.org/search/index?query={encoded}",
        "kew_powo": f"https://powo.science.kew.org/results?q={encoded}",
        "wfo": f"https://www.worldfloraonline.org/search?query={encoded}",
    }


def lookup_local_species(name: str) -> dict[str, Any] | None:
    """Case-insensitive lookup against our verified local botanical reference KB."""
    key = (name or "").strip().lower()
    if not key:
        return None
    if key in VERIFIED_SPECIES_KB:
        return dict(VERIFIED_SPECIES_KB[key])
    # Partial match on binomial prefix (strips author citations like 'L.' or 'Roxb.')
    parts = key.split()
    if len(parts) >= 2:
        binomial = f"{parts[0]} {parts[1]}"
        if binomial in VERIFIED_SPECIES_KB:
            return dict(VERIFIED_SPECIES_KB[binomial])
    # Check common/Kannada names
    for entry in VERIFIED_SPECIES_KB.values():
        if key in entry["common_name"].lower() or key in entry["kannada_name"].lower():
            return dict(entry)
    return None


def verify_species_with_gbif(scientific_name: str) -> dict[str, Any] | None:
    """Validate taxonomy against GBIF Species Match API (free, no API key needed)."""
    sci = (scientific_name or "").strip()
    if not sci:
        return None
    try:
        resp = requests.get(
            "https://api.gbif.org/v1/species/match",
            params={"name": sci, "strict": "false"},
            headers={"User-Agent": "EcoCanopyUrbanTreeInventory/1.0"},
            timeout=6,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if data.get("matchType") in (None, "NONE"):
            return None
        usage_key = str(data.get("usageKey") or "")
        return {
            "gbif_usage_key": usage_key,
            "scientific_name": data.get("canonicalName") or data.get("scientificName") or sci,
            "family_name": data.get("family") or "",
            "order_name": data.get("order") or "",
            "genus": data.get("genus") or "",
            "status": data.get("status") or "",
            "match_type": data.get("matchType") or "",
            "confidence": data.get("confidence"),
            "gbif_url": f"https://www.gbif.org/species/{usage_key}" if usage_key else "",
        }
    except Exception:
        return None


def search_species_catalog_and_gbif(query: str, limit: int = 8) -> dict[str, Any]:
    """Search verified local reference KB plus live GBIF species suggestions."""
    q = (query or "").strip()
    if not q:
        return {"query": "", "results": [], "gbif_online": False}

    ql = q.lower()
    seen: set[str] = set()
    results: list[dict[str, Any]] = []

    for entry in VERIFIED_SPECIES_KB.values():
        sci = entry["scientific_name"]
        if sci.lower() in seen:
            continue
        hay = " ".join(
            [
                entry["common_name"],
                entry["scientific_name"],
                entry["kannada_name"],
                entry["family_name"],
                entry["species_category"],
            ]
        ).lower()
        if ql in hay:
            seen.add(sci.lower())
            enriched = dict(entry)
            gbif = verify_species_with_gbif(sci) if len(results) < 2 else None
            usage_key = gbif["gbif_usage_key"] if gbif else ""
            if gbif and gbif.get("family_name"):
                enriched["family_name"] = gbif["family_name"]
            enriched["gbif_usage_key"] = usage_key
            enriched["gbif_verified"] = bool(gbif)
            enriched["links"] = build_botanical_links(sci, usage_key)
            enriched["source_label"] = "Verified Local KB + GBIF" if gbif else "Verified Local Botanical KB"
            results.append(enriched)

    gbif_online = False
    try:
        resp = requests.get(
            "https://api.gbif.org/v1/species/suggest",
            params={"q": q, "limit": str(limit), "rank": "SPECIES"},
            headers={"User-Agent": "EcoCanopyUrbanTreeInventory/1.0"},
            timeout=6,
        )
        if resp.status_code == 200:
            gbif_online = True
            for item in resp.json():
                sci = (item.get("canonicalName") or item.get("scientificName") or "").strip()
                if not sci or sci.lower() in seen:
                    continue
                if item.get("kingdom") and item.get("kingdom") != "Plantae":
                    continue
                seen.add(sci.lower())
                local = lookup_local_species(sci)
                usage_key = str(item.get("key") or "")
                results.append(
                    {
                        "common_name": (local["common_name"] if local else sci),
                        "scientific_name": sci,
                        "kannada_name": local["kannada_name"] if local else "",
                        "family_name": item.get("family") or (local["family_name"] if local else ""),
                        "species_category": local["species_category"] if local else "Native",
                        "characteristics": (
                            local["characteristics"]
                            if local
                            else "Refer to linked GBIF / Kew POWO / World Flora Online records for verified botanical characteristics."
                        ),
                        "ecological_importance": (
                            local["ecological_importance"]
                            if local
                            else "Not documented in local reference; consult GBIF or India Biodiversity Portal."
                        ),
                        "medicinal_uses": (
                            local["medicinal_uses"]
                            if local
                            else "Not documented in local reference."
                        ),
                        "environmental_benefits": (
                            local["environmental_benefits"]
                            if local
                            else "Refer to verified regional forestry guides."
                        ),
                        "gbif_usage_key": usage_key,
                        "gbif_verified": True,
                        "links": build_botanical_links(sci, usage_key),
                        "source_label": "GBIF Backbone Taxonomy (Live)",
                    }
                )
                if len(results) >= limit:
                    break
    except Exception:
        pass

    return {"query": q, "results": results[:limit], "gbif_online": gbif_online}


def enrich_candidate_dict(
    scientific_name: str,
    confidence_pct: float | None,
    provider: str,
    extra_common: list[str] | None = None,
    extra_family: str = "",
) -> dict[str, Any]:
    """Attach GBIF verification and verified reference metadata to an AI candidate."""
    local = lookup_local_species(scientific_name)
    gbif = verify_species_with_gbif(scientific_name)

    accepted_sci = (
        (gbif["scientific_name"] if gbif else "")
        or (local["scientific_name"] if local else "")
        or scientific_name
    )
    family = (
        (gbif["family_name"] if gbif and gbif.get("family_name") else "")
        or extra_family
        or (local["family_name"] if local else "")
    )
    usage_key = gbif["gbif_usage_key"] if gbif else ""
    common_name = (
        (local["common_name"] if local else "")
        or (extra_common[0] if extra_common else accepted_sci)
    )

    return {
        "common_name": common_name,
        "scientific_name": accepted_sci,
        "kannada_name": local["kannada_name"] if local else "",
        "family_name": family,
        "species_category": local["species_category"] if local else "Native",
        "confidence_pct": round(float(confidence_pct), 1) if confidence_pct is not None else None,
        "characteristics": (
            local["characteristics"]
            if local
            else "Verify morphological characteristics via linked botanical databases below."
        ),
        "ecological_importance": (
            local["ecological_importance"]
            if local
            else "Not present in local reference; consult India Biodiversity Portal or Kew POWO."
        ),
        "medicinal_uses": (
            local["medicinal_uses"]
            if local
            else "No verified medicinal record in local reference."
        ),
        "environmental_benefits": (
            local["environmental_benefits"]
            if local
            else "Consult urban forestry references before claiming site-specific benefits."
        ),
        "gbif_verified": bool(gbif),
        "gbif_usage_key": usage_key,
        "links": build_botanical_links(accepted_sci, usage_key),
        "provider": provider,
    }


ALLOWED_ORGANS = {"auto", "leaf", "flower", "fruit", "bark"}


def _identify_with_plantnet(image_bytes: bytes, filename: str, api_key: str, organ: str = "leaf") -> dict[str, Any]:
    """Call Pl@ntNet Identify API (free tier: 500 req/day) with leaf/organ support."""
    clean_organ = organ.strip().lower() if organ and organ.strip().lower() in ALLOWED_ORGANS else "auto"
    url = f"https://my-api.plantnet.org/v2/identify/all?api-key={urllib.parse.quote(api_key)}&nb-results=5&lang=en"
    resp = requests.post(
        url,
        files={"images": (filename, image_bytes)},
        data={"organs": clean_organ},
        timeout=25,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Pl@ntNet API returned HTTP {resp.status_code}: {resp.text[:220]}")

    payload = resp.json()
    raw_results = payload.get("results") or []
    matches = []
    for item in raw_results[:5]:
        sp = item.get("species") or {}
        sci = sp.get("scientificNameWithoutAuthor") or sp.get("scientificName") or ""
        if not sci:
            continue
        score = float(item.get("score") or 0.0) * 100.0
        common_list = sp.get("commonNames") or []
        fam = (sp.get("family") or {}).get("scientificNameWithoutAuthor") or ""
        matches.append(
            enrich_candidate_dict(
                scientific_name=sci,
                confidence_pct=score,
                provider="Pl@ntNet Identify API v2",
                extra_common=common_list,
                extra_family=fam,
            )
        )

    return {
        "mode": "live_ai",
        "provider": "Pl@ntNet Identify API v2",
        "matches": matches,
        "low_confidence": bool(matches and (matches[0]["confidence_pct"] or 0) < 60.0),
        "message": (
            f"Identified {len(matches)} probable match(es) using Pl@ntNet AI and cross-checked with GBIF."
            if matches
            else "Pl@ntNet could not confidently match a plant species in this image. Try a clearer photo of leaves, flowers, or bark."
        ),
        "health_disclaimer": (
            "Species identification does NOT determine whether a tree is healthy or measure girth/height. "
            "Record physical measurements and health observations separately on site."
        ),
    }


def _identify_with_gemini(image_bytes: bytes, mime_type: str, api_key: str) -> dict[str, Any]:
    """Call Google Gemini Vision REST API when GEMINI_API_KEY is configured."""
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={urllib.parse.quote(api_key)}"
    b64 = base64.b64encode(image_bytes).decode("ascii")

    prompt = (
        "You are a botanical identification assistant. Identify the most probable tree species in this image. "
        "Return ONLY valid JSON with key 'candidates' containing up to 3 objects, each with: "
        "'scientific_name' (binomial), 'common_name', 'family_name', 'confidence_pct' (number 0-100, honest uncertainty). "
        "Do NOT invent health diagnoses or physical measurements (height/girth)."
    )
    body = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": b64}},
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    resp = requests.post(url, json=body, timeout=25)
    if resp.status_code != 200:
        raise RuntimeError(f"Gemini Vision API returned HTTP {resp.status_code}: {resp.text[:220]}")

    payload = resp.json()
    text = (
        payload.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "{}")
    )
    parsed = json.loads(text)
    raw_candidates = parsed.get("candidates") or []
    matches = []
    for cand in raw_candidates[:3]:
        sci = (cand.get("scientific_name") or "").strip()
        if not sci:
            continue
        conf = cand.get("confidence_pct")
        try:
            conf_val = max(0.0, min(100.0, float(conf))) if conf is not None else None
        except (ValueError, TypeError):
            conf_val = None
        common = [cand["common_name"]] if cand.get("common_name") else []
        matches.append(
            enrich_candidate_dict(
                scientific_name=sci,
                confidence_pct=conf_val,
                provider=f"Google Gemini Vision ({model})",
                extra_common=common,
                extra_family=(cand.get("family_name") or "").strip(),
            )
        )

    return {
        "mode": "live_ai",
        "provider": f"Google Gemini Vision ({model})",
        "matches": matches,
        "low_confidence": bool(matches and (matches[0]["confidence_pct"] or 0) < 60.0),
        "message": (
            f"Identified {len(matches)} probable match(es) using Gemini Vision and cross-checked with GBIF."
            if matches
            else "No confident tree match returned. Try another clear angle of leaves, bark, or flowers."
        ),
        "health_disclaimer": (
            "Species identification does NOT determine whether a tree is healthy or measure girth/height. "
            "Record physical measurements and health observations separately on site."
        ),
    }


def get_ai_provider_status() -> dict[str, Any]:
    """Return honest configuration state of live AI tree identification providers."""
    has_plantnet = bool((os.environ.get("PLANTNET_API_KEY") or "").strip())
    has_gemini = bool((os.environ.get("GEMINI_API_KEY") or "").strip())
    if has_plantnet:
        active = "Pl@ntNet Identify API v2"
        configured = True
    elif has_gemini:
        active = f"Google Gemini Vision ({os.environ.get('GEMINI_MODEL', 'gemini-2.0-flash')})"
        configured = True
    else:
        active = "Not configured (Manual + Live GBIF Search active)"
        configured = False
    return {
        "configured": configured,
        "active_provider": active,
        "plantnet_configured": has_plantnet,
        "gemini_configured": has_gemini,
        "gbif_note": "GBIF taxonomy verification requires no API key (requires internet).",
    }


def identify_tree_image(image_bytes: bytes, filename: str, mime_type: str = "image/jpeg", organ: str = "leaf") -> dict[str, Any]:
    """Run live AI tree identification or return an honest unconfigured guidance payload."""
    plantnet_key = (os.environ.get("PLANTNET_API_KEY") or "").strip()
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()

    if plantnet_key:
        try:
            return _identify_with_plantnet(image_bytes, filename, plantnet_key, organ=organ)
        except Exception as exc:
            error_note = str(exc)
            if gemini_key:
                try:
                    return _identify_with_gemini(image_bytes, mime_type, gemini_key)
                except Exception as exc2:
                    error_note = f"{error_note}; fallback failed: {exc2}"
            return {
                "mode": "error",
                "provider": "Pl@ntNet Identify API v2",
                "matches": [],
                "low_confidence": True,
                "message": f"Live AI identification failed ({error_note}). Use GBIF / Reference search below to select the species manually.",
                "reference_options": _default_reference_options(),
                "health_disclaimer": (
                    "Species identification does NOT determine whether a tree is healthy or measure girth/height."
                ),
            }

    if gemini_key:
        try:
            return _identify_with_gemini(image_bytes, mime_type, gemini_key)
        except Exception as exc:
            return {
                "mode": "error",
                "provider": "Google Gemini Vision",
                "matches": [],
                "low_confidence": True,
                "message": f"Live AI identification failed ({exc}). Use GBIF / Reference search below to select the species manually.",
                "reference_options": _default_reference_options(),
                "health_disclaimer": (
                    "Species identification does NOT determine whether a tree is healthy or measure girth/height."
                ),
            }

    # Honest fallback: NEVER invent fake AI predictions or fake confidence percentages.
    return {
        "mode": "unconfigured_ai",
        "provider": "Manual Reference / GBIF Verification (No AI API Key Set)",
        "matches": [],
        "low_confidence": True,
        "message": (
            "Photo validated and staged for registration. Live AI image recognition is not yet active because "
            "neither PLANTNET_API_KEY (free 500/day at my.plantnet.org) nor GEMINI_API_KEY is set on this server. "
            "No fake AI prediction was generated. Use the live GBIF / Verified Species Lookup below to auto-fill "
            "accurate botanical details, or set an API key in environment variables."
        ),
        "reference_options": _default_reference_options(),
        "health_disclaimer": (
            "Species identification does NOT determine whether a tree is healthy or measure girth/height. "
            "Record physical measurements and health status separately on site."
        ),
    }


def _default_reference_options() -> list[dict[str, Any]]:
    """Return common Bengaluru urban species from the verified local KB for manual selection."""
    featured = [
        "ficus religiosa",
        "azadirachta indica",
        "pongamia pinnata",
        "samanea saman",
        "saraca asoca",
        "syzygium cumini",
        "ficus benghalensis",
        "delonix regia",
        "tamarindus indica",
        "terminalia arjuna",
    ]
    options = []
    for key in featured:
        entry = dict(VERIFIED_SPECIES_KB[key])
        entry["confidence_pct"] = None  # Explicitly null: NOT an AI guess!
        entry["gbif_verified"] = False
        entry["gbif_usage_key"] = ""
        entry["links"] = build_botanical_links(entry["scientific_name"])
        entry["provider"] = "Verified Local Botanical KB (Manual Choice)"
        options.append(entry)
    return options
