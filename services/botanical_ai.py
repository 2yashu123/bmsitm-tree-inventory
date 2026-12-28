"""AI Tree Identification, Visual Health Screening, Smart Search & Botanical Replacement Engine.

Design principles (strict honesty — zero hallucination):
  - Never invent scientific names, fake confidence scores, or fake disease diagnoses.
  - Primary AI tree ID: Pl@ntNet Identify API v2 (PLANTNET_API_KEY, supports multi-organ photos).
  - Secondary AI tree ID & visual health screening: Google Gemini Vision API (GEMINI_API_KEY).
  - Fallback health screening (no API key): deterministic Pillow RGB/HSV canopy color indicator
    screening — explicitly labeled as NOT a validated disease diagnosis model.
  - Live taxonomy validation: GBIF Species Match & Suggest API (free, no API key required).
  - Cross-reference links: GBIF, India Biodiversity Portal, Kew POWO, and World Flora Online.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.parse
from typing import Any

import requests
from PIL import Image, ImageFilter, ImageStat

from services.ecology import calculate_ecosystem_metrics

ALLOWED_ORGANS = {"auto", "leaf", "flower", "fruit", "bark"}

# ---------------------------------------------------------------------------
# Curated Botanical Reference Knowledge Base (22 Canonical Bengaluru / India Species)
# ---------------------------------------------------------------------------
# Sources cross-checked conceptually against India Biodiversity Portal, Kew POWO,
# World Flora Online, and standard Indian forestry references. Wood density values
# are approximate indicative midpoints; undocumented fields are clearly stated.
# Medicinal entries describe traditional/ethnobotanical references ONLY — NOT medical advice.

CANONICAL_SPECIES_KB: dict[str, dict[str, Any]] = {
    "ficus religiosa": {
        "common_name": "Peepal / Sacred Fig",
        "scientific_name": "Ficus religiosa",
        "kannada_name": "ಅರಳಿ ಮರ (Arali Mara)",
        "family_name": "Moraceae",
        "species_category": "Native",
        "characteristics": "Large deciduous-to-semi-evergreen fig with a broad fluted trunk, wide buttressing crown, and long-lived urban resilience.",
        "leaf_characteristics": "Heart-shaped (cordate), glossy dark-green leaves with a distinctive elongated slender drip tip (acuminate apex) and prominent venation.",
        "bark_characteristics": "Pale greyish-brown, smooth when young, becoming slightly fissured and peeling in irregular flakes with age.",
        "flowering_info": "Tiny hidden unisexual flowers enclosed inside fleshy hollow figs (syconia), pollinated exclusively by species-specific fig wasps.",
        "fruit_info": "Small paired rounded figs (1–1.5 cm) turning dark purple-black when ripe; borne along twigs during March–May and post-monsoon.",
        "medicinal_uses": "Traditional Ayurvedic references document bark, leaves, and fruit for astringent, skin-soothing, digestive, and respiratory-support preparations (traditional reference only — not medical advice).",
        "medicinal_tags": ["skin", "respiratory", "digestive", "bark", "leaves", "fruit", "astringent", "wound", "anti-inflammatory"],
        "ecological_importance": "Keystone native habitat tree supporting fig wasps, bats, hornbills, mynas, barbets, and urban bird guilds year-round.",
        "environmental_benefits": "High Air Pollution Tolerance Index (APTI); traps airborne PM2.5 dust, provides broad cooling shade, and stores substantial long-term carbon.",
        "benefit_tags": ["high-carbon", "shade", "biodiversity", "urban-heat", "dust-pm25", "oxygen"],
        "growing_conditions": "Prefers full sunlight, deep well-drained loamy or rocky urban soil, generous rooting space away from narrow pipes, and low-to-moderate irrigation once established.",
        "geographical_distribution": "Native to the Indian subcontinent, Nepal, Sri Lanka, and Southeast Asia; widely naturalized along avenues and temples across Karnataka and Bengaluru.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy", "Clay", "Compacted Urban", "Rocky"],
        "moisture": ["Dry", "Moderate", "Moist"],
        "water_need": "Low",
        "temp_range_c": (15, 42),
        "rainfall_range_mm": (500, 2200),
        "space_needed": "Large",
        "root_behavior": "Spreading / Needs Space",
        "canopy_size": "Large",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.49,
        "biodiversity_score": 10,
        "sample_photo": "sample_photos/tree_001_after.jpg",
        "is_medicinal": True,
    },
    "azadirachta indica": {
        "common_name": "Neem",
        "scientific_name": "Azadirachta indica",
        "kannada_name": "ಬೇವಿನ ಮರ (Bevina Mara)",
        "family_name": "Meliaceae",
        "species_category": "Native",
        "characteristics": "Drought-hardy evergreen-to-semi-deciduous shade tree renowned across India for resilience in hot, dry, and polluted urban corridors.",
        "leaf_characteristics": "Alternate pinnately compound leaves (20–40 cm) bearing 9–15 curved, coarsely serrated bright-green glossy leaflets.",
        "bark_characteristics": "Dark grey-brown, thick, rough, and deeply fissured longitudinally; exudes a pale gum when injured.",
        "flowering_info": "Fragrant small white star-shaped flowers arranged in drooping axillary panicles, typically blooming February–May and attracting bees.",
        "fruit_info": "Smooth olive-like oval drupes (1.5–2 cm), green when young and yellow when ripe, containing a single oil-rich seed kernel.",
        "medicinal_uses": "Traditional systems document leaves, bark, twigs, and seed oil for skin-related applications, oral care, antimicrobial preparations, and blood-sugar-related traditional formulations (traditional reference only — not medical advice).",
        "medicinal_tags": ["skin", "diabetes", "bark", "leaves", "seeds", "oral-care", "antimicrobial", "antifungal", "respiratory"],
        "ecological_importance": "Tough native avenue tree offering nectar for honeybees, roosting shelter for birds, and natural insect-repelling phytochemicals.",
        "environmental_benefits": "High APTI urban bio-filter; excels at vehicle-exhaust tolerance, PM2.5 particulate capture, urban heat reduction, and drought survival.",
        "benefit_tags": ["shade", "biodiversity", "pollinators", "urban-heat", "dust-pm25", "drought-tolerant", "high-carbon"],
        "growing_conditions": "Full sun; adapts to poor, sandy, rocky, or compacted red soils; very low watering after establishment; avoid persistently waterlogged depressions.",
        "geographical_distribution": "Native to the Indian subcontinent and dry tropical regions of South Asia; abundant throughout Bengaluru, Karnataka, and arid-to-semi-arid India.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy", "Compacted Urban", "Rocky"],
        "moisture": ["Dry", "Moderate"],
        "water_need": "Low",
        "temp_range_c": (18, 45),
        "rainfall_range_mm": (400, 1400),
        "space_needed": "Medium",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Medium",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.69,
        "biodiversity_score": 8,
        "sample_photo": "sample_photos/tree_002_after.jpg",
        "is_medicinal": True,
    },
    "samanea saman": {
        "common_name": "Rain Tree",
        "scientific_name": "Samanea saman",
        "kannada_name": "ಮಳೆ ಮರ (Male Mara)",
        "family_name": "Fabaceae",
        "species_category": "Exotic",
        "characteristics": "Massive wide-crowned umbrella tree cultivated widely across Bengaluru parks for deep cooling shade; note it is exotic (Central/South American origin).",
        "leaf_characteristics": "Bipinnately compound dark-green leaves that fold inward at dusk and before rain, allowing rainwater to trickle down.",
        "bark_characteristics": "Grey-brown, flaky and furrowed in mature specimens, forming a stout, short trunk branching widely into spreading limbs.",
        "flowering_info": "Showy pale-pink to cream powder-puff flower heads with prominent pink stamens, blooming mainly March–September.",
        "fruit_info": "Straight or slightly curved dark-brown flat leathery pods (15–20 cm) containing sweet sticky pulp and hard brown seeds.",
        "medicinal_uses": "Traditional herbal references note mild leaf and bark decoctions studied for antimicrobial properties; primarily planted for shade rather than medicine (not medical advice).",
        "medicinal_tags": ["bark", "leaves", "antimicrobial"],
        "ecological_importance": "Nitrogen-fixing legume supporting epiphytes, orchids, insects, and large roosting bird flocks in expansive open grounds.",
        "environmental_benefits": "Exceptional umbrella shade, evapotranspiration cooling, urban heat-island mitigation, and very high mature trunk carbon storage.",
        "benefit_tags": ["high-carbon", "shade", "urban-heat", "nitrogen-fixing", "pollinators"],
        "growing_conditions": "Requires full sun and very wide open space (6–10 m clearance) away from buildings and narrow sidewalks; prefers deep moist loamy soils.",
        "geographical_distribution": "Native to Central and northern South America; widely introduced across tropical Asia, including Karnataka and Bengaluru boulevards.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Clay", "Sandy"],
        "moisture": ["Moderate", "Moist"],
        "water_need": "Moderate",
        "temp_range_c": (18, 38),
        "rainfall_range_mm": (700, 2500),
        "space_needed": "Large",
        "root_behavior": "Shallow / Wide",
        "canopy_size": "Large",
        "growth_rate": "fast",
        "maintenance": "Moderate",
        "wood_density": 0.52,
        "biodiversity_score": 6,
        "sample_photo": "sample_photos/tree_003_after.jpg",
        "is_medicinal": False,
    },
    "pongamia pinnata": {
        "common_name": "Pongamia / Indian Beech",
        "scientific_name": "Pongamia pinnata",
        "kannada_name": "ಹೊಂಗೆ ಮರ (Honge Mara)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Signature Bengaluru native avenue tree valued for compact rounded evergreen foliage, drought hardiness, and nitrogen-fixing roots.",
        "leaf_characteristics": "Glossy bright-green imparipinnate leaves with 5–7 oval pointed leaflets that intercept roadside particulate dust efficiently.",
        "bark_characteristics": "Smooth greyish-brown bark when young, turning shallowly fissured and mottled pale grey with age.",
        "flowering_info": "Clusters of fragrant white, pink, and lilac pea-like blossoms produced heavily from March to June; prized by bees.",
        "fruit_info": "Thick woody oblong brownish-grey indehiscent seed pods (4–6 cm) holding 1–2 oil-rich seeds (karanja/honge seeds).",
        "medicinal_uses": "Traditional systems document seed oil (karanja oil), bark, and leaves for external skin-related applications, wound support, and joint comfort; also used as biofuel feedstock (not medical advice).",
        "medicinal_tags": ["skin", "wound", "bark", "leaves", "seeds", "antimicrobial"],
        "ecological_importance": "Key native Bengaluru urban staple fixing soil nitrogen, supporting carpenter bees, butterflies, and urban nesting birds.",
        "environmental_benefits": "High APTI rating; smooth glossy canopy traps PM2.5 traffic dust while tolerating heat, compacted soils, and periodic drought.",
        "benefit_tags": ["shade", "biodiversity", "pollinators", "urban-heat", "dust-pm25", "nitrogen-fixing", "drought-tolerant"],
        "growing_conditions": "Full sun to light partial shade; highly tolerant of compacted urban soil, salinity, mild drought, and occasional waterlogging.",
        "geographical_distribution": "Native to India, Southeast Asia, and northern Australia; one of the most iconic native street trees across Bengaluru and the Deccan Plateau.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Red Loam", "Sandy", "Clay", "Compacted Urban"],
        "moisture": ["Dry", "Moderate", "Moist"],
        "water_need": "Low",
        "temp_range_c": (16, 42),
        "rainfall_range_mm": (500, 2200),
        "space_needed": "Medium",
        "root_behavior": "Moderate / Urban Tolerant",
        "canopy_size": "Medium",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.67,
        "biodiversity_score": 9,
        "sample_photo": "sample_photos/tree_004_after.jpg",
        "is_medicinal": True,
    },
    "saraca asoca": {
        "common_name": "Ashoka",
        "scientific_name": "Saraca asoca",
        "kannada_name": "ಅಶೋಕ ಮರ (Ashoka Mara)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Compact small-to-medium evergreen courtyard tree celebrated for fragrant orange-crimson blooms; listed as Vulnerable (IUCN) in wild habitats.",
        "leaf_characteristics": "Pinnate compound leaves (15–25 cm) with glossy oblong-lanceolate leaflets emerging coppery-red and pendulous before maturing deep green.",
        "bark_characteristics": "Dark grey to brownish-black bark with rough warty lenticels and small horizontal fissures.",
        "flowering_info": "Dense showy corymb clusters of fragrant yellow-orange flowers aging deep crimson (February–May), strongly attracting bees and sunbirds.",
        "fruit_info": "Flat leathery oblong pods (15–25 cm) turning reddish-purple before splitting to release 4–8 smooth ellipsoid seeds.",
        "medicinal_uses": "Stem bark is traditionally referenced in Ayurvedic pharmacopoeia (Ashokarishta) for astringent and women's-health traditional formulations (traditional reference only — not medical advice).",
        "medicinal_tags": ["bark", "astringent", "skin", "digestive", "anti-inflammatory"],
        "ecological_importance": "Valuable native understory tree supporting butterflies, sunbirds, and native pollinator diversity; planting helps conserve a threatened species.",
        "environmental_benefits": "Enhances shaded microclimate humidity, fits compact courtyards cleanly, and reduces ambient glare without aggressive pavement roots.",
        "benefit_tags": ["shade", "biodiversity", "pollinators"],
        "growing_conditions": "Thrives in partial to filtered shade with moist, humus-rich, well-drained soil; requires regular watering during hot dry months.",
        "geographical_distribution": "Native to the Western Ghats, Eastern India, and parts of the Indian subcontinent; cultivated widely in Bengaluru gardens and campuses.",
        "sunlight": ["Partial Shade", "Deep Shade"],
        "soil_types": ["Red Loam", "Clay"],
        "moisture": ["Moist"],
        "water_need": "High",
        "temp_range_c": (15, 36),
        "rainfall_range_mm": (1000, 3000),
        "space_needed": "Small",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Small",
        "growth_rate": "slow",
        "maintenance": "Moderate",
        "wood_density": 0.65,
        "biodiversity_score": 9,
        "sample_photo": "sample_photos/tree_005_after.jpg",
        "is_medicinal": True,
    },
    "syzygium cumini": {
        "common_name": "Jamun / Black Plum",
        "scientific_name": "Syzygium cumini",
        "kannada_name": "ನೇರಳೆ ಮರ (Nerale Mara)",
        "family_name": "Myrtaceae",
        "species_category": "Native",
        "characteristics": "Stately dense evergreen fruit and shade tree native to India, valued for high carbon density, longevity, and rich wildlife value.",
        "leaf_characteristics": "Opposite, thick, leathery, glossy oval-to-elliptic leaves (8–15 cm) emitting a mild aromatic scent when crushed.",
        "bark_characteristics": "Pale greyish-white on upper limbs, darker brown, rough, and flaking in irregular patches near the lower trunk.",
        "flowering_info": "Fragrant small cream-white flowers in branched panicles appearing March–May; exceptional honeybee forage source.",
        "fruit_info": "Edible oval purple-black glossy berry-like drupes (1.5–3 cm) ripening May–July with sweet-astringent pulp and a single oblong seed.",
        "medicinal_uses": "Traditional Ayurvedic references widely document seeds, bark, and fruit for diabetes-related traditional support, digestive astringency, and antioxidant value (traditional reference only — not medical advice).",
        "medicinal_tags": ["diabetes", "seeds", "bark", "fruit", "digestive", "astringent", "antioxidant", "oral-care"],
        "ecological_importance": "Essential seasonal fruit source for urban fruit bats, mynas, koels, bulbuls, squirrels, and honeybees.",
        "environmental_benefits": "Strong cumulative carbon sink (dense hardwood), deep year-round cooling shade, dust interception, and good urban heat resilience.",
        "benefit_tags": ["high-carbon", "shade", "biodiversity", "pollinators", "urban-heat", "dust-pm25"],
        "growing_conditions": "Full sun to light shade; prefers deep loamy soils with moderate moisture, tolerates periodic seasonal flooding and Deccan red soil.",
        "geographical_distribution": "Native to the Indian subcontinent and Southeast Asia; ubiquitous in Bengaluru campuses, lake edges, and heritage avenues.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Red Loam", "Clay", "Sandy"],
        "moisture": ["Moderate", "Moist", "Waterlogged"],
        "water_need": "Moderate",
        "temp_range_c": (14, 42),
        "rainfall_range_mm": (700, 2600),
        "space_needed": "Large",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Large",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.72,
        "biodiversity_score": 10,
        "sample_photo": "sample_photos/tree_006_after.jpg",
        "is_medicinal": True,
    },
    "ficus benghalensis": {
        "common_name": "Banyan",
        "scientific_name": "Ficus benghalensis",
        "kannada_name": "ಆಲದ ಮರ (Alada Mara)",
        "family_name": "Moraceae",
        "species_category": "Native",
        "characteristics": "India's national tree; a monumental evergreen fig producing aerial prop roots that thicken into secondary pillar trunks over decades.",
        "leaf_characteristics": "Large thick leathery ovate-elliptic leaves (10–20 cm) with prominent pale veins and glossy green upper surfaces.",
        "bark_characteristics": "Light greyish-brown, fairly smooth with subtle horizontal creases; releases milky white latex when scratched.",
        "flowering_info": "Minute flowers concealed inside paired fleshy axillary syconia, pollinated by specialized fig wasps.",
        "fruit_info": "Rounded scarlet-red figs (1.5–2 cm) ripening in clusters throughout much of the year, attracting diverse birds and bats.",
        "medicinal_uses": "Traditional Ayurvedic texts note bark, aerial roots, leaves, and milky latex for astringent, wound-care, skin-related, and diabetes-related traditional preparations (traditional reference only — not medical advice).",
        "medicinal_tags": ["skin", "diabetes", "bark", "leaves", "fruit", "wound", "astringent", "oral-care", "respiratory"],
        "ecological_importance": "Keystone ecological anchor hosting epiphytes, insects, bats, monkeys, owls, and dozens of urban bird species.",
        "environmental_benefits": "Very high APTI dust-retention canopy, vast urban heat reduction, and massive long-term biomass carbon storage when given ample room.",
        "benefit_tags": ["high-carbon", "shade", "biodiversity", "urban-heat", "dust-pm25", "oxygen"],
        "growing_conditions": "Full sun and expansive open ground (>8–10 m radius) far from foundations, walkways, and underground cables; low maintenance once established.",
        "geographical_distribution": "Native to the Indian subcontinent; landmark heritage tree across Karnataka and Bengaluru open parks.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy", "Clay", "Rocky"],
        "moisture": ["Dry", "Moderate", "Moist"],
        "water_need": "Low",
        "temp_range_c": (16, 43),
        "rainfall_range_mm": (500, 2200),
        "space_needed": "Large",
        "root_behavior": "Spreading / Needs Space",
        "canopy_size": "Large",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.51,
        "biodiversity_score": 10,
        "sample_photo": "sample_photos/tree_007_after.jpg",
        "is_medicinal": True,
    },
    "delonix regia": {
        "common_name": "Gulmohar / Royal Poinciana",
        "scientific_name": "Delonix regia",
        "kannada_name": "ಕೃಷ್ಣಚೂಡಾ (Krishnachuda)",
        "family_name": "Fabaceae",
        "species_category": "Exotic",
        "characteristics": "Broad ornamental flowering tree (native to Madagascar) famed for fiery scarlet-orange summer canopies; shallow roots can crack narrow footpaths.",
        "leaf_characteristics": "Delicate feathery bipinnate fern-like leaves (30–50 cm) with hundreds of tiny oblong leaflets; briefly deciduous in dry heat.",
        "bark_characteristics": "Smooth light-grey bark speckled with tiny pale lenticels; forms flaring surface buttress roots with age.",
        "flowering_info": "Spectacular clusters of bright orange-scarlet four-petaled flowers with one white-streaked petal, peaking April–June.",
        "fruit_info": "Long woody flat strap-shaped brown pods (30–60 cm) persisting through winter after drying.",
        "medicinal_uses": "Limited documented traditional medicinal application; cultivated primarily as an ornamental shade tree (not medical advice).",
        "medicinal_tags": [],
        "ecological_importance": "Provides seasonal nectar for bees and sunbirds; native canopy species offer stronger year-round biodiversity support.",
        "environmental_benefits": "Wide summer shade umbrella moderating heat-island temperatures along wide open boulevards.",
        "benefit_tags": ["shade", "urban-heat", "pollinators"],
        "growing_conditions": "Full sun; wide open lawns with clearance from pavements due to shallow surface roots; moderate drought tolerance.",
        "geographical_distribution": "Endemic to Madagascar; widely planted across tropical and subtropical cities worldwide, including Bengaluru.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy", "Compacted Urban"],
        "moisture": ["Dry", "Moderate"],
        "water_need": "Low",
        "temp_range_c": (18, 42),
        "rainfall_range_mm": (500, 1800),
        "space_needed": "Large",
        "root_behavior": "Shallow / Wide",
        "canopy_size": "Large",
        "growth_rate": "fast",
        "maintenance": "Moderate",
        "wood_density": 0.49,
        "biodiversity_score": 5,
        "sample_photo": "sample_photos/tree_008_after.jpg",
        "is_medicinal": False,
    },
    "tamarindus indica": {
        "common_name": "Tamarind",
        "scientific_name": "Tamarindus indica",
        "kannada_name": "ಹುಣಸೆ ಮರ (Hunase Mara)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Long-lived monumental evergreen tree with dense wind-resistant limbs, dark shade, and centuries-long carbon storage potential.",
        "leaf_characteristics": "Paripinnate feathery leaves with 10–20 pairs of small oblong pale-green leaflets that fold softly at night.",
        "bark_characteristics": "Dark grey-brown, thick, rough, and deeply cracked into scaly rectangular plates.",
        "flowering_info": "Small pale-yellow flowers delicately streaked with red/orange in loose terminal racemes (May–July).",
        "fruit_info": "Curved cinnamon-brown brittle pods (8–18 cm) enclosing tangy tartaric-acid-rich edible pulp and glossy brown seeds.",
        "medicinal_uses": "Traditional food-medicine references document fruit pulp, leaves, and bark for digestive relief, antioxidant value, and soothing gargles/poultices (traditional reference only — not medical advice).",
        "medicinal_tags": ["fruit", "leaves", "bark", "digestive", "antioxidant", "respiratory"],
        "ecological_importance": "Valuable roosting and nesting canopy for urban birds, bats, and honeybees; very durable windbreak.",
        "environmental_benefits": "High wood density drives exceptional long-term carbon storage alongside heat-island cooling and drought tolerance.",
        "benefit_tags": ["high-carbon", "shade", "biodiversity", "urban-heat", "drought-tolerant", "dust-pm25"],
        "growing_conditions": "Full sun; deep loamy or well-drained sandy soils; drought-tolerant once established; give generous canopy space.",
        "geographical_distribution": "Long-naturalized and widely regarded as culturally native in India (botanically paleotropical/tropical Africa origin per Kew POWO); ubiquitous across Karnataka.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy", "Compacted Urban"],
        "moisture": ["Dry", "Moderate"],
        "water_need": "Low",
        "temp_range_c": (16, 44),
        "rainfall_range_mm": (500, 1600),
        "space_needed": "Large",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Large",
        "growth_rate": "slow",
        "maintenance": "Low",
        "wood_density": 0.78,
        "biodiversity_score": 8,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "magnolia champaca": {
        "common_name": "Champaca / Sampige",
        "scientific_name": "Magnolia champaca",
        "kannada_name": "ಸಂಪಿಗೆ ಮರ (Sampige Mara)",
        "family_name": "Magnoliaceae",
        "species_category": "Native",
        "characteristics": "Elegant medium-to-tall evergreen heritage tree cherished in Bengaluru for intensely fragrant golden-orange blossoms.",
        "leaf_characteristics": "Large glossy wavy-edged lanceolate-ovate leaves (12–22 cm) arranged spirally with fine translucent veins.",
        "bark_characteristics": "Smooth light-grey to brown bark with small raised lenticels; straight cylindrical bole.",
        "flowering_info": "Strongly scented golden-yellow to amber elongated tepal blooms appearing heavily April–September and intermittently year-round.",
        "fruit_info": "Hanging clusters of brown speckled woody follicles splitting to reveal bright scarlet-red seeds attractive to birds.",
        "medicinal_uses": "Traditional systems reference fragrant flowers, bark, and essential oil for aromatic, anti-inflammatory, and soothing preparations (not medical advice).",
        "medicinal_tags": ["bark", "anti-inflammatory", "skin", "respiratory"],
        "ecological_importance": "Attracts beetles, bees, and nectar-seeking garden birds while enriching native campus flora.",
        "environmental_benefits": "Compact urban root footprint ideal for shaded courtyards and pedestrian walkways; improves microclimate humidity.",
        "benefit_tags": ["shade", "biodiversity", "pollinators"],
        "growing_conditions": "Full sun to partial shade; prefers moist fertile loamy soil with good drainage; avoid harsh compacted roadside heat.",
        "geographical_distribution": "Native to India, the Western Ghats, Eastern Himalayas, and Southeast Asia; classic heritage tree of Bengaluru.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Red Loam", "Clay"],
        "moisture": ["Moderate", "Moist"],
        "water_need": "Moderate",
        "temp_range_c": (15, 36),
        "rainfall_range_mm": (900, 2800),
        "space_needed": "Medium",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Medium",
        "growth_rate": "medium",
        "maintenance": "Moderate",
        "wood_density": 0.50,
        "biodiversity_score": 8,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "terminalia arjuna": {
        "common_name": "Arjun Tree",
        "scientific_name": "Terminalia arjuna",
        "kannada_name": "ಹೊಳೆಮತ್ತಿ (Holematti)",
        "family_name": "Combretaceae",
        "species_category": "Native",
        "characteristics": "Tall graceful riparian native tree with a buttressed trunk and striking smooth pale bark, superb for drainage edges and low-lying zones.",
        "leaf_characteristics": "Opposite-to-subopposite leathery oblong-elliptic leaves (10–20 cm) with two tiny glands near the petiole base.",
        "bark_characteristics": "Diagnostic smooth pinkish-grey to greenish-white bark that flakes off annually in large thin curved sheets.",
        "flowering_info": "Small pale-yellow cup-shaped flowers grouped in axillary spikes (April–July) attracting honeybees.",
        "fruit_info": "Distinctive hard woody ovoid fruits (3–5 cm) with five prominent wing-like ridges.",
        "medicinal_uses": "Stem bark is extensively referenced in Ayurveda and pharmacological literature for cardioprotective/heart-support, antioxidant, and astringent properties (traditional reference only — not medical advice).",
        "medicinal_tags": ["bark", "heart", "antioxidant", "astringent", "wound", "diabetes"],
        "ecological_importance": "Stabilizes seasonal stormwater channels, lake margins, and waterlogged soils against bank erosion.",
        "environmental_benefits": "High biomass hardwood carbon sink, strong flood tolerance, and cool riverside canopy.",
        "benefit_tags": ["high-carbon", "shade", "biodiversity", "riparian", "pollinators"],
        "growing_conditions": "Full sun; excels in moist, clay, or seasonally waterlogged soils; also adapts to moderate urban drainage pits with deep rooting.",
        "geographical_distribution": "Native across India and Sri Lanka along riverbanks and streams; well-suited to Bengaluru lake corridors.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Clay", "Red Loam", "Sandy"],
        "moisture": ["Moist", "Waterlogged", "Moderate"],
        "water_need": "High",
        "temp_range_c": (15, 42),
        "rainfall_range_mm": (800, 2600),
        "space_needed": "Large",
        "root_behavior": "Buttressed / Bank-stabilizing",
        "canopy_size": "Large",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.72,
        "biodiversity_score": 9,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "mimusops elengi": {
        "common_name": "Bakula / Spanish Cherry",
        "scientific_name": "Mimusops elengi",
        "kannada_name": "ಪಗಡೆ ಮರ (Pagade Mara)",
        "family_name": "Sapotaceae",
        "species_category": "Native",
        "characteristics": "Dense symmetrical rounded evergreen shade tree prized for fragrant tiny cream blossoms and tidy urban growth.",
        "leaf_characteristics": "Glossy leathery elliptic leaves (6–12 cm) with subtly wavy margins and dense overlapping crown foliage.",
        "bark_characteristics": "Dark grey, thick, rough, and cracked with shallow vertical fissures.",
        "flowering_info": "Tiny star-shaped creamy-white fragrant flowers falling gently beneath the tree (March–July); retains scent even when dried.",
        "fruit_info": "Small oval orange-red edible berries (2–3 cm) ripening mid-year with sweet-mealy pulp and a shiny brown seed.",
        "medicinal_uses": "Traditional Ayurvedic references note bark, flowers, and fruit for oral-care/dental astringency, soothing preparations, and skin washes (not medical advice).",
        "medicinal_tags": ["bark", "oral-care", "astringent", "fruit", "skin"],
        "ecological_importance": "Compact evergreen nesting haven and berry source for bulbuls, koels, and urban songbirds.",
        "environmental_benefits": "Dense cooling shade in tight spaces, high hardwood density, dust interception, and neat low-litter profile.",
        "benefit_tags": ["high-carbon", "shade", "biodiversity", "pollinators", "urban-heat", "dust-pm25"],
        "growing_conditions": "Full sun to partial shade; deep loamy soil; moderate watering; well-behaved roots near walkways.",
        "geographical_distribution": "Native to India, Sri Lanka, and Southeast Asia; classic courtyard and avenue tree across Karnataka.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Red Loam", "Sandy", "Clay"],
        "moisture": ["Moderate", "Moist"],
        "water_need": "Moderate",
        "temp_range_c": (16, 40),
        "rainfall_range_mm": (700, 2400),
        "space_needed": "Medium",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Medium",
        "growth_rate": "slow",
        "maintenance": "Low",
        "wood_density": 0.80,
        "biodiversity_score": 8,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "bauhinia purpurea": {
        "common_name": "Butterfly Tree / Purple Orchid Tree",
        "scientific_name": "Bauhinia purpurea",
        "kannada_name": "ಬಸವನಪಾದ (Basavanapada)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Small-to-medium graceful flowering native with distinctive twin-lobed leaves suited to smaller lawns and medians.",
        "leaf_characteristics": "Bilobed 'camel-foot' or butterfly-shaped leaves (8–14 cm) notched deeply at the apex with radiating palmate veins.",
        "bark_characteristics": "Ash-grey to light brown, fairly smooth with subtle shallow striations.",
        "flowering_info": "Fragrant orchid-like rose-purple to magenta blooms peaking September–December, brightening post-monsoon campuses.",
        "fruit_info": "Flat dark-brown strap-shaped pods (15–25 cm) twisting open when dry to scatter seeds.",
        "medicinal_uses": "Traditional herbal references note bark, flowers, and leaves for astringent, skin-soothing, and digestive applications (not medical advice).",
        "medicinal_tags": ["bark", "leaves", "astringent", "skin", "digestive"],
        "ecological_importance": "Strong post-monsoon nectar plant supporting butterflies, honeybees, carpenter bees, and sunbirds.",
        "environmental_benefits": "Dappled shade, compact space requirement, urban heat tolerance, and pleasant visual aesthetics.",
        "benefit_tags": ["shade", "pollinators", "biodiversity", "urban-heat"],
        "growing_conditions": "Full sun to light partial shade; well-drained loamy or sandy soil; low-to-moderate watering.",
        "geographical_distribution": "Native to the Indian subcontinent and southern China; widely planted across Bengaluru campuses.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Red Loam", "Sandy", "Compacted Urban", "Rocky"],
        "moisture": ["Dry", "Moderate"],
        "water_need": "Low",
        "temp_range_c": (15, 41),
        "rainfall_range_mm": (600, 1900),
        "space_needed": "Small",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Small",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.62,
        "biodiversity_score": 8,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "phyllanthus emblica": {
        "common_name": "Indian Gooseberry / Amla",
        "scientific_name": "Phyllanthus emblica",
        "kannada_name": "ನೆಲ್ಲಿ ಮರ (Nelli Mara)",
        "family_name": "Phyllanthaceae",
        "species_category": "Native",
        "characteristics": "Compact deciduous-to-semi-evergreen medicinal fruit tree with feathery fine foliage and minimal root disturbance.",
        "leaf_characteristics": "Tiny narrow oblong leaflets arranged closely along slender branchlets, superficially resembling pinnate leaves.",
        "bark_characteristics": "Smooth mottled greyish-brown bark that flakes off in thin irregular greenish-grey patches.",
        "flowering_info": "Clusters of tiny greenish-yellow unisexual flowers along twigs (February–May).",
        "fruit_info": "Pale green-yellow glossy spherical tart fruits (2–3 cm) with six faint vertical stripes, ripening October–February.",
        "medicinal_uses": "Traditional Ayurvedic references widely highlight Amla fruit for high Vitamin C/polyphenols, antioxidant support, respiratory-support rasayana use, and diabetes-related traditional formulations (not medical advice).",
        "medicinal_tags": ["fruit", "respiratory", "diabetes", "antioxidant", "digestive", "skin"],
        "ecological_importance": "Compact fruit tree feeding urban birds and squirrels while thriving peacefully near student courtyards.",
        "environmental_benefits": "Light-filtering crown suited to smaller planting pits with low maintenance and high drought resilience.",
        "benefit_tags": ["biodiversity", "drought-tolerant", "shade"],
        "growing_conditions": "Full sun to light shade; adaptable to sandy, rocky, and dry red soils with good drainage.",
        "geographical_distribution": "Native across India and tropical/subtropical Asia; widely grown in Karnataka gardens and dry deciduous forests.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Red Loam", "Sandy", "Rocky"],
        "moisture": ["Dry", "Moderate"],
        "water_need": "Low",
        "temp_range_c": (15, 43),
        "rainfall_range_mm": (500, 1800),
        "space_needed": "Small",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Small",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.70,
        "biodiversity_score": 8,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "mangifera indica": {
        "common_name": "Mango",
        "scientific_name": "Mangifera indica",
        "kannada_name": "ಮಾವಿನ ಮರ (Mavina Mara)",
        "family_name": "Anacardiaceae",
        "species_category": "Native",
        "characteristics": "Broad evergreen fruit and shade tree forming a rounded deep crown with sturdy limbs and long campus lifespan.",
        "leaf_characteristics": "Alternate leathery lance-shaped leaves (15–30 cm) emerging bronze-red before maturing glossy dark green; aromatic resin scent.",
        "bark_characteristics": "Dark grey-brown, thick, rough, and cracked with longitudinal furrows.",
        "flowering_info": "Large terminal panicles bearing hundreds of tiny fragrant yellowish-pink flowers (January–March).",
        "fruit_info": "Fleshy edible drupes ripening April–July, varying from green to golden-orange across cultivars.",
        "medicinal_uses": "Traditional references note fruit, leaves, and bark containing mangiferin/polyphenols studied for antioxidant, oral-care, and blood-sugar-related traditional uses (not medical advice).",
        "medicinal_tags": ["leaves", "bark", "fruit", "antioxidant", "diabetes", "digestive", "oral-care"],
        "ecological_importance": "Keystone seasonal food source for birds, flying foxes, squirrels, bees, and insects.",
        "environmental_benefits": "Dense year-round shade, particulate dust interception, urban heat reduction, and solid carbon storage.",
        "benefit_tags": ["high-carbon", "shade", "biodiversity", "pollinators", "urban-heat", "dust-pm25"],
        "growing_conditions": "Full sun; deep well-drained loamy soil; moderate watering in dry summers during sapling years.",
        "geographical_distribution": "Native to the Indian subcontinent and Myanmar; deeply woven into Karnataka's ecology and heritage.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy", "Clay"],
        "moisture": ["Moderate", "Moist"],
        "water_need": "Moderate",
        "temp_range_c": (15, 42),
        "rainfall_range_mm": (650, 2200),
        "space_needed": "Large",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Large",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.59,
        "biodiversity_score": 9,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "monoon longifolium": {
        "common_name": "False Ashoka / Mast Tree",
        "scientific_name": "Monoon longifolium",
        "kannada_name": "ಉದ್ದ ಅಶೋಕ (Udda Ashoka)",
        "family_name": "Annonaceae",
        "species_category": "Native",
        "characteristics": "Tall slender columnar evergreen tree ideal as a living sound/dust barrier along narrow campus boundary walls.",
        "leaf_characteristics": "Glossy narrow lance-shaped drooping leaves (12–25 cm) with strongly undulating wavy margins.",
        "bark_characteristics": "Smooth dark greyish-brown bark, straight vertical trunk with short downward-sweeping branches.",
        "flowering_info": "Subtle star-shaped pale-green flowers clustered on twigs (March–May).",
        "fruit_info": "Small oval green-to-purple-black drupe clusters (2 cm) attracting fruit bats and birds.",
        "medicinal_uses": "Traditional references study leaf and bark extracts for antimicrobial properties; primarily planted as an ornamental boundary screen (not medical advice).",
        "medicinal_tags": ["bark", "leaves", "antimicrobial"],
        "ecological_importance": "Provides vertical roosting cover and fruit for bats, pigeons, and small urban birds in tight footprints.",
        "environmental_benefits": "Excellent acoustic noise and roadside dust screen along narrow medians where wide canopies cannot fit.",
        "benefit_tags": ["dust-pm25", "biodiversity", "urban-heat"],
        "growing_conditions": "Full sun to partial shade; narrow planting strips (1.5–3 m spacing); well-drained urban loam.",
        "geographical_distribution": "Native to southern India and Sri Lanka (syn. Polyalthia longifolia); extremely common along Bengaluru perimeters.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Red Loam", "Sandy", "Compacted Urban"],
        "moisture": ["Moderate", "Dry"],
        "water_need": "Low",
        "temp_range_c": (16, 42),
        "rainfall_range_mm": (600, 2000),
        "space_needed": "Small",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Small",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.54,
        "biodiversity_score": 6,
        "sample_photo": "",
        "is_medicinal": False,
    },
    "cassia fistula": {
        "common_name": "Golden Shower / Indian Laburnum",
        "scientific_name": "Cassia fistula",
        "kannada_name": "ಕಕ್ಕೆ ಮರ (Kakke Mara)",
        "family_name": "Fabaceae",
        "species_category": "Native",
        "characteristics": "Medium deciduous flowering native celebrated for dazzling cascading yellow blossom racemes during hot dry months.",
        "leaf_characteristics": "Large pinnate leaves with 4–8 pairs of smooth bright-green ovate leaflets (7–15 cm).",
        "bark_characteristics": "Smooth greenish-grey when young, becoming rough, dark brown, and flaky with maturity.",
        "flowering_info": "Long hanging racemes (30–50 cm) packed with bright golden-yellow five-petaled blooms (April–June).",
        "fruit_info": "Long cylindrical hard dark-brown pods (30–60 cm) divided internally by dark sweet sticky pulp.",
        "medicinal_uses": "Traditional Ayurvedic references document fruit pulp, bark, and leaves for gentle digestive/laxative and skin-related applications (traditional reference only — not medical advice).",
        "medicinal_tags": ["fruit", "bark", "leaves", "digestive", "skin", "respiratory"],
        "ecological_importance": "High-value nectar powerhouse for carpenter bees, honeybees, and butterfly larvae.",
        "environmental_benefits": "Drought-hardy native ornamental suited to sunny avenues and warm microclimates with manageable size.",
        "benefit_tags": ["pollinators", "biodiversity", "drought-tolerant", "shade"],
        "growing_conditions": "Full sun; tolerates dry rocky, sandy, and red loamy soils; low irrigation once established.",
        "geographical_distribution": "Native to the Indian subcontinent and Southeast Asia; abundant in dry deciduous forests of Karnataka and Bengaluru avenues.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy", "Rocky", "Compacted Urban"],
        "moisture": ["Dry", "Moderate"],
        "water_need": "Low",
        "temp_range_c": (16, 44),
        "rainfall_range_mm": (500, 1800),
        "space_needed": "Medium",
        "root_behavior": "Deep / Non-invasive",
        "canopy_size": "Medium",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.77,
        "biodiversity_score": 8,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "alstonia scholaris": {
        "common_name": "Scholar Tree / Saptaparni",
        "scientific_name": "Alstonia scholaris",
        "kannada_name": "ಸಪ್ತಪರ್ಣಿ (Saptaparni)",
        "family_name": "Apocynaceae",
        "species_category": "Native",
        "characteristics": "Tall graceful evergreen canopy tree with distinctive tiered horizontal branching and whorls of seven glossy leaves.",
        "leaf_characteristics": "Leathery dark-green oblanceolate leaves (10–20 cm) arranged characteristically in whorls of 5–7 around each node.",
        "bark_characteristics": "Greyish-brown, slightly rough with scattered lenticels; oozes bitter milky latex when cut.",
        "flowering_info": "Clusters of strongly fragrant greenish-white tubular flowers blooming in autumn (September–December).",
        "fruit_info": "Pairs of very slender pendulous green pods (20–40 cm) releasing feathery wind-dispersed seeds.",
        "medicinal_uses": "Traditional systems reference bark (Saptaparna) in classical formulations for respiratory-related and fever-support preparations (traditional reference only — not medical advice; note latex may irritate skin).",
        "medicinal_tags": ["bark", "respiratory", "skin"],
        "ecological_importance": "Good evergreen roosting and nectar tree for moths, nocturnal pollinators, and campus birds.",
        "environmental_benefits": "Fast-establishing shade canopy with strong air-pollution tolerance and compact root footprint.",
        "benefit_tags": ["shade", "dust-pm25", "pollinators", "urban-heat"],
        "growing_conditions": "Full sun to partial shade; adapts to loam, clay, and moist urban soils.",
        "geographical_distribution": "Native to the Indian subcontinent, Southeast Asia, and Australasia; widely planted across Bengaluru.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Red Loam", "Clay", "Sandy"],
        "moisture": ["Moderate", "Moist"],
        "water_need": "Moderate",
        "temp_range_c": (15, 40),
        "rainfall_range_mm": (700, 2600),
        "space_needed": "Medium",
        "root_behavior": "Moderate / Urban Tolerant",
        "canopy_size": "Large",
        "growth_rate": "fast",
        "maintenance": "Low",
        "wood_density": 0.41,
        "biodiversity_score": 7,
        "sample_photo": "",
        "is_medicinal": True,
    },
    "bambusa bambos": {
        "common_name": "Indian Thorny Bamboo",
        "scientific_name": "Bambusa bambos",
        "kannada_name": "ಬಿದಿರು (Bidiru)",
        "family_name": "Poaceae",
        "species_category": "Native",
        "characteristics": "Fast-growing clumping native giant grass forming dense fibrous root mats that stabilize low-lying slopes and absorb stormwater.",
        "leaf_characteristics": "Slender grass-like bright-green lanceolate leaves forming airy rustling plumes.",
        "bark_characteristics": "Hollow smooth green-to-golden jointed culms protected by curved nodal thorns.",
        "flowering_info": "Rare gregarious mast flowering once every several decades.",
        "fruit_info": "Small wheat-like caryopsis grains produced only after mast flowering.",
        "medicinal_uses": "Limited traditional references to young shoots and silica-rich nodal concretions (tabasheer) for respiratory-support traditions (not medical advice).",
        "medicinal_tags": ["respiratory"],
        "ecological_importance": "Provides dense nesting cover for sparrows, munias, and urban wildlife along campus perimeter edges.",
        "environmental_benefits": "Rapid biomass accumulation, bank erosion control, stormwater uptake, and sound/wind buffering.",
        "benefit_tags": ["riparian", "biodiversity", "dust-pm25", "high-carbon"],
        "growing_conditions": "Full sun to partial shade; perimeter drainage beds away from pathways (thorny clumps need space).",
        "geographical_distribution": "Native throughout India and Southeast Asia, especially Western Ghats and Karnataka moist zones.",
        "sunlight": ["Full Sun", "Partial Shade"],
        "soil_types": ["Clay", "Red Loam", "Sandy"],
        "moisture": ["Moist", "Waterlogged", "Moderate"],
        "water_need": "High",
        "temp_range_c": (15, 40),
        "rainfall_range_mm": (800, 3000),
        "space_needed": "Medium",
        "root_behavior": "Buttressed / Bank-stabilizing",
        "canopy_size": "Medium",
        "growth_rate": "fast",
        "maintenance": "Moderate",
        "wood_density": 0.60,
        "biodiversity_score": 7,
        "sample_photo": "",
        "is_medicinal": False,
    },
    "jacaranda mimosifolia": {
        "common_name": "Jacaranda",
        "scientific_name": "Jacaranda mimosifolia",
        "kannada_name": "ಜಕರಂದ (Jacaranda)",
        "family_name": "Bignoniaceae",
        "species_category": "Exotic",
        "characteristics": "Medium ornamental deciduous tree (native to South America) famous in Bengaluru for breathtaking blue-violet spring blooms.",
        "leaf_characteristics": "Finely divided feathery bipinnate fern-like leaves giving an airy dappled crown.",
        "bark_characteristics": "Greyish-brown, thin, smooth when young and finely fissured vertically with age.",
        "flowering_info": "Large terminal panicles of trumpet-shaped lavender-blue flowers (March–May), drawing bees.",
        "fruit_info": "Flat circular woody brown disk-like seed capsules (4–6 cm) releasing papery winged seeds.",
        "medicinal_uses": "Minimal documented medicinal use in India; primarily grown as an ornamental avenue tree (not medical advice).",
        "medicinal_tags": [],
        "ecological_importance": "Provides seasonal spring nectar for bees; pair with native species for year-round campus biodiversity.",
        "environmental_benefits": "Moderate dappled shade and visual cooling along wide avenues.",
        "benefit_tags": ["pollinators", "shade", "urban-heat"],
        "growing_conditions": "Full sun; well-drained red loam or sandy soil; avoid waterlogging.",
        "geographical_distribution": "Native to south-central South America; widely cultivated across temperate-tropical highland cities including Bengaluru.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy"],
        "moisture": ["Moderate", "Dry"],
        "water_need": "Moderate",
        "temp_range_c": (14, 38),
        "rainfall_range_mm": (600, 1500),
        "space_needed": "Medium",
        "root_behavior": "Moderate / Urban Tolerant",
        "canopy_size": "Medium",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.56,
        "biodiversity_score": 5,
        "sample_photo": "",
        "is_medicinal": False,
    },
    "peltophorum pterocarpum": {
        "common_name": "Copper Pod / Yellow Flame Tree",
        "scientific_name": "Peltophorum pterocarpum",
        "kannada_name": "ಹಳದಿ ಗುಲ್ಮೊಹರ್ (Haladi Gulmohar)",
        "family_name": "Fabaceae",
        "species_category": "Exotic",
        "characteristics": "Broad urban avenue shade tree (native to tropical SE Asia/northern Australia) producing bright yellow blooms and copper-red pods.",
        "leaf_characteristics": "Large bipinnate dark-green feathery leaves shedding briefly in dry heat before rapid spring flush.",
        "bark_characteristics": "Grey, fairly smooth when young and lightly furrowed with age.",
        "flowering_info": "Erect terminal panicles of bright golden-yellow flowers with crinkled petals (March–June and Sept–Oct).",
        "fruit_info": "Flat copper-red winged pods (5–10 cm) hanging in dense rusty-brown clusters.",
        "medicinal_uses": "Limited documented medicinal use in local urban forestry; cultivated chiefly for avenue shade (not medical advice).",
        "medicinal_tags": [],
        "ecological_importance": "Good nectar source for urban bees and nesting shelter; exotic species best balanced with native figs/neem/honge.",
        "environmental_benefits": "Broad heat-island cooling canopy, good dust tolerance, and hardy urban survival.",
        "benefit_tags": ["shade", "urban-heat", "pollinators", "dust-pm25"],
        "growing_conditions": "Full sun; tolerates compacted urban soil, heat, and mild drought; moderate spacing required.",
        "geographical_distribution": "Native to coastal Southeast Asia and northern Australia; widely planted across Bengaluru.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy", "Compacted Urban"],
        "moisture": ["Dry", "Moderate"],
        "water_need": "Low",
        "temp_range_c": (18, 42),
        "rainfall_range_mm": (600, 2200),
        "space_needed": "Large",
        "root_behavior": "Moderate / Urban Tolerant",
        "canopy_size": "Large",
        "growth_rate": "fast",
        "maintenance": "Low",
        "wood_density": 0.61,
        "biodiversity_score": 5,
        "sample_photo": "",
        "is_medicinal": False,
    },
    "tabebuia rosea": {
        "common_name": "Pink Trumpet Tree",
        "scientific_name": "Tabebuia rosea",
        "kannada_name": "ಪಿಂಕ್ ತಬೆಬುಯಾ (Pink Tabebuia)",
        "family_name": "Bignoniaceae",
        "species_category": "Exotic",
        "characteristics": "Medium avenue ornamental (native to Central/South America) famed for fleeting clouds of rosy-pink blooms during Bengaluru spring.",
        "leaf_characteristics": "Palmately compound leaves bearing 5 glossy elliptic leaflets radiating from a central point.",
        "bark_characteristics": "Pale greyish-brown bark, rough and deeply furrowed in mature trunks.",
        "flowering_info": "Dense bouquets of pale-pink to lavender trumpet-shaped flowers (January–April) after brief leaf drop.",
        "fruit_info": "Slender cylindrical pods (20–35 cm) splitting to scatter translucent papery winged seeds.",
        "medicinal_uses": "Not documented as a medicinal staple in India; grown primarily as an ornamental boulevard tree (not medical advice).",
        "medicinal_tags": [],
        "ecological_importance": "Provides seasonal nectar for bees and sunbirds.",
        "environmental_benefits": "Moderate shade and spring urban cooling along sidewalks.",
        "benefit_tags": ["pollinators", "shade", "urban-heat"],
        "growing_conditions": "Full sun; well-drained loam; moderate space and water.",
        "geographical_distribution": "Native to Mexico, Central America, and northern South America; extensively planted in Bengaluru parks and streets.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Sandy"],
        "moisture": ["Moderate", "Dry"],
        "water_need": "Moderate",
        "temp_range_c": (16, 40),
        "rainfall_range_mm": (700, 2200),
        "space_needed": "Medium",
        "root_behavior": "Moderate / Urban Tolerant",
        "canopy_size": "Medium",
        "growth_rate": "medium",
        "maintenance": "Low",
        "wood_density": 0.54,
        "biodiversity_score": 5,
        "sample_photo": "",
        "is_medicinal": False,
    },
    "spathodea campanulata": {
        "common_name": "African Tulip Tree",
        "scientific_name": "Spathodea campanulata",
        "kannada_name": "ನೀರುಕಾಯಿ ಮರ (Neerukayi Mara)",
        "family_name": "Bignoniaceae",
        "species_category": "Exotic",
        "characteristics": "Fast-growing exotic ornamental (tropical Africa origin) with orange-scarlet blooms; brittle timber increases storm-drop risk.",
        "leaf_characteristics": "Opposite imparipinnate glossy dark-green leaves (30–45 cm) with 9–17 elliptic leaflets.",
        "bark_characteristics": "Smooth pale greyish-brown bark, sometimes slightly fissured; soft lightweight wood.",
        "flowering_info": "Large upward-cupped fiery orange-scarlet tulip-like flowers holding nectar and rainwater.",
        "fruit_info": "Boat-shaped erect brown woody pods (15–25 cm) splitting to release filmy winged seeds.",
        "medicinal_uses": "Not recommended as a primary medicinal tree in India; monitor as an exotic species (not medical advice).",
        "medicinal_tags": [],
        "ecological_importance": "Note: listed as invasive in parts of the tropics; brittle limbs are storm-prone, so native alternatives are strongly preferred for campus replanting.",
        "environmental_benefits": "Rapid shade cover, though low long-term carbon durability compared to dense native hardwoods.",
        "benefit_tags": ["shade"],
        "growing_conditions": "Full sun; moist soil; avoid planting near parking lots or walkways due to brittle falling branches.",
        "geographical_distribution": "Native to tropical West and Central Africa; naturalized across humid tropics including parts of Bengaluru.",
        "sunlight": ["Full Sun"],
        "soil_types": ["Red Loam", "Clay"],
        "moisture": ["Moderate", "Moist"],
        "water_need": "Moderate",
        "temp_range_c": (18, 38),
        "rainfall_range_mm": (900, 2500),
        "space_needed": "Large",
        "root_behavior": "Shallow / Wide",
        "canopy_size": "Large",
        "growth_rate": "fast",
        "maintenance": "High",
        "wood_density": 0.34,
        "biodiversity_score": 3,
        "sample_photo": "",
        "is_medicinal": False,
    },
}

# Synonym aliases mapping alternate binomials to canonical entries.
SPECIES_ALIASES: dict[str, str] = {
    "michelia champaca": "magnolia champaca",
    "polyalthia longifolia": "monoon longifolium",
    "eugenia jambolana": "syzygium cumini",
    "emblica officinalis": "phyllanthus emblica",
    "millettia pinnata": "pongamia pinnata",
}

# Public read-only alias preserving backward compatibility with `from services.botanical_ai import VERIFIED_SPECIES_KB`.
VERIFIED_SPECIES_KB: dict[str, dict[str, Any]] = dict(CANONICAL_SPECIES_KB)
for _alias, _target in SPECIES_ALIASES.items():
    VERIFIED_SPECIES_KB[_alias] = CANONICAL_SPECIES_KB[_target]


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
    parts = key.split()
    if len(parts) >= 2:
        binomial = f"{parts[0]} {parts[1]}"
        if binomial in VERIFIED_SPECIES_KB:
            return dict(VERIFIED_SPECIES_KB[binomial])
    for entry in CANONICAL_SPECIES_KB.values():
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
            headers={"User-Agent": "BMSITMTreeInventory/3.0"},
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


def _blank_kb_payload(sci: str, common: str = "", family: str = "", usage_key: str = "", source_label: str = "") -> dict[str, Any]:
    return {
        "common_name": common or sci,
        "scientific_name": sci,
        "kannada_name": "",
        "family_name": family,
        "species_category": "Native",
        "characteristics": "Refer to linked GBIF / Kew POWO / World Flora Online records for verified botanical characteristics.",
        "leaf_characteristics": "Not documented in local reference; consult linked botanical databases.",
        "bark_characteristics": "Not documented in local reference; consult linked botanical databases.",
        "flowering_info": "Not documented in local reference.",
        "fruit_info": "Not documented in local reference.",
        "ecological_importance": "Not documented in local reference; consult India Biodiversity Portal or Kew POWO.",
        "medicinal_uses": "No verified medicinal record in local reference (traditional uses only when documented — not medical advice).",
        "environmental_benefits": "Consult verified regional urban forestry references before claiming site-specific benefits.",
        "growing_conditions": "Not documented in local reference.",
        "geographical_distribution": "Consult GBIF / Kew POWO distribution records.",
        "wood_density": None,
        "gbif_usage_key": usage_key,
        "gbif_verified": bool(usage_key),
        "links": build_botanical_links(sci, usage_key),
        "source_label": source_label or "GBIF Backbone Taxonomy (Live)",
    }


def search_species_catalog_and_gbif(query: str, limit: int = 8) -> dict[str, Any]:
    """Search verified local reference KB plus live GBIF species suggestions."""
    q = (query or "").strip()
    if not q:
        return {"query": "", "results": [], "gbif_online": False}

    ql = q.lower()
    seen: set[str] = set()
    results: list[dict[str, Any]] = []

    for entry in CANONICAL_SPECIES_KB.values():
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
                entry["medicinal_uses"],
                entry["environmental_benefits"],
                " ".join(entry.get("medicinal_tags", [])),
                " ".join(entry.get("benefit_tags", [])),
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
            headers={"User-Agent": "BMSITMTreeInventory/3.0"},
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
                if local:
                    entry = dict(local)
                    entry["family_name"] = item.get("family") or local.get("family_name", "")
                    entry["gbif_usage_key"] = usage_key
                    entry["gbif_verified"] = True
                    entry["links"] = build_botanical_links(sci, usage_key)
                    entry["source_label"] = "Verified Local KB + GBIF"
                    results.append(entry)
                else:
                    results.append(
                        _blank_kb_payload(
                            sci=sci,
                            common=sci,
                            family=item.get("family") or "",
                            usage_key=usage_key,
                            source_label="GBIF Backbone Taxonomy (Live)",
                        )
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
    """Attach GBIF verification and rich verified botanical metadata to an AI candidate."""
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

    base = dict(local) if local else _blank_kb_payload(accepted_sci, common_name, family, usage_key, provider)
    base.update(
        {
            "common_name": common_name,
            "scientific_name": accepted_sci,
            "kannada_name": local["kannada_name"] if local else "",
            "family_name": family,
            "species_category": local["species_category"] if local else "Native",
            "confidence_pct": round(float(confidence_pct), 1) if confidence_pct is not None else None,
            "gbif_verified": bool(gbif),
            "gbif_usage_key": usage_key,
            "links": build_botanical_links(accepted_sci, usage_key),
            "provider": provider,
        }
    )
    return base


# ---------------------------------------------------------------------------
# Module 1: AI-Based Multi-Photo Tree Identification
# ---------------------------------------------------------------------------


def _identify_with_plantnet_multi(
    images: list[tuple[bytes, str, str, str]],
    api_key: str,
) -> dict[str, Any]:
    """Call Pl@ntNet Identify API v2 with 1–5 organ photographs."""
    url = f"https://my-api.plantnet.org/v2/identify/all?api-key={urllib.parse.quote(api_key)}&nb-results=3&lang=en"
    files_payload = []
    organs_payload = []
    for img_bytes, filename, mime_type, organ in images[:5]:
        clean_organ = organ.strip().lower() if organ and organ.strip().lower() in ALLOWED_ORGANS else "auto"
        files_payload.append(("images", (filename, img_bytes, mime_type)))
        organs_payload.append(("organs", clean_organ))

    resp = requests.post(url, files=files_payload, data=organs_payload, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"Pl@ntNet API returned HTTP {resp.status_code}: {resp.text[:220]}")

    payload = resp.json()
    raw_results = payload.get("results") or []
    matches = []
    for item in raw_results[:3]:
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

    low_conf = not matches or ((matches[0]["confidence_pct"] or 0.0) < 60.0)
    return {
        "mode": "live_ai",
        "provider": "Pl@ntNet Identify API v2",
        "photos_analyzed": len(files_payload),
        "matches": matches,
        "low_confidence": low_conf,
        "message": (
            f"Identified top {len(matches)} probable match(es) from {len(files_payload)} photograph(s) using Pl@ntNet AI and cross-checked with GBIF."
            + (" Confidence is below 60% — please add clear close-up photos of leaves, bark, flowers, or fruit to verify." if low_conf and matches else "")
            if matches
            else "Pl@ntNet could not confidently match a plant species. Please upload clearer close-ups of leaves, bark, flowers, fruits, or the whole tree."
        ),
        "health_disclaimer": (
            "AI predictions are probabilistic — never 100% certain. Species ID does NOT diagnose tree health or measure girth/height. "
            "Verify carefully before saving."
        ),
    }


def _identify_with_gemini_multi(
    images: list[tuple[bytes, str, str, str]],
    api_key: str,
) -> dict[str, Any]:
    """Call Google Gemini Vision REST API with 1–5 photographs."""
    model = (os.environ.get("GEMINI_MODEL") or "gemini-flash-lite-latest").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={urllib.parse.quote(api_key)}"

    parts: list[dict[str, Any]] = [
        {
            "text": (
                "You are a conservative botanical identification assistant analyzing tree photograph(s). "
                "Identify up to the top 3 most probable tree species using strictly visual evidence. "
                "Never invent fake scientific names. Express honest uncertainty in confidence_pct (0-100; do NOT claim 100%). "
                "Return ONLY valid JSON: {\"candidates\": [{\"scientific_name\": \"Genus species\", "
                "\"common_name\": \"...\", \"family_name\": \"...\", \"confidence_pct\": 0-100}]}. "
                "Do NOT invent health diagnoses or physical girth/height measurements."
            )
        }
    ]
    for img_bytes, _fname, mime_type, organ in images[:5]:
        parts.append({"text": f"Photo organ label provided by user: {organ}."})
        parts.append({"inline_data": {"mime_type": mime_type, "data": base64.b64encode(img_bytes).decode("ascii")}})

    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    resp = requests.post(url, json=body, timeout=30)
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
            conf_val = max(0.0, min(99.0, float(conf))) if conf is not None else None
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

    low_conf = not matches or ((matches[0]["confidence_pct"] or 0.0) < 60.0)
    return {
        "mode": "live_ai",
        "provider": f"Google Gemini Vision ({model})",
        "photos_analyzed": len(images[:5]),
        "matches": matches,
        "low_confidence": low_conf,
        "message": (
            f"Identified top {len(matches)} probable match(es) using Gemini Vision and cross-checked with GBIF."
            + (" Confidence is low — try adding photos of leaves, bark, flowers, or fruits." if low_conf and matches else "")
            if matches
            else "No confident tree match returned. Please provide clearer photos of leaves, bark, flowers, or fruits."
        ),
        "health_disclaimer": (
            "AI predictions are probabilistic — never 100% certain. Species ID does NOT diagnose tree health or measure girth/height."
        ),
    }


def get_ai_provider_status() -> dict[str, Any]:
    """Return honest configuration state of live AI providers."""
    has_plantnet = bool((os.environ.get("PLANTNET_API_KEY") or "").strip())
    has_gemini = bool((os.environ.get("GEMINI_API_KEY") or "").strip())
    gemini_model = (os.environ.get("GEMINI_MODEL") or "gemini-flash-lite-latest").strip()
    if has_plantnet:
        active = "Pl@ntNet Identify API v2"
        configured = True
    elif has_gemini:
        active = f"Google Gemini Vision ({gemini_model})"
        configured = True
    else:
        active = "Unconfigured (Manual + Live GBIF Search active)"
        configured = False
    return {
        "configured": configured,
        "active_provider": active,
        "plantnet_configured": has_plantnet,
        "gemini_configured": has_gemini,
        "gemini_model": gemini_model,
        "health_ai_mode": (
            f"Gemini Vision Preliminary Screening ({gemini_model})"
            if has_gemini
            else "Local Color/Canopy Indicator Screening (Fallback — NOT a disease diagnosis model)"
        ),
        "gbif_note": "GBIF taxonomy verification requires no API key (requires internet).",
    }


def identify_tree_images(images: list[tuple[bytes, str, str, str]]) -> dict[str, Any]:
    """Run live AI tree identification across 1–5 organ photos, or return honest fallback."""
    plantnet_key = (os.environ.get("PLANTNET_API_KEY") or "").strip()
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()

    if not images:
        return {"mode": "error", "matches": [], "message": "No image provided."}

    if plantnet_key:
        try:
            return _identify_with_plantnet_multi(images, plantnet_key)
        except Exception as exc:
            error_note = str(exc)
            if gemini_key:
                try:
                    return _identify_with_gemini_multi(images, gemini_key)
                except Exception as exc2:
                    error_note = f"{error_note}; Gemini fallback failed: {exc2}"
            return {
                "mode": "error",
                "provider": "Pl@ntNet Identify API v2",
                "matches": [],
                "low_confidence": True,
                "message": f"Live AI identification failed ({error_note}). Use GBIF / Reference search below to select the species manually.",
                "reference_options": _default_reference_options(),
                "health_disclaimer": "No fake AI prediction was generated. Verify manually.",
            }

    if gemini_key:
        try:
            return _identify_with_gemini_multi(images, gemini_key)
        except Exception as exc:
            return {
                "mode": "error",
                "provider": "Google Gemini Vision",
                "matches": [],
                "low_confidence": True,
                "message": f"Live AI identification failed ({exc}). Use GBIF / Reference search below to select the species manually.",
                "reference_options": _default_reference_options(),
                "health_disclaimer": "No fake AI prediction was generated. Verify manually.",
            }

    return {
        "mode": "unconfigured_ai",
        "provider": "Manual Reference / GBIF Verification (No AI API Key Set)",
        "matches": [],
        "low_confidence": True,
        "photos_analyzed": len(images),
        "message": (
            "Photograph(s) validated and staged for registration. Live AI species identification is not active because "
            "neither PLANTNET_API_KEY (free 500/day at my.plantnet.org) nor GEMINI_API_KEY is configured on this server. "
            "No fake AI prediction or confidence score was fabricated. Select the verified species below or search GBIF live."
        ),
        "reference_options": _default_reference_options(),
        "health_disclaimer": (
            "Always confirm species with reliable botanical sources and record height, girth, and health on site."
        ),
    }


def identify_tree_image(image_bytes: bytes, filename: str, mime_type: str = "image/jpeg", organ: str = "leaf") -> dict[str, Any]:
    """Backward-compatible single-image wrapper."""
    return identify_tree_images([(image_bytes, filename, mime_type, organ)])


def _default_reference_options() -> list[dict[str, Any]]:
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
        entry = dict(CANONICAL_SPECIES_KB[key])
        entry["confidence_pct"] = None  # Explicitly null: NOT an AI guess!
        entry["gbif_verified"] = False
        entry["gbif_usage_key"] = ""
        entry["links"] = build_botanical_links(entry["scientific_name"])
        entry["provider"] = "Verified Local Botanical KB (Manual Choice)"
        options.append(entry)
    return options


# ---------------------------------------------------------------------------
# Module 7: AI-Based Preliminary Tree Health Visual Screening
# ---------------------------------------------------------------------------


def _local_canopy_color_screening(image_bytes: bytes) -> dict[str, Any]:
    """Honest deterministic Pillow color/canopy indicator screening (zero hallucination)."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGB")
        # Resize only an in-memory working copy for fast analysis; original file stays untouched!
        work = rgb.copy()
        work.thumbnail((256, 256))
        if hasattr(work, "get_flattened_data"):
            pixels = list(work.get_flattened_data())
            hsv_pixels = list(work.convert("HSV").get_flattened_data())
        else:
            pixels = list(work.getdata())
            hsv_pixels = list(work.convert("HSV").getdata())
        gray = work.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        edge_var = ImageStat.Stat(edges).stddev[0]
        brightness = ImageStat.Stat(gray).mean[0]

    total = max(1, len(pixels))
    green_cnt = 0
    yellow_cnt = 0
    brown_dry_cnt = 0
    dark_gap_cnt = 0

    for (r, g, b), (h, s, v) in zip(pixels, hsv_pixels):
        # Hue in Pillow HSV is 0..255 (approx 0..360° mapped).
        hue_deg = (h / 255.0) * 360.0
        sat_pct = s / 255.0
        val_pct = v / 255.0
        if val_pct < 0.16:
            dark_gap_cnt += 1
        elif 68 <= hue_deg <= 165 and sat_pct >= 0.18 and g > r * 0.98 and g > b * 1.05:
            green_cnt += 1
        elif 36 <= hue_deg < 68 and sat_pct >= 0.25 and val_pct >= 0.25:
            yellow_cnt += 1
        elif 10 <= hue_deg < 38 and sat_pct >= 0.22 and 0.16 <= val_pct <= 0.72 and r > g > b:
            brown_dry_cnt += 1

    green_pct = round((green_cnt / total) * 100.0, 1)
    yellow_pct = round((yellow_cnt / total) * 100.0, 1)
    brown_pct = round((brown_dry_cnt / total) * 100.0, 1)
    dark_pct = round((dark_gap_cnt / total) * 100.0, 1)
    foliage_total = max(1.0, green_pct + yellow_pct + brown_pct)
    chlorosis_share = round((yellow_pct / foliage_total) * 100.0, 1)
    dry_share = round((brown_pct / foliage_total) * 100.0, 1)

    symptoms: list[str] = []
    recommendations: list[str] = []
    priority = "Low"
    assessment = "Preliminary color screening shows predominantly green canopy tones with no strong chlorosis signal."

    if brightness < 55:
        symptoms.append("Very dark / underexposed photograph — color indicators are unreliable.")
        recommendations.append("Retake photo in natural daylight without strong backlight.")
    if edge_var < 16:
        symptoms.append("Low edge sharpness — image may be blurry or too distant.")
        recommendations.append("Capture closer, steady shots of leaves, twigs, and trunk.")

    if yellow_pct >= 10 or chlorosis_share >= 24:
        symptoms.append(f"Elevated yellow/pale-green pixels ({yellow_pct}% of frame; {chlorosis_share}% of foliage tones) — possible chlorosis or seasonal yellowing.")
        recommendations.append("Inspect leaves on site for nutrient deficiency, waterlogging, or pest feeding.")
        priority = "Medium"
    if brown_pct >= 18 or dry_share >= 35:
        symptoms.append(f"Notable brown/dry tones ({brown_pct}% of frame; {dry_share}% of foliage tones) — may indicate bark exposure, dry branches, or leaf scorch.")
        recommendations.append("Check twigs for brittleness/dryness and verify soil moisture near the root zone.")
        priority = "High" if (brown_pct >= 28 or green_pct < 12) else "Medium"
    if green_pct < 10 and (brown_pct >= 15 or yellow_pct >= 8):
        symptoms.append(f"Very low green pixel ratio ({green_pct}%) — possible severe defoliation, dry season drop, or non-canopy framing.")
        priority = "High"
        recommendations.append("Perform an immediate on-site check to distinguish seasonal deciduous leaf drop from stress/dieback.")

    if not symptoms:
        symptoms.append("No elevated yellowing or browning spikes detected in RGB/HSV frame ratios.")
        recommendations.append("Continue routine seasonal visual inspection (check trunk base, bark, pests, and crown balance on site).")
        assessment = "Preliminary color ratios appear balanced green. Physical expert inspection is still required to confirm tree health."
    else:
        assessment = (
            "Color/canopy indicators flagged visual anomalies worthy of on-site follow-up. "
            "Because tree bark, soil, walls, and sunlight also affect pixel colors, this CANNOT diagnose disease."
        )

    return {
        "mode": "pixel_heuristic",
        "is_validated_disease_model": False,
        "provider": "Local Color/Canopy Indicator Screening (Pillow RGB/HSV — Fallback)",
        "preliminary_assessment": assessment,
        "confidence_pct": None,  # Honest: heuristic color stats are NOT ML probabilities.
        "confidence_note": "No calibrated ML probability — fallback pixel-ratio screening only (configure GEMINI_API_KEY for vision-language screening).",
        "inspection_priority": priority,
        "indicators": {
            "green_canopy_pct": green_pct,
            "yellow_discoloration_pct": yellow_pct,
            "brown_dry_pct": brown_pct,
            "dark_gap_pct": dark_pct,
            "brightness_mean": round(brightness, 1),
            "sharpness_index": round(edge_var, 1),
        },
        "visible_observations": {
            "leaf_discoloration": "Possible yellowing detected" if (yellow_pct >= 10 or chlorosis_share >= 24) else "No strong yellowing ratio",
            "defoliation": "Low green cover — inspect crown density manually" if green_pct < 10 else "Moderate-to-good green pixels in frame",
            "dry_branches": "Elevated brown tones — verify bark vs dry twigs manually" if (brown_pct >= 18 or dry_share >= 35) else "Cannot separate bark from twigs reliably without vision AI",
            "visible_damage": "Requires manual on-site or vision-AI inspection",
            "crown_condition": "Cannot be confirmed from color ratios alone",
            "trunk_damage": "Inspect trunk base manually for cavities, fungi, or cracks",
        },
        "visible_symptoms": symptoms,
        "recommendations": recommendations,
        "disclaimer": (
            "IMPORTANT: Preliminary automated visual screening ONLY — NOT a confirmed botanical disease diagnosis or certified arborist assessment. "
            "Always verify on site with an expert."
        ),
    }


def _analyze_health_with_gemini(image_bytes: bytes, mime_type: str, api_key: str) -> dict[str, Any]:
    """Call Gemini Vision API for cautious preliminary visual health indicator screening."""
    model = (os.environ.get("GEMINI_MODEL") or "gemini-flash-lite-latest").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={urllib.parse.quote(api_key)}"
    b64 = base64.b64encode(image_bytes).decode("ascii")

    prompt = (
        "You are a cautious arboriculture visual-screening assistant. Analyze ONLY clearly visible health indicators in this tree photograph. "
        "Do NOT diagnose specific pathogens, fungal species, or viral diseases as fact. Clearly express uncertainty. "
        "Return ONLY valid JSON with these exact keys:\n"
        "- preliminary_assessment (string, 1-2 sentences)\n"
        "- confidence_pct (number 0-90, honest visual-clarity confidence)\n"
        "- inspection_priority ('Low' | 'Medium' | 'High' | 'Urgent')\n"
        "- visible_observations (object with keys: leaf_discoloration, defoliation, dry_branches, visible_damage, crown_condition, trunk_damage)\n"
        "- visible_symptoms (array of short strings)\n"
        "- recommendations (array of practical next inspection steps)\n"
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
    resp = requests.post(url, json=body, timeout=30)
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
    priority = str(parsed.get("inspection_priority") or "Medium").title()
    if priority not in {"Low", "Medium", "High", "Urgent"}:
        priority = "Medium"
    try:
        conf_val = max(0.0, min(90.0, float(parsed.get("confidence_pct"))))
    except (ValueError, TypeError):
        conf_val = None

    return {
        "mode": "gemini_vision",
        "is_validated_disease_model": False,
        "provider": f"Google Gemini Vision ({model}) — Preliminary Visual Screening",
        "preliminary_assessment": str(parsed.get("preliminary_assessment") or "Visual screening completed; confirm on site."),
        "confidence_pct": round(conf_val, 1) if conf_val is not None else None,
        "confidence_note": "Preliminary visual-clarity confidence from a general vision-language model — NOT a validated disease classifier.",
        "inspection_priority": priority,
        "visible_observations": parsed.get("visible_observations") or {},
        "visible_symptoms": [str(s) for s in (parsed.get("visible_symptoms") or [])[:8]],
        "recommendations": [str(r) for r in (parsed.get("recommendations") or [])[:6]],
        "disclaimer": (
            "IMPORTANT: AI-generated preliminary visual observations ONLY — NOT a verified expert assessment or confirmed disease diagnosis. "
            "Have a qualified botanist/arborist inspect stressed or damaged trees."
        ),
    }


def analyze_tree_health_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> dict[str, Any]:
    """Analyze visible tree health indicators using Gemini Vision or honest local Pillow screening."""
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if gemini_key:
        try:
            return _analyze_health_with_gemini(image_bytes, mime_type, gemini_key)
        except Exception as exc:
            fallback = _local_canopy_color_screening(image_bytes)
            fallback["fallback_reason"] = f"Gemini Vision unavailable ({exc}); ran local color/canopy screening."
            return fallback
    return _local_canopy_color_screening(image_bytes)


# ---------------------------------------------------------------------------
# Module 4: Advanced Intelligent Search & Discovery
# ---------------------------------------------------------------------------

SEARCH_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "good", "help", "helpful",
    "in", "is", "me", "more", "of", "on", "or", "related", "show", "suitable", "that", "the",
    "to", "traditionally", "traditional", "tree", "trees", "used", "useful", "with", "medicine",
    "medicinal", "benefit", "benefits", "potential", "species", "campus", "which", "find", "list",
}

INTENT_SYNONYMS: dict[str, list[str]] = {
    "diabetes": ["diabetes", "diabetic", "antidiabetic", "glycemic", "blood sugar", "sugar", "jamboline"],
    "skin": ["skin", "dermatological", "topical", "wound", "karanja", "poultice", "antifungal", "antiseptic"],
    "respiratory": ["respiratory", "cough", "asthma", "throat", "breathing", "airway", "rasayana", "cold"],
    "heart": ["heart", "cardio", "cardioprotective", "cardiac", "blood pressure", "arjuna"],
    "digestive": ["digestive", "stomach", "laxative", "gut", "digestion", "tamarind", "astringent"],
    "oral": ["oral", "dental", "tooth", "teeth", "gum", "oral-care"],
    "antimicrobial": ["antimicrobial", "antibacterial", "antifungal", "antiseptic", "infection"],
    "bark": ["bark", "stem bark"],
    "leaves": ["leaf", "leaves", "foliage"],
    "fruit": ["fruit", "fruits", "berry", "berries", "pulp", "plum", "gooseberry"],
    "seeds": ["seed", "seeds", "kernel", "oil"],
    "carbon": ["carbon", "co2", "sequestration", "biomass", "sink", "high-carbon", "climate"],
    "shade": ["shade", "canopy", "umbrella", "cooling", "cool"],
    "heat": ["heat", "urban heat", "uv", "hot", "temperature", "heat-island"],
    "pollinators": ["pollinator", "pollinators", "bee", "bees", "butterfly", "butterflies", "nectar", "sunbird"],
    "biodiversity": ["biodiversity", "bird", "birds", "bat", "bats", "wildlife", "habitat", "keystone", "ecological"],
    "dust": ["dust", "pollution", "pm2.5", "apti", "exhaust", "air quality", "roadside", "bio-filter"],
}


def _extract_search_tokens(raw_query: str) -> tuple[list[str], list[str]]:
    """Return raw meaningful terms plus expanded canonical intent keys."""
    q = (raw_query or "").strip().lower()
    if not q:
        return [], []
    cleaned = re.sub(r"[^a-z0-9\u0C80-\u0CFF.\-]+", " ", q)
    words = [w for w in cleaned.split() if len(w) >= 2 and w not in SEARCH_STOP_WORDS]
    intents: list[str] = []
    for intent_key, syns in INTENT_SYNONYMS.items():
        if any(s in q for s in syns):
            intents.append(intent_key)
    return words, intents


def smart_search_trees(
    trees: list[dict[str, Any]],
    query_text: str = "",
    category: str = "All",
    status: str = "All",
    zone: str = "All",
    source: str = "All",
    medicinal_filter: str = "",
    benefit_filter: str = "",
) -> list[dict[str, Any]]:
    """Intelligent multi-attribute search across ID, names, medicinal uses, environmental benefits, zone & health."""
    q_raw = (query_text or "").strip().lower()
    words, intents = _extract_search_tokens(query_text)
    med_q = (medicinal_filter or "").strip().lower()
    ben_q = (benefit_filter or "").strip().lower()

    results: list[dict[str, Any]] = []
    for t in trees:
        if category and category != "All":
            if category == "NativeGroup":
                if t.get("species_category") not in ("Native", "Medicinal"):
                    continue
            elif t.get("species_category") != category:
                continue
        if status and status != "All":
            if not _status_matches_filter(t.get("health_status", ""), status):
                continue
        if zone and zone != "All" and (t.get("zone_name") or "") != zone:
            continue
        if source and source != "All" and (t.get("record_source") or "verified") != source:
            continue

        local = lookup_local_species(t.get("scientific_name", "")) or {}
        med_text = " ".join([
            t.get("medicinal_uses") or "",
            " ".join(local.get("medicinal_tags", [])),
        ]).lower()
        ben_text = " ".join([
            t.get("environmental_benefits") or "",
            t.get("ecological_uses") or "",
            " ".join(local.get("benefit_tags", [])),
        ]).lower()

        if med_q and med_q != "all":
            syns = INTENT_SYNONYMS.get(med_q, [med_q])
            if not any(s in med_text for s in syns):
                continue

        if ben_q and ben_q != "all":
            if ben_q == "high-carbon":
                if (t.get("metrics", {}).get("co2_stored_kg", 0) < 500) and ("high-carbon" not in local.get("benefit_tags", [])):
                    continue
            else:
                syns = INTENT_SYNONYMS.get(ben_q, [ben_q])
                if not any(s in ben_text for s in syns):
                    continue

        match_reasons: list[str] = []
        score = 0

        if q_raw:
            id_name_fields = " ".join([
                t.get("tree_code") or "",
                t.get("common_name") or "",
                t.get("scientific_name") or "",
                t.get("kannada_name") or "",
                t.get("family_name") or "",
            ]).lower()
            full_hay = " ".join([
                id_name_fields,
                t.get("zone_name") or "",
                t.get("health_status") or "",
                t.get("micro_environment") or "",
                t.get("characteristics") or "",
                med_text,
                ben_text,
            ]).lower()

            if q_raw in (t.get("tree_code") or "").lower():
                score += 100
                match_reasons.append(f"Tree ID match: {t.get('tree_code')}")
            elif q_raw in id_name_fields:
                score += 80
                match_reasons.append("Name / scientific / Kannada match")
            elif q_raw in full_hay:
                score += 55
                match_reasons.append("Direct keyword match")

            # Intent-based semantic expansion
            matched_intents = []
            for ik in intents:
                syns = INTENT_SYNONYMS[ik]
                if ik in {"carbon", "shade", "heat", "pollinators", "biodiversity", "dust"}:
                    if ik == "carbon" and (t.get("metrics", {}).get("co2_stored_kg", 0) >= 800 or "high-carbon" in local.get("benefit_tags", [])):
                        score += 40
                        matched_intents.append("High carbon sequestration")
                    elif any(s in ben_text for s in syns):
                        score += 32
                        matched_intents.append(f"Benefit: {ik.title()}")
                else:
                    if any(s in med_text for s in syns):
                        score += 35
                        matched_intents.append(f"Traditional medicinal: {ik.title()}")
            if matched_intents:
                match_reasons.extend(matched_intents)

            # Individual token fallback
            if words:
                hit_words = [w for w in words if w in full_hay]
                if hit_words:
                    score += 10 * len(hit_words)
                    if not match_reasons:
                        match_reasons.append("Matched: " + ", ".join(hit_words[:4]))

            if score == 0:
                continue

        elif med_q and med_q != "all":
            match_reasons.append(f"Traditional medicinal: {med_q.title()}")
            score = 20
        elif ben_q and ben_q != "all":
            match_reasons.append(f"Environmental benefit: {ben_q.replace('-', ' ').title()}")
            score = 20

        enriched = dict(t)
        enriched["match_score"] = score
        enriched["match_reasons"] = match_reasons
        results.append(enriched)

    if q_raw:
        results.sort(key=lambda item: (-item["match_score"], item.get("tree_code") or ""))
    return results


def _status_matches_filter(tree_status: str, filter_val: str) -> bool:
    a = (tree_status or "").strip().lower()
    b = (filter_val or "").strip().lower()
    if a == b:
        return True
    # Map legacy stored values seamlessly to the 5 standardized categories.
    if b == "critical" and a in ("critical / dry", "critical"):
        return True
    if b == "dry / dead" and a in ("dry / dead", "dead", "dry"):
        return True
    if b == "lost / removed" and a in ("lost / removed", "no more (removed/fallen)"):
        return True
    if b == "no more (removed/fallen)" and a in ("lost / removed", "no more (removed/fallen)"):
        return True
    return False


def build_search_suggestions(trees: list[dict[str, Any]], query: str = "", limit: int = 10) -> list[dict[str, str]]:
    """Build intelligent autocomplete suggestions from live DB + curated intent prompts."""
    q = (query or "").strip().lower()
    suggestions: list[dict[str, str]] = []
    seen: set[str] = set()

    curated_prompts = [
        ("Trees useful for diabetes-related traditional medicine", "Medicinal Use"),
        ("Trees used traditionally for skin-related applications", "Medicinal Use"),
        ("Trees traditionally used for respiratory complaints", "Medicinal Use"),
        ("Trees with medicinal bark", "Medicinal Part"),
        ("Trees with medicinal leaves", "Medicinal Part"),
        ("Trees with medicinal fruits", "Medicinal Part"),
        ("Trees with high carbon sequestration potential", "Environment"),
        ("Trees suitable for shade", "Environment"),
        ("Trees supporting biodiversity", "Environment"),
        ("Trees attracting pollinators", "Environment"),
        ("Trees suitable for reducing urban heat", "Environment"),
    ]
    for label, kind in curated_prompts:
        if not q or q in label.lower():
            if label not in seen:
                seen.add(label)
                suggestions.append({"label": label, "kind": kind})

    for t in trees:
        candidates = [
            (t.get("tree_code") or "", "Tree ID"),
            (t.get("common_name") or "", "Common Name"),
            (t.get("scientific_name") or "", "Scientific Name"),
            (t.get("kannada_name") or "", "Kannada Name"),
            (t.get("zone_name") or "", "Campus Zone"),
        ]
        for label, kind in candidates:
            if label and label not in seen and (not q or q in label.lower()):
                seen.add(label)
                suggestions.append({"label": label, "kind": kind})
            if len(suggestions) >= limit:
                return suggestions[:limit]

    return suggestions[:limit]


# ---------------------------------------------------------------------------
# Module 8: Smart Multi-Factor Replacement & Replantation Engine (Top 5)
# ---------------------------------------------------------------------------


def recommend_replacement_trees_v2(
    micro_environment: str = "Open Sunny Lawn",
    air_quality_context: str = "Moderate Urban Air",
    sunlight: str = "",
    soil_type: str = "",
    soil_moisture: str = "",
    water_availability: str = "",
    avg_temp_c: float | None = 24.0,
    rainfall_mm: float | None = 970.0,
    planting_space: str = "",
    root_clearance: str = "",
    size_preference: str = "Any",
    native_preference: str = "Prefer Native",
    top_n: int = 5,
) -> dict[str, Any]:
    """Multi-factor weighted botanical suitability scorer — explicitly NOT CO2-only."""
    micro = (micro_environment or "Open Sunny Lawn").strip()
    air = (air_quality_context or "Moderate Urban Air").strip()

    # Infer sensible defaults from micro_environment if user leaves fields blank.
    if not sunlight:
        sunlight = "Partial Shade" if "Shaded" in micro else "Full Sun"
    if not soil_moisture:
        if "Waterlogged" in micro:
            soil_moisture = "Waterlogged"
        elif "Shaded" in micro:
            soil_moisture = "Moist"
        elif "High Dust" in micro:
            soil_moisture = "Dry"
        else:
            soil_moisture = "Moderate"
    if not soil_type:
        soil_type = "Compacted Urban" if "Roadside" in micro else ("Clay" if "Waterlogged" in micro else "Red Loam")
    if not water_availability:
        water_availability = "High" if "Waterlogged" in micro else ("Low" if "Roadside" in micro else "Moderate")
    if not planting_space:
        planting_space = "Medium"
    if not root_clearance:
        root_clearance = "Near Pavement / Utilities" if "Roadside" in micro else "Moderate"

    temp = 24.0 if avg_temp_c is None else float(avg_temp_c)
    rain = 970.0 if rainfall_mm is None else float(rainfall_mm)

    scored: list[dict[str, Any]] = []
    for sp in CANONICAL_SPECIES_KB.values():
        reasons: list[str] = []

        # 1. Sunlight & Shade suitability (max 18)
        sun_score = 18 if sunlight in sp["sunlight"] else (10 if "Partial Shade" in sp["sunlight"] else 4)
        if sunlight in sp["sunlight"]:
            reasons.append(f"suited to {sunlight.lower()}")

        # 2. Soil & Moisture compatibility (max 16)
        soil_pts = 8 if soil_type in sp["soil_types"] else 3
        moist_pts = 8 if soil_moisture in sp["moisture"] else (4 if "Moderate" in sp["moisture"] else 1)
        soil_moist_score = soil_pts + moist_pts
        if soil_moisture in sp["moisture"]:
            reasons.append(f"handles {soil_moisture.lower()} soil moisture")

        # 3. Water & Rainfall + Temperature envelope (max 14)
        need_rank = {"Low": 1, "Moderate": 2, "High": 3}
        avail_rank = {"Rainfed Only": 1, "Low": 1, "Moderate": 2, "High": 3}
        w_diff = avail_rank.get(water_availability, 2) - need_rank.get(sp["water_need"], 2)
        water_pts = 8 if w_diff >= 0 else (4 if w_diff == -1 else 1)
        r_min, r_max = sp["rainfall_range_mm"]
        t_min, t_max = sp["temp_range_c"]
        climate_pts = 3 if r_min <= rain <= r_max else 1
        climate_pts += 3 if t_min <= temp <= t_max else 1
        water_climate_score = water_pts + climate_pts

        # 4. Space, Canopy Size & Root Clearance (max 18)
        space_rank = {"Narrow Median": 1, "Small": 1, "Medium": 2, "Large": 3}
        sp_space_need = space_rank.get(sp["space_needed"], 2)
        avail_space = space_rank.get(planting_space, 2)
        space_pts = 10 if avail_space >= sp_space_need else (4 if avail_space == sp_space_need - 1 else 0)
        if root_clearance == "Near Pavement / Utilities":
            root_pts = 8 if "Non-invasive" in sp["root_behavior"] else (5 if "Urban Tolerant" in sp["root_behavior"] else 1)
        else:
            root_pts = 8
        if size_preference and size_preference != "Any":
            if sp["canopy_size"].lower() == size_preference.lower():
                space_pts = min(10, space_pts + 2)
            else:
                space_pts = max(0, space_pts - 4)
        space_root_score = min(18, space_pts + root_pts)
        if space_pts >= 9 and root_pts >= 6:
            reasons.append(f"safe fit for {planting_space.lower()} space")

        # 5. Native Biodiversity & Ecological Score (max 16)
        is_native = sp["species_category"] == "Native"
        native_pts = 8 if is_native else (0 if native_preference == "Prefer Native" else 5)
        bio_pts = round((sp["biodiversity_score"] / 10.0) * 8)
        bio_native_score = native_pts + bio_pts
        if is_native:
            reasons.append("native Bengaluru/Indian biodiversity anchor")

        # 6. Maintenance & Urban Air Resilience (max 10)
        maint_pts = {"Low": 6, "Moderate": 4, "High": 1}.get(sp["maintenance"], 3)
        air_pts = 4
        if air == "High PM2.5 / Vehicle Exhaust" or micro == "High Dust / Roadside Pollution":
            air_pts = 4 if "dust-pm25" in sp.get("benefit_tags", []) else 1
            if air_pts == 4:
                reasons.append("high dust/PM2.5 tolerance")
        elif air == "Heat Island / High UV":
            air_pts = 4 if "urban-heat" in sp.get("benefit_tags", []) else 2
        maint_res_score = maint_pts + air_pts

        # 7. Estimated CO2 / Shade Potential (max 8 — intentionally modest weight!)
        est_maturing = calculate_ecosystem_metrics(
            girth_cm=110.0 if sp["canopy_size"] == "Large" else (85.0 if sp["canopy_size"] == "Medium" else 55.0),
            height_m=12.0 if sp["canopy_size"] == "Large" else (9.0 if sp["canopy_size"] == "Medium" else 6.0),
            wood_density=sp.get("wood_density"),
            growth_rate=sp.get("growth_rate", "medium"),
            health_status="Healthy",
        )
        co2_annual_est = est_maturing["annual_co2_kg"]
        co2_pts = min(8, max(2, round(co2_annual_est / 8.0)))

        total_score = sun_score + soil_moist_score + water_climate_score + space_root_score + bio_native_score + maint_res_score + co2_pts

        # Note Spathodea storm brittleness honestly
        caution = ""
        if sp["scientific_name"] == "Spathodea campanulata":
            caution = "Caution: brittle limbs & considered invasive in some regions; native alternatives preferred."
            total_score = max(0, total_score - 12)

        scored.append(
            {
                "common_name": sp["common_name"],
                "scientific_name": sp["scientific_name"],
                "kannada_name": sp["kannada_name"],
                "family_name": sp["family_name"],
                "species_category": sp["species_category"],
                "sample_photo": sp.get("sample_photo", ""),
                "suitability_score": round(min(100.0, float(total_score)), 1),
                "score_breakdown": {
                    "sunlight": sun_score,
                    "soil_moisture": soil_moist_score,
                    "water_climate": water_climate_score,
                    "space_roots": space_root_score,
                    "native_biodiversity": bio_native_score,
                    "maintenance_resilience": maint_res_score,
                    "co2_shade_potential": co2_pts,
                },
                "suitable_conditions": sp["growing_conditions"],
                "sunlight_req": ", ".join(sp["sunlight"]),
                "water_req": sp["water_need"],
                "soil_types": ", ".join(sp["soil_types"]),
                "moisture_pref": ", ".join(sp["moisture"]),
                "canopy_size": sp["canopy_size"],
                "space_needed": sp["space_needed"],
                "root_behavior": sp["root_behavior"],
                "growth_rate": sp["growth_rate"].title(),
                "maintenance": sp["maintenance"],
                "est_annual_co2_kg": co2_annual_est,
                "est_annual_o2_kg": est_maturing["annual_o2_kg"],
                "biodiversity_benefits": sp["ecological_importance"],
                "benefit": sp["environmental_benefits"],
                "apti_rating": f"{round(min(100.0, float(total_score)))}% Match",
                "reason": ("; ".join(reasons[:4]).capitalize() + ".") if reasons else "Balanced urban suitability.",
                "caution": caution,
                "links": build_botanical_links(sp["scientific_name"]),
            }
        )

    scored.sort(key=lambda x: (-x["suitability_score"], 0 if x["species_category"] == "Native" else 1, x["common_name"]))
    top = scored[:top_n]

    labels = [
        f"{sunlight} • {soil_moisture} Moisture",
        f"{planting_space} Space • {air}",
    ]
    rationale = (
        f"Multi-factor ranking evaluates sunlight (18%), soil & moisture (16%), water & climate (14%), "
        f"space & root clearance (18%), native biodiversity (16%), maintenance & resilience (10%), "
        f"and estimated CO2/shade potential (8%) — NOT CO2 absorption alone. "
        f"Conditions: {sunlight}, {soil_type}, {soil_moisture} moisture, {water_availability} water, {temp}°C / {rain} mm rain."
    )
    summary_text = ", ".join(
        f"{s['scientific_name']} ({s['common_name']} — {s['suitability_score']}% fit)"
        for s in top
    )

    return {
        "inputs": {
            "micro_environment": micro,
            "air_quality_context": air,
            "sunlight": sunlight,
            "soil_type": soil_type,
            "soil_moisture": soil_moisture,
            "water_availability": water_availability,
            "avg_temp_c": temp,
            "rainfall_mm": rain,
            "planting_space": planting_space,
            "root_clearance": root_clearance,
            "size_preference": size_preference,
            "native_preference": native_preference,
        },
        "matched_labels": labels,
        "rationale": rationale,
        "species": top,
        "recommended_species_text": summary_text,
    }


def recommend_replacement_trees(
    micro_environment: str | None,
    air_quality_context: str | None,
) -> dict[str, Any]:
    """Backward-compatible wrapper returning Top 5 multi-factor matches."""
    return recommend_replacement_trees_v2(
        micro_environment=micro_environment or "Open Sunny Lawn",
        air_quality_context=air_quality_context or "Moderate Urban Air",
        top_n=5,
    )
