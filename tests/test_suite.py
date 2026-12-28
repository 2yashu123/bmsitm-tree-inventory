"""End-to-end verification suite for BMSIT&M AI-Powered Campus Tree Inventory.

Runs cleanly with stdlib unittest against an isolated temporary DATA_DIR
so production/workspace databases are never touched.
"""

from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _make_jpeg_bytes(color: tuple[int, int, int] = (38, 128, 52), size: tuple[int, int] = (120, 120)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _extract_csrf(html: str) -> str:
    m = re.search(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', html)
    if m:
        return m.group(1)
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    return m.group(1) if m else ""


class TestBMSITMTreeSystem(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmp.name
        os.environ.pop("DATABASE_URL", None)
        os.environ.pop("PLANTNET_API_KEY", None)
        os.environ.pop("GEMINI_API_KEY", None)
        os.environ.pop("CLOUDINARY_CLOUD_NAME", None)
        os.environ.pop("ADMIN_PASSWORD", None)
        os.environ["FORCE_HTTPS_COOKIES"] = "0"

        import services.ai_agent as ai_agent_mod
        self._orig_env_path = ai_agent_mod._ENV_FILE_PATH
        ai_agent_mod._ENV_FILE_PATH = str(Path(self._tmp.name) / "nonexistent.env")

        # Reload app module cleanly pointed at the temp DATA_DIR (isolated from real .env).
        if "app" in sys.modules:
            del sys.modules["app"]
        import app as app_module

        for env_k in ("PLANTNET_API_KEY", "GEMINI_API_KEY", "HF_TOKEN", "HF_PLANT_MODEL"):
            os.environ.pop(env_k, None)

        self.mod = app_module
        self.app = app_module.app
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        import services.ai_agent as ai_agent_mod
        ai_agent_mod._ENV_FILE_PATH = self._orig_env_path
        self._tmp.cleanup()

    def _setup_admin(self, username: str = "admin", password: str = "SecurePass123!") -> str:
        resp = self.client.get("/setup")
        self.assertEqual(resp.status_code, 200)
        token = _extract_csrf(resp.get_data(as_text=True))
        post = self.client.post(
            "/setup",
            data={
                "csrf_token": token,
                "username": username,
                "display_name": "Campus Admin",
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=True,
        )
        self.assertEqual(post.status_code, 200)
        return _extract_csrf(post.get_data(as_text=True))

    def test_01_legacy_sqlite_migration_preserves_records(self) -> None:
        legacy_db = Path(self._tmp.name) / "legacy.db"
        conn = sqlite3.connect(str(legacy_db))
        conn.executescript(
            """
            CREATE TABLE trees (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tree_code TEXT UNIQUE NOT NULL,
                common_name TEXT NOT NULL,
                scientific_name TEXT NOT NULL,
                kannada_name TEXT DEFAULT '',
                species_category TEXT NOT NULL,
                girth_cm REAL NOT NULL,
                height_m REAL NOT NULL,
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
            INSERT INTO trees (tree_code, common_name, scientific_name, species_category, girth_cm, height_m, health_status, latitude, longitude, zone_name, micro_environment, photo_path, created_at)
            VALUES ('TREE-099', 'Neem', 'Azadirachta indica', 'Native', 120, 10, 'Critical / Dry', 13.133, 77.568, 'Main Gate Avenue', 'Open Sunny Lawn', 'sample_photos/tree_002_after.jpg', '2025-01-01 10:00');
            INSERT INTO trees (tree_code, common_name, scientific_name, species_category, girth_cm, height_m, health_status, latitude, longitude, zone_name, micro_environment, created_at)
            VALUES ('TREE-100', 'Banyan', 'Ficus benghalensis', 'Native', 200, 15, 'No More (Removed/Fallen)', 13.133, 77.569, 'Academic Block Lawn', 'Open Sunny Lawn', '2025-01-02 10:00');
            """
        )
        conn.commit()
        conn.close()

        from services.db import init_schema

        init_schema(str(legacy_db), None)
        c2 = sqlite3.connect(str(legacy_db))
        c2.row_factory = sqlite3.Row
        rows = c2.execute("SELECT * FROM trees ORDER BY tree_code").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["record_source"], "sample")
        self.assertEqual(self.mod.normalize_health_status(rows[0]["health_status"]), "Critical")
        self.assertEqual(self.mod.normalize_health_status(rows[1]["health_status"]), "Lost / Removed")
        photos = c2.execute("SELECT COUNT(*) FROM tree_photos").fetchone()[0]
        self.assertEqual(photos, 1)
        gps_cnt = c2.execute("SELECT COUNT(*) FROM gps_locations").fetchone()[0]
        self.assertEqual(gps_cnt, 2)
        env_cnt = c2.execute("SELECT COUNT(*) FROM environmental_records").fetchone()[0]
        self.assertEqual(env_cnt, 2)
        # Verify nullable GPS columns now accept NULL after legacy NOT NULL migration!
        c2.execute(
            "INSERT INTO trees (tree_code, common_name, scientific_name, species_category, girth_cm, height_m, health_status, latitude, longitude, zone_name, micro_environment, created_at) "
            "VALUES ('BMS-T777', 'Neem', 'Azadirachta indica', 'Native', 0, 0, 'Healthy', NULL, NULL, 'Pending Zone', 'Open Sunny Lawn', '2026-12-28 14:00')"
        )
        c2.commit()
        null_row = c2.execute("SELECT latitude, longitude FROM trees WHERE tree_code = 'BMS-T777'").fetchone()
        self.assertIsNone(null_row["latitude"])
        self.assertIsNone(null_row["longitude"])
        c2.close()

    def test_02_ecology_calculations_and_recovery(self) -> None:
        from services.ecology import calculate_ecosystem_metrics, project_replacement_recovery

        healthy = calculate_ecosystem_metrics(150.0, 14.0, wood_density=0.69, growth_rate="medium", health_status="Healthy")
        dead = calculate_ecosystem_metrics(150.0, 14.0, wood_density=0.69, growth_rate="medium", health_status="Dry / Dead")
        lost = calculate_ecosystem_metrics(150.0, 14.0, wood_density=0.69, growth_rate="medium", health_status="Lost / Removed")

        self.assertGreater(healthy["co2_stored_kg"], 0)
        self.assertGreater(healthy["annual_co2_kg"], 0)
        self.assertGreater(healthy["annual_o2_kg"], 0)
        self.assertLess(healthy["annual_co2_kg"], healthy["co2_stored_kg"])
        self.assertAlmostEqual(healthy["annual_o2_kg"] / healthy["annual_co2_kg"], 32.0 / 44.0, places=2)
        self.assertEqual(dead["annual_co2_kg"], 0.0)
        self.assertEqual(dead["annual_o2_kg"], 0.0)
        self.assertEqual(lost["annual_co2_kg"], 0.0)
        self.assertEqual(lost["co2_stored_kg"], healthy["co2_stored_kg"])

        rec = project_replacement_recovery(healthy["co2_stored_kg"], growth_rate="medium", wood_density=0.69, years=25)
        self.assertEqual(len(rec["points"]), 26)
        self.assertLess(rec["points"][0]["sapling_co2_kg"], healthy["co2_stored_kg"])

    def test_03_full_workflow_crud_ai_search_planner_reports_backup(self) -> None:
        token = self._setup_admin()

        # CSRF rejection without token
        bad_post = self.client.post("/load-sample-data")
        self.assertEqual(bad_post.status_code, 302)

        # Load sample data (8 clearly tagged BMS-T001..BMS-T008 sample records)
        r_load = self.client.post("/load-sample-data", data={"csrf_token": token}, follow_redirects=True)
        self.assertEqual(r_load.status_code, 200)
        html_dash = r_load.get_data(as_text=True)
        self.assertIn("BMS-T001", html_dash)
        self.assertIn("Sample Data", html_dash)
        self.assertIn("lossReplantChart", html_dash)
        self.assertIn("co2SpeciesChart", html_dash)
        self.assertIn("healthTimeChart", html_dash)

        # Register a new verified tree with exact original photo bytes
        raw_jpeg = _make_jpeg_bytes((40, 140, 60))
        add_page = self.client.get("/add")
        self.assertEqual(add_page.status_code, 200)
        token = _extract_csrf(add_page.get_data(as_text=True))

        r_add = self.client.post(
            "/add",
            data={
                "csrf_token": token,
                "common_name": "Indian Gooseberry / Amla",
                "scientific_name": "Phyllanthus emblica",
                "kannada_name": "ನೆಲ್ಲಿ ಮರ (Nelli Mara)",
                "family_name": "Phyllanthaceae",
                "species_category": "Native",
                "girth_cm": "92",
                "height_m": "8.4",
                "health_status": "Healthy",
                "zone_name": "Library & Admin Plaza",
                "micro_environment": "Open Sunny Lawn",
                "latitude": "13.133420",
                "longitude": "77.568220",
                "medicinal_uses": "Traditional Ayurvedic reference for Vitamin C and respiratory-support rasayana.",
                "environmental_benefits": "Light-filtering drought-tolerant shade.",
                "photo": (io.BytesIO(raw_jpeg), "bms_amla_orig.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(r_add.status_code, 200)
        prof_html = r_add.get_data(as_text=True)
        self.assertIn("BMS-T009", prof_html)
        self.assertIn("Verified Field Record", prof_html)
        self.assertIn("Phyllanthus emblica", prof_html)

        # Confirm exact original photo bytes preserved on disk
        uploads_dir = Path(self._tmp.name) / "uploads"
        saved_files = list(uploads_dir.glob("BMS-T009_*bms_amla_orig.jpg"))
        self.assertEqual(len(saved_files), 1)
        self.assertEqual(saved_files[0].read_bytes(), raw_jpeg)

        # Duplicate Tree ID prevention
        r_dup = self.client.post(
            "/add",
            data={
                "csrf_token": token,
                "tree_code": "BMS-T009",
                "common_name": "Duplicate Test",
                "scientific_name": "Testus duplicatus",
                "girth_cm": "50",
                "height_m": "5",
                "latitude": "13.133",
                "longitude": "77.568",
            },
        )
        self.assertIn("already exists", r_dup.get_data(as_text=True))

        # AI Identify honest unconfigured fallback (multi-photo)
        r_ai = self.client.post(
            "/api/identify-tree",
            data={
                "photos": [
                    (io.BytesIO(_make_jpeg_bytes((34, 130, 48))), "leaf.jpg"),
                    (io.BytesIO(_make_jpeg_bytes((110, 82, 55))), "bark.jpg"),
                ],
                "organs": ["leaf", "bark"],
            },
            headers={"X-CSRFToken": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_ai.status_code, 200)
        ai_json = r_ai.get_json()
        self.assertEqual(ai_json["mode"], "unconfigured_ai")
        self.assertEqual(ai_json["matches"], [])
        self.assertEqual(ai_json["photos_analyzed"], 2)
        self.assertTrue(len(ai_json["reference_options"]) >= 5)

        # AI Preliminary Health Screening (honest Pillow color fallback)
        r_health_green = self.client.post(
            "/api/analyze-health",
            data={"photo": (io.BytesIO(_make_jpeg_bytes((36, 150, 50))), "green_crown.jpg")},
            headers={"X-CSRFToken": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_health_green.status_code, 200)
        hg = r_health_green.get_json()
        self.assertEqual(hg["mode"], "pixel_heuristic")
        self.assertFalse(hg["is_validated_disease_model"])
        self.assertIsNone(hg["confidence_pct"])
        self.assertGreater(hg["indicators"]["green_canopy_pct"], 80.0)

        r_health_yellow = self.client.post(
            "/api/analyze-health",
            data={"photo": (io.BytesIO(_make_jpeg_bytes((210, 195, 45))), "yellow_leaf.jpg")},
            headers={"X-CSRFToken": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_health_yellow.status_code, 200)
        hy = r_health_yellow.get_json()
        self.assertGreater(hy["indicators"]["yellow_discoloration_pct"], 80.0)
        self.assertIn(hy["inspection_priority"], ("Medium", "High"))

        # Advanced Natural-Language Search Tests
        for query, expected_code in [
            ("BMS-T001", "BMS-T001"),
            ("Neem", "BMS-T002"),
            ("Syzygium cumini", "BMS-T006"),
            ("ಬೇವಿನ", "BMS-T002"),
            ("Trees useful for diabetes-related traditional medicine", "BMS-T006"),
            ("Trees used traditionally for skin-related applications", "BMS-T004"),
            ("Trees with medicinal bark", "BMS-T005"),
            ("Trees traditionally used for respiratory complaints", "BMS-T009"),
            ("Trees with high carbon sequestration potential", "BMS-T001"),
            ("Trees attracting pollinators", "BMS-T004"),
        ]:
            rs = self.client.get("/api/search", query_string={"q": query})
            self.assertEqual(rs.status_code, 200)
            codes = [item["tree_code"] for item in rs.get_json()["results"]]
            self.assertIn(expected_code, codes, msg=f"Query '{query}' failed; got {codes}")

        rsug = self.client.get("/api/search/suggest", query_string={"q": "diab"})
        self.assertEqual(rsug.status_code, 200)
        self.assertTrue(len(rsug.get_json()["suggestions"]) >= 1)

        # Smart 12-Factor Replacement Engine returns Top 5 with multi-factor breakdown
        rrec = self.client.get(
            "/api/recommend/v2",
            query_string={
                "micro_environment": "Waterlogged / Low-Lying",
                "sunlight": "Full Sun",
                "soil_type": "Clay",
                "soil_moisture": "Waterlogged",
                "water_availability": "High",
                "planting_space": "Large",
                "root_clearance": "Deep / Open Soil",
            },
        )
        self.assertEqual(rrec.status_code, 200)
        rec_data = rrec.get_json()
        self.assertEqual(len(rec_data["species"]), 5)
        self.assertIn("score_breakdown", rec_data["species"][0])
        top_names = [s["scientific_name"] for s in rec_data["species"]]
        self.assertIn("Terminalia arjuna", top_names)

        # Verify shaded/small site ranks small shade species above massive sunny trees
        rrec_small = self.client.get(
            "/api/recommend/v2",
            query_string={
                "micro_environment": "Shaded / Moist Courtyard",
                "sunlight": "Deep Shade",
                "soil_type": "Red Loam",
                "soil_moisture": "Moist",
                "water_availability": "High",
                "planting_space": "Small",
                "root_clearance": "Near Pavement / Utilities",
                "size_preference": "Small",
            },
        )
        self.assertEqual(rrec_small.get_json()["species"][0]["scientific_name"], "Saraca asoca")

        # Mark newly planted sapling from a replanting zone
        planner_page = self.client.get("/planner")
        self.assertEqual(planner_page.status_code, 200)
        with self.mod.get_db() as conn:
            zone = conn.execute("SELECT id FROM planting_zones LIMIT 1").fetchone()
            zid = int(zone["id"])
        r_plant = self.client.post(
            f"/planner/zones/{zid}/status",
            data={
                "csrf_token": token,
                "priority": "High",
                "plantation_status": "Planted",
                "selected_species": "Pongamia pinnata",
                "create_sapling": "1",
            },
            follow_redirects=True,
        )
        self.assertEqual(r_plant.status_code, 200)
        self.assertIn("BMS-T010", r_plant.get_data(as_text=True))

        # Single & Batch QR routes
        with self.mod.get_db() as conn:
            t1_id = int(conn.execute("SELECT id FROM trees WHERE tree_code='BMS-T001'").fetchone()["id"])
        self.assertEqual(self.client.get(f"/tree/{t1_id}/qr-tag").status_code, 200)
        self.assertEqual(self.client.get("/qr-tags").status_code, 200)
        self.assertEqual(self.client.get("/search").status_code, 200)
        self.assertEqual(self.client.get("/identify").status_code, 200)
        self.assertEqual(self.client.get("/reports").status_code, 200)
        self.assertEqual(self.client.get("/transparency").status_code, 200)

        # Test ALL 9 Report Types × CSV, Excel (.xlsx), PDF (including embedded photos!)
        from services.reports import REPORT_TITLES

        for rtype in REPORT_TITLES:
            rcsv = self.client.get(f"/reports/export/{rtype}.csv")
            self.assertEqual(rcsv.status_code, 200, msg=f"CSV failed for {rtype}")
            self.assertTrue(rcsv.data.startswith(b"\xef\xbb\xbf"), msg=f"Missing BOM on {rtype}.csv")

            rxlsx = self.client.get(f"/reports/export/{rtype}.xlsx")
            self.assertEqual(rxlsx.status_code, 200, msg=f"XLSX failed for {rtype}")
            self.assertTrue(rxlsx.data.startswith(b"PK\x03\x04"), msg=f"Invalid XLSX zip header for {rtype}")

            rpdf = self.client.get(f"/reports/export/{rtype}.pdf")
            self.assertEqual(rpdf.status_code, 200, msg=f"PDF failed for {rtype}")
            self.assertTrue(rpdf.data.startswith(b"%PDF-"), msg=f"Invalid PDF header for {rtype}")

        # Test Admin JSON & SQLite Backups + Duplicate-Safe Restore
        r_bj = self.client.get("/admin/backup/json")
        self.assertEqual(r_bj.status_code, 200)
        backup_bytes = r_bj.data
        backup_obj = json.loads(backup_bytes.decode("utf-8"))
        self.assertIn("trees", backup_obj["tables"])
        self.assertNotIn("users", backup_obj["tables"])  # No password hashes exported!

        with self.client.get("/admin/backup/sqlite") as r_bs:
            self.assertEqual(r_bs.status_code, 200)
            self.assertTrue(r_bs.data.startswith(b"SQLite format 3\x00"))

        r_res = self.client.post(
            "/admin/restore/json",
            data={"csrf_token": token, "backup_file": (io.BytesIO(backup_bytes), "backup.json")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(r_res.status_code, 200)
        self.assertIn("skipped safely", r_res.get_data(as_text=True))

    def test_04_rbac_inspection_photo_loss_and_reports_flow(self) -> None:
        token = self._setup_admin()
        self.client.post("/load-sample-data", data={"csrf_token": token}, follow_redirects=True)

        # Create a Surveyor account & verify Admin vs Surveyor RBAC
        r_users = self.client.get("/admin/users")
        self.assertEqual(r_users.status_code, 200)
        token = _extract_csrf(r_users.get_data(as_text=True))
        r_new_u = self.client.post(
            "/admin/users",
            data={
                "csrf_token": token,
                "action": "create",
                "username": "surveyor1",
                "display_name": "Field Surveyor",
                "role": "surveyor",
                "password": "SurveyPass123!",
            },
            follow_redirects=True,
        )
        self.assertEqual(r_new_u.status_code, 200)
        self.assertIn("surveyor1", r_new_u.get_data(as_text=True))

        # Log out & sign in as Surveyor
        self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)
        login_pg = self.client.get("/login")
        ltok = _extract_csrf(login_pg.get_data(as_text=True))
        r_log = self.client.post(
            "/login",
            data={"csrf_token": ltok, "username": "surveyor1", "password": "SurveyPass123!"},
            follow_redirects=True,
        )
        self.assertEqual(r_log.status_code, 200)
        stok = _extract_csrf(r_log.get_data(as_text=True))

        # Surveyor CANNOT delete or load sample data
        with self.mod.get_db() as conn:
            t2_id = int(conn.execute("SELECT id FROM trees WHERE tree_code='BMS-T002'").fetchone()["id"])
        r_del = self.client.post(f"/tree/{t2_id}/delete", data={"csrf_token": stok}, follow_redirects=True)
        self.assertIn("restricted to Administrator", r_del.get_data(as_text=True))

        # Surveyor CAN edit, upload photo, and log detailed health inspection
        r_edit_pg = self.client.get(f"/tree/{t2_id}/edit")
        self.assertEqual(r_edit_pg.status_code, 200)
        r_insp = self.client.post(
            f"/tree/{t2_id}/inspect",
            data={
                "csrf_token": stok,
                "inspection_date": "2026-12-28",
                "health_status": "Needs Attention",
                "girth_cm": "150.5",
                "leaf_condition": "Mild tip yellowing",
                "dryness_level": "Mild",
                "branch_damage": "None",
                "trunk_condition": "Solid bark",
                "visible_damage": "Minor scuff",
                "disease_symptoms": "Check nutrient balance",
                "ai_health_summary": "Preliminary screening noted minor yellowing.",
                "ai_health_priority": "Medium",
                "notes": "Follow up after watering.",
                "photo": (io.BytesIO(_make_jpeg_bytes((150, 170, 50))), "insp_check.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(r_insp.status_code, 200)
        self.assertIn("Mild tip yellowing", r_insp.get_data(as_text=True))

        # Public citizen report submission works without auth
        self.client.post("/logout", data={"csrf_token": stok}, follow_redirects=True)
        pub_pg = self.client.get(f"/tree/{t2_id}")
        ptok = _extract_csrf(pub_pg.get_data(as_text=True))
        r_cit = self.client.post(
            f"/tree/{t2_id}/report",
            data={"csrf_token": ptok, "issue_type": "Dry / Wilting", "description": "Lower leaves drooping."},
            follow_redirects=True,
        )
        self.assertEqual(r_cit.status_code, 200)
        self.assertIn("Lower leaves drooping.", r_cit.get_data(as_text=True))

        # Verify lost tree profile renders 25-year recovery chart data
        with self.mod.get_db() as conn:
            t8_id = int(conn.execute("SELECT id FROM trees WHERE tree_code='BMS-T008'").fetchone()["id"])
        r_lost_prof = self.client.get(f"/tree/{t8_id}")
        self.assertEqual(r_lost_prof.status_code, 200)
        self.assertIn("recoveryChart", r_lost_prof.get_data(as_text=True))

    def test_05_ai_agent_streaming_retrieve_and_pending_field_save(self) -> None:
        from unittest.mock import MagicMock, patch

        # /add renders the new dark-forest-green glassmorphism AI Tree Identification Studio
        r_add_page = self.client.get("/add")
        self.assertEqual(r_add_page.status_code, 200)
        html_ai = r_add_page.get_data(as_text=True)
        self.assertIn("ai_studio.css", html_ai)
        self.assertIn("ai_agent.js", html_ai)
        self.assertIn("scannerStage", html_ai)
        self.assertIn("AI Tree Identification", html_ai)
        self.assertNotIn("Optional Manual Verification Correction", html_ai)
        self.assertNotIn("corrCommon", html_ai)
        tok = _extract_csrf(html_ai)

        # Parse helper for SSE text/event-stream responses
        def parse_sse(raw_bytes: bytes) -> list[dict]:
            events = []
            for block in raw_bytes.decode("utf-8").split("\n\n"):
                for line in block.split("\n"):
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))
            return events

        # 1. Unconfigured SSE stream reports honest status + real image quality (no fake guess!)
        with patch("services.ai_agent._ENV_FILE_PATH", str(Path(self._tmp.name) / "missing.env")):
            r_stream = self.client.post(
                "/api/ai-agent/identify-stream",
                data={"photos": (io.BytesIO(_make_jpeg_bytes((35, 130, 50), size=(400, 300))), "leaf.jpg"), "organs": "leaf"},
                headers={"X-CSRFToken": tok},
                content_type="multipart/form-data",
            )
            unconf_bytes = r_stream.data
        self.assertEqual(r_stream.status_code, 200)
        self.assertIn("text/event-stream", r_stream.content_type)
        evts = parse_sse(unconf_bytes)
        self.assertTrue(len(evts) >= 4)
        final = evts[-1]["result"]
        self.assertEqual(final["status"], "unconfigured")
        self.assertEqual(final["candidates"], [])
        self.assertEqual(final["image_quality"]["width"], 400)
        self.assertEqual(final["image_quality"]["height"], 300)

        # Verify Wikipedia Uses section retrieval works for non-KB species
        from services.ai_agent import _parse_wiki_sections, _pick_wiki_section
        sample_wiki = "== Description ==\nSmall shrub tree.\n\n== Uses ==\nGrown as ornamental shade and nectar source.\n\n== Traditional medicine ==\nBark referenced in traditional texts.\n"
        secs = _parse_wiki_sections(sample_wiki)
        self.assertIn("ornamental shade", _pick_wiki_section(secs, ("uses",)))
        self.assertIn("traditional texts", _pick_wiki_section(secs, ("traditional medicine",)))

        # 2. Mocked live Pl@ntNet + GBIF + Wikipedia full 6-stage SSE pipeline
        mock_plantnet_resp = MagicMock()
        mock_plantnet_resp.status_code = 200
        mock_plantnet_resp.json.return_value = {
            "version": "2026-test",
            "remainingIdentificationRequests": 499,
            "results": [
                {
                    "score": 0.942,
                    "species": {
                        "scientificNameWithoutAuthor": "Azadirachta indica",
                        "genus": {"scientificNameWithoutAuthor": "Azadirachta"},
                        "family": {"scientificNameWithoutAuthor": "Meliaceae"},
                        "commonNames": ["Neem"],
                    },
                    "gbif": {"id": "3190474"},
                    "powo": {"id": "1213180-2"},
                },
                {
                    "score": 0.041,
                    "species": {
                        "scientificNameWithoutAuthor": "Melia azedarach",
                        "genus": {"scientificNameWithoutAuthor": "Melia"},
                        "family": {"scientificNameWithoutAuthor": "Meliaceae"},
                        "commonNames": ["Chinaberry"],
                    },
                    "gbif": {"id": "3190470"},
                },
            ],
        }

        def fake_get(url: str, **_kwargs):
            m = MagicMock()
            m.status_code = 200
            if "species/match" in url:
                m.json.return_value = {
                    "matchType": "EXACT",
                    "usageKey": 3190474,
                    "canonicalName": "Azadirachta indica",
                    "scientificName": "Azadirachta indica A.Juss.",
                    "genus": "Azadirachta",
                    "family": "Meliaceae",
                    "order": "Sapindales",
                    "status": "ACCEPTED",
                }
            elif "vernacularNames" in url:
                m.json.return_value = {"results": [{"vernacularName": "Neem", "language": "en"}]}
            elif "distributions" in url:
                m.json.return_value = {"results": [{"country": "IN", "establishmentMeans": "NATIVE"}]}
            elif "wikipedia.org" in url:
                m.json.return_value = {
                    "type": "standard",
                    "title": "Azadirachta indica",
                    "extract": "Azadirachta indica, commonly known as neem, is a tree in the mahogany family Meliaceae.",
                    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Azadirachta_indica"}},
                }
            else:
                m.status_code = 404
            return m

        os.environ["PLANTNET_API_KEY"] = "test-dummy-key-never-logged"
        try:
            with patch("services.ai_agent._ENV_FILE_PATH", str(Path(self._tmp.name) / "missing.env")), \
                 patch("services.ai_agent.requests.post", return_value=mock_plantnet_resp), \
                 patch("services.ai_agent.requests.get", side_effect=fake_get):
                r_live = self.client.post(
                    "/api/ai-agent/identify-stream",
                    data={"photos": (io.BytesIO(_make_jpeg_bytes((35, 130, 50), size=(400, 300))), "neem_leaf.jpg"), "organs": "leaf"},
                    headers={"X-CSRFToken": tok},
                    content_type="multipart/form-data",
                )
                live_stream_bytes = r_live.data
        finally:
            os.environ.pop("PLANTNET_API_KEY", None)

        live_evts = parse_sse(live_stream_bytes)
        stages = [e.get("stage") for e in live_evts if "stage" in e]
        self.assertEqual(stages, [1, 2, 3, 4, 5, 6])
        live_res = live_evts[-1]["result"]
        self.assertEqual(live_res["status"], "identified")
        self.assertAlmostEqual(live_res["candidates"][0]["confidence_pct"], 94.2, places=1)
        prof = live_res["profile"]
        self.assertEqual(prof["basic"]["scientific_name"], "Azadirachta indica")
        self.assertEqual(prof["basic"]["family_name"], "Meliaceae")
        self.assertEqual(prof["basic"]["genus"], "Azadirachta")
        self.assertEqual(prof["basic"]["species_category"], "Native")
        self.assertTrue(prof["gbif_verified"])
        self.assertIn("Wikipedia", " ".join(r["name"] for r in prof["references"]))

        # 3. Unknown species returns 'Information unavailable' (never hallucinated!)
        with patch("services.ai_agent.requests.get", side_effect=RuntimeError("offline")):
            r_unk = self.client.post(
                "/api/ai-agent/retrieve",
                json={"scientific_name": "Unknownus imaginaryus"},
                headers={"X-CSRFToken": tok},
            )
        self.assertEqual(r_unk.status_code, 200)
        unk_prof = r_unk.get_json()["profile"]
        self.assertEqual(unk_prof["medicinal"]["uses"], "Information unavailable")
        self.assertEqual(unk_prof["basic"]["kannada_name"], "Information unavailable")

        # 4. Unauthenticated save returns 401 JSON with auth_required=True
        raw_photo = _make_jpeg_bytes((40, 145, 55), size=(320, 240))
        r_unauth = self.client.post(
            "/api/ai-agent/save",
            data={"species_confirmed": "1", "profile_json": json.dumps(prof), "photo": (io.BytesIO(raw_photo), "auto_neem.jpg")},
            headers={"X-CSRFToken": tok},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_unauth.status_code, 401)
        self.assertTrue(r_unauth.get_json()["auth_required"])

        # 5a. Authenticated save WITHOUT species confirmation is refused (HTTP 400)
        tok = self._setup_admin()
        r_unconf = self.client.post(
            "/api/ai-agent/save",
            data={"species_confirmed": "0", "profile_json": json.dumps(prof), "photo": (io.BytesIO(raw_photo), "auto_neem.jpg")},
            headers={"X-CSRFToken": tok},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_unconf.status_code, 400)
        self.assertIn("confirm", r_unconf.get_json()["error"].lower())

        # 5b. Missing GPS coordinates are rejected (HTTP 400 — mandatory for verified campus trees)
        extra_photo = _make_jpeg_bytes((110, 82, 55), size=(300, 220))
        r_no_gps = self.client.post(
            "/api/ai-agent/save",
            data={
                "species_confirmed": "1",
                "profile_json": json.dumps(prof),
                "photo": (io.BytesIO(raw_photo), "auto_neem.jpg"),
                "photo_type": "leaf",
            },
            headers={"X-CSRFToken": tok},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_no_gps.status_code, 400)
        self.assertIn("gps", r_no_gps.get_json()["error"].lower())

        # 5c. Authenticated confirmed save with REAL GPS & unmeasured height/girth
        #     marks 'Pending Field Survey' and stores primary + additional photos in tree_photos.
        r_save = self.client.post(
            "/api/ai-agent/save",
            data={
                "species_confirmed": "1",
                "profile_json": json.dumps(prof),
                "photo": (io.BytesIO(raw_photo), "auto_neem.jpg"),
                "photo_type": "leaf",
                "additional_photos": (io.BytesIO(extra_photo), "auto_neem_bark.jpg"),
                "additional_photo_types": "bark",
                "latitude": "13.133250",
                "longitude": "77.568620",
                "gps_source": "GPS",
                "gps_accuracy_m": "5.4",
                "zone_name": "Academic Block Lawn",
                "location_description": "Near Academic Block east steps",
                "remarks": "Verified on site.",
            },
            headers={"X-CSRFToken": tok},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_save.status_code, 200)
        saved = r_save.get_json()
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["tree_code"], "BMS-T001")
        self.assertEqual(saved["field_data_status"], "Pending Field Survey")
        self.assertEqual(saved["map_url"], f"/#tree-{saved['tree_id']}")
        with self.mod.get_db() as conn:
            ph_types = [
                r["photo_type"]
                for r in conn.execute("SELECT photo_type FROM tree_photos WHERE tree_id = ? ORDER BY id ASC", (saved["tree_id"],)).fetchall()
            ]
            self.assertEqual(ph_types, ["leaf", "bark"])

        # Verify GET /api/trees returns the real saved SQLite tree & Leaflet picker exists on /add
        self.assertIn("agentPickerMap", html_ai)
        api_trees_resp = self.client.get("/api/trees")
        self.assertEqual(api_trees_resp.status_code, 200)
        api_trees_json = api_trees_resp.get_json()
        self.assertEqual(api_trees_json["count"], 1)
        self.assertEqual(api_trees_json["trees"][0]["tree_code"], "BMS-T001")
        self.assertAlmostEqual(api_trees_json["trees"][0]["latitude"], 13.13325, places=5)
        self.assertEqual(api_trees_json["trees"][0]["gps_source"], "GPS")

        # Confirm dashboard shows 'Insufficient data' honestly when height/girth are missing
        dash_html = self.client.get("/").get_data(as_text=True)
        self.assertIn("BMS-T001", dash_html)
        self.assertIn("1 pending inspection", dash_html)
        self.assertIn("Insufficient data", dash_html)
        self.assertIn("0/1 living trees measured", dash_html)
        self.assertEqual(
            self.client.get("/api/search", query_string={"q": "BMS-T001"}).get_json()["count"], 1
        )
        prof_html = self.client.get(saved["profile_url"]).get_data(as_text=True)
        self.assertIn("13.13325", prof_html)
        self.assertIn("Pending field measurement", prof_html)
        self.assertEqual(self.client.get(saved["qr_url"]).status_code, 200)
        self.assertEqual(self.client.get("/reports/export/inventory.csv").status_code, 200)
        self.assertEqual(self.client.get("/reports/export/inventory.pdf").status_code, 200)

        # 6. Updating GPS & measurements updates /api/trees marker coordinates and logs environmental_records
        r_upd = self.client.post(
            f"/tree/{saved['tree_id']}/edit",
            data={
                "csrf_token": tok,
                "tree_code": "BMS-T001",
                "common_name": "Neem",
                "scientific_name": "Azadirachta indica",
                "girth_cm": "115",
                "height_m": "10.5",
                "latitude": "13.133410",
                "longitude": "77.568810",
                "gps_source": "Manual",
                "location_description": "Near Academic Block east steps",
                "remarks": "Verified on site.",
                "zone_name": "Academic Block Lawn",
                "micro_environment": "Open Sunny Lawn",
                "species_category": "Native",
                "health_status": "Healthy",
            },
            follow_redirects=True,
        )
        self.assertEqual(r_upd.status_code, 200)
        upd_html = r_upd.get_data(as_text=True)
        self.assertIn("Complete", upd_html)
        self.assertIn("13.13341", upd_html)
        self.assertIn("openstreetmap.org/?mlat=", upd_html)
        self.assertIn("Near Academic Block east steps", upd_html)
        api_after_edit = self.client.get("/api/trees").get_json()["trees"][0]
        self.assertAlmostEqual(api_after_edit["latitude"], 13.13341, places=5)
        self.assertAlmostEqual(api_after_edit["longitude"], 77.56881, places=5)

        with self.mod.get_db() as conn:
            gps_rows = conn.execute("SELECT * FROM gps_locations WHERE tree_id = ? ORDER BY id ASC", (saved["tree_id"],)).fetchall()
            self.assertEqual(len(gps_rows), 2)
            self.assertEqual(gps_rows[0]["location_source"], "GPS")
            self.assertAlmostEqual(float(gps_rows[0]["gps_accuracy_m"]), 5.4, places=1)
            self.assertEqual(gps_rows[1]["location_source"], "Manual")
            env_row = conn.execute("SELECT * FROM environmental_records WHERE tree_id = ?", (saved["tree_id"],)).fetchone()
            self.assertIsNotNone(env_row)
            self.assertEqual(int(env_row["is_estimated"]), 1)
            self.assertGreater(float(env_row["co2_equivalent_kg"]), 0.0)
            expected_co2 = float(env_row["co2_equivalent_kg"])
            expected_ann_co2 = float(env_row["annual_co2_kg"])
            expected_ann_o2 = float(env_row["annual_o2_kg"])

        # Verify dashboard cards now show exact DB-matched CO2e & Annual CO2/O2 with 1/1 trees
        dash_after = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("Insufficient data", dash_after)
        self.assertIn("1/1 trees", dash_after)
        self.assertIn(f"{expected_co2:,.0f} kg CO₂e", dash_after)
        self.assertIn(f"{expected_ann_co2:,.1f}", dash_after)
        self.assertIn(f"{expected_ann_o2:,.1f} kg/yr", dash_after)

        # Fresh direct SQLite connection (simulates Flask restart)
        fresh = sqlite3.connect(str(Path(self._tmp.name) / "trees.db"))
        try:
            persisted = fresh.execute("SELECT tree_code, latitude, longitude FROM trees WHERE id = ?", (saved["tree_id"],)).fetchone()
            self.assertEqual(persisted[0], "BMS-T001")
            self.assertAlmostEqual(float(persisted[1]), 13.13341, places=5)
        finally:
            fresh.close()

        # Verify rolling automatic SQLite backup was created inside temp DATA_DIR/backups
        backups_dir = Path(self._tmp.name) / "backups"
        self.assertTrue(backups_dir.is_dir())
        self.assertGreaterEqual(len(list(backups_dir.glob("trees_auto_*.db"))), 1)

        # Verify planting_zones records suitability_score and previous_tree_id when marking lost
        with self.mod.get_db() as conn:
            loss_res = self.mod.mark_tree_as_lost(
                conn, tree_id=saved["tree_id"], loss_reason="Storm Damage",
                loss_date="2026-12-28", notes="Test loss check", log_inspection=True,
            )
            pz = conn.execute("SELECT * FROM planting_zones WHERE id = ?", (loss_res["zone_id"],)).fetchone()
            self.assertEqual(int(pz["previous_tree_id"]), saved["tree_id"])
            self.assertIsNotNone(pz["suitability_score"])
            self.assertTrue(bool(pz["recommendation_explanation"]))




if __name__ == "__main__":
    unittest.main(verbosity=2)
