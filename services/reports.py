"""Comprehensive Reports & Export Engine (CSV, Excel .xlsx, PDF with Real Photos).

Supports all 9 report types required for BMSIT&M Campus Tree Management:
  1. inventory      — Complete campus tree inventory (with embedded photos in PDF)
  2. species        — Species-wise summary
  3. health         — Health condition report
  4. inspections    — Complete inspection history
  5. lost           — Lost / Removed trees audit (with lost CO2 & photos in PDF)
  6. replanting     — Smart replanting recommendations & plantation status
  7. co2            — Biomass, carbon stored, annual CO2 sequestration & O2 report
  8. zones          — Campus zone-wise analysis
  9. native_exotic  — Native vs. exotic tree distribution report
"""

from __future__ import annotations

import io
import os
from datetime import datetime
from typing import Any

from flask import Response
import csv

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image as RLImage,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from services.ecology import METHODOLOGY_DOCS

REPORT_TITLES: dict[str, str] = {
    "inventory": "Complete Campus Tree Inventory Report",
    "species": "Species-Wise Tree Summary Report",
    "health": "Tree Health Condition Report",
    "inspections": "Tree Inspection History Report",
    "lost": "Lost / Removed Trees Audit Report",
    "replanting": "Replanting Recommendations & Plan Report",
    "co2": "CO2 Sequestration, Biomass & Oxygen Estimation Report",
    "zones": "Campus Zone-Wise Tree Report",
    "native_exotic": "Native vs. Exotic Tree Report",
}

EMERALD_HEX = "0F3D2E"
EMERALD_LIGHT_HEX = "E6F6EE"
EMERALD_COLOR = colors.HexColor("#0f3d2e")
EMERALD_LIGHT_COLOR = colors.HexColor("#e6f6ee")
BORDER_COLOR = colors.HexColor("#c4d6cc")
TEXT_MUTED = colors.HexColor("#4b6157")


def _safe_local_photo_path(photo_path: str | None, upload_folder: str, static_dir: str) -> str | None:
    """Resolve a local JPG/PNG/WEBP file path for embedding in PDFs (returns None for external URLs/missing)."""
    if not photo_path:
        return None
    raw = str(photo_path).strip()
    if raw.lower().startswith(("http://", "https://")):
        return None
    norm = raw.replace("\\", "/").lstrip("/")
    if ".." in norm:
        return None
    if norm.startswith("uploads/"):
        fname = norm[len("uploads/"):]
        for base in (upload_folder, os.path.join(static_dir, "uploads")):
            cand = os.path.normpath(os.path.join(base, fname))
            if cand.startswith(os.path.normpath(base)) and os.path.isfile(cand):
                return cand
    else:
        cand = os.path.normpath(os.path.join(static_dir, norm))
        if cand.startswith(os.path.normpath(static_dir)) and os.path.isfile(cand):
            return cand
    return None


def _make_pdf_thumb(abs_path: str, size_mm: float = 16.0) -> RLImage | None:
    """Create a compact embedded JPEG thumbnail buffer for ReportLab PDFs."""
    try:
        with PILImage.open(abs_path) as img:
            rgb = img.convert("RGB")
            rgb.thumbnail((180, 180))
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=78)
            buf.seek(0)
            return RLImage(buf, width=size_mm * mm, height=size_mm * mm, kind="proportional")
    except Exception:
        return None


def build_report_dataset(
    report_type: str,
    trees: list[dict[str, Any]],
    inspections: list[dict[str, Any]],
    planting_zones: list[dict[str, Any]],
    summary: dict[str, Any],
) -> tuple[str, list[str], list[list[Any]], list[str | None]]:
    """Build (title, headers, rows, optional_photo_paths) for any of the 9 report types."""
    rt = report_type if report_type in REPORT_TITLES else "inventory"
    title = REPORT_TITLES[rt]
    photo_paths: list[str | None] = []

    if rt == "species":
        agg: dict[str, dict[str, Any]] = {}
        for t in trees:
            key = t["scientific_name"]
            if key not in agg:
                agg[key] = {
                    "common": t["common_name"], "sci": t["scientific_name"], "kn": t["kannada_name"],
                    "family": t["family_name"], "cat": t["species_category"],
                    "count": 0, "active": 0, "lost": 0, "co2_stored": 0.0, "annual_co2": 0.0, "annual_o2": 0.0,
                }
            agg[key]["count"] += 1
            if t["is_lost"]:
                agg[key]["lost"] += 1
            else:
                agg[key]["active"] += 1
                agg[key]["co2_stored"] += t["metrics"]["co2_stored_kg"]
                agg[key]["annual_co2"] += t["metrics"]["annual_co2_kg"]
                agg[key]["annual_o2"] += t["metrics"]["annual_o2_kg"]
        headers = [
            "Common Name", "Scientific Name", "Kannada Name", "Family", "Category",
            "Total", "Active", "Lost", "Active CO2e Stored (kg)", "Est. Annual CO2 (kg/yr)", "Est. Annual O2 (kg/yr)",
        ]
        rows = [
            [
                v["common"], v["sci"], v["kn"], v["family"], v["cat"],
                v["count"], v["active"], v["lost"],
                round(v["co2_stored"], 2), round(v["annual_co2"], 2), round(v["annual_o2"], 2),
            ]
            for v in sorted(agg.values(), key=lambda x: (-x["count"], x["common"]))
        ]
        return title, headers, rows, []

    if rt == "health":
        headers = [
            "Tree ID", "Common Name", "Scientific Name", "Zone", "Health Status",
            "Last Inspection", "Girth (cm)", "Height (m)", "Source", "Notes / Reason",
        ]
        rows = []
        for t in trees:
            rows.append([
                t["tree_code"], t["common_name"], t["scientific_name"], t["zone_name"],
                t["health_status"], t.get("last_inspection_date") or "—",
                t["girth_cm"], t["height_m"], t["record_source"],
                t["loss_reason"] if t["is_lost"] else (t.get("micro_environment") or ""),
            ])
            photo_paths.append(t.get("photo_path"))
        return title, headers, rows, photo_paths

    if rt == "inspections":
        headers = [
            "Inspection Date", "Tree ID", "Common Name", "Health Status", "Girth (cm)",
            "Leaf Condition", "Branch Damage", "Trunk Condition", "Dryness",
            "Visible Damage / Symptoms", "Inspector", "AI Preliminary Priority", "Notes",
        ]
        rows = [
            [
                ins.get("inspection_date") or "",
                ins.get("tree_code") or "",
                ins.get("common_name") or "",
                ins.get("health_status") or "",
                ins.get("girth_cm") or 0,
                ins.get("leaf_condition") or "",
                ins.get("branch_damage") or "",
                ins.get("trunk_condition") or "",
                ins.get("dryness_level") or "",
                "; ".join(x for x in [ins.get("visible_damage") or "", ins.get("disease_symptoms") or ""] if x),
                ins.get("inspector_name") or "",
                ins.get("ai_health_priority") or "",
                ins.get("notes") or "",
            ]
            for ins in inspections
        ]
        return title, headers, rows, []

    if rt == "lost":
        lost = [t for t in trees if t["is_lost"]]
        headers = [
            "Tree ID", "Common Name", "Scientific Name", "Zone", "Loss Reason",
            "Loss Date", "Last Girth (cm)", "Last Height (m)",
            "Historical CO2e Lost (kg)", "Carbon Lost (kg C)", "Latitude", "Longitude",
        ]
        rows = []
        for t in lost:
            rows.append([
                t["tree_code"], t["common_name"], t["scientific_name"], t["zone_name"],
                t["loss_reason"] or "—", t["loss_date"] or "—",
                t["girth_cm"], t["height_m"],
                t["metrics"]["co2_stored_kg"], t["metrics"]["carbon_stored_kg"],
                t["latitude"] if t.get("has_gps", True) and t["latitude"] is not None else "Pending",
                t["longitude"] if t.get("has_gps", True) and t["longitude"] is not None else "Pending",
            ])
            photo_paths.append(t.get("photo_path"))
        return title, headers, rows, photo_paths

    if rt == "replanting":
        headers = [
            "Zone ID", "Zone Name", "Origin", "Replaces Tree ID", "Priority", "Status",
            "Selected Species", "Micro-Environment", "Sunlight", "Soil / Moisture",
            "Water Availability", "Planted Date", "Latitude", "Longitude", "Recommended Top Species",
        ]
        rows = [
            [
                z.get("id"), z.get("zone_name"), z.get("origin_type"),
                z.get("previous_tree_code") or "—", z.get("priority"),
                z.get("plantation_status") or "Proposed",
                z.get("selected_species") or "Pending selection",
                z.get("micro_environment"),
                z.get("sunlight") or "—",
                f"{z.get('soil_type') or '—'} / {z.get('soil_moisture') or '—'}",
                z.get("water_availability") or "—",
                z.get("planted_date") or "—",
                z.get("latitude"), z.get("longitude"),
                z.get("recommended_species") or "",
            ]
            for z in planting_zones
        ]
        return title, headers, rows, []

    if rt == "co2":
        headers = [
            "Tree ID", "Common Name", "Category", "Zone", "Status",
            "DBH (cm)", "Height (m)", "Wood Density (g/cm3)",
            "AGB (kg)", "BGB (kg)", "Total Biomass (kg)",
            "Carbon Stored (kg C)", "Total CO2e Stored (kg)",
            "Est. Annual CO2 (kg/yr)", "Est. Annual O2 (kg/yr)",
        ]
        rows = [
            [
                t["tree_code"], t["common_name"], t["species_category"], t["zone_name"],
                t["health_status"], t["metrics"]["dbh_cm"], t["height_m"],
                t["metrics"]["wood_density"], t["metrics"]["agb_kg"], t["metrics"]["bgb_kg"],
                t["metrics"]["total_biomass_kg"], t["metrics"]["carbon_stored_kg"],
                t["metrics"]["co2_stored_kg"], t["metrics"]["annual_co2_kg"], t["metrics"]["annual_o2_kg"],
            ]
            for t in trees
        ]
        return title, headers, rows, []

    if rt == "zones":
        z_stats: dict[str, dict[str, Any]] = {}
        for t in trees:
            zn = t["zone_name"] or "Unspecified"
            if zn not in z_stats:
                z_stats[zn] = {
                    "zone": zn, "total": 0, "active": 0, "healthy": 0, "stressed": 0, "lost": 0,
                    "native": 0, "exotic": 0, "co2_stored": 0.0, "annual_co2": 0.0, "annual_o2": 0.0,
                }
            st = z_stats[zn]
            st["total"] += 1
            if t["is_lost"]:
                st["lost"] += 1
            else:
                st["active"] += 1
                if t["health_status"] == "Healthy":
                    st["healthy"] += 1
                else:
                    st["stressed"] += 1
                if t["species_category"] in ("Native", "Medicinal"):
                    st["native"] += 1
                elif t["species_category"] == "Exotic":
                    st["exotic"] += 1
                st["co2_stored"] += t["metrics"]["co2_stored_kg"]
                st["annual_co2"] += t["metrics"]["annual_co2_kg"]
                st["annual_o2"] += t["metrics"]["annual_o2_kg"]
        headers = [
            "Campus Zone", "Total Trees", "Active", "Healthy", "Attention/Critical/Dry", "Lost",
            "Native", "Exotic", "CO2e Stored (kg)", "Est. Annual CO2 (kg/yr)", "Est. Annual O2 (kg/yr)",
        ]
        rows = [
            [
                v["zone"], v["total"], v["active"], v["healthy"], v["stressed"], v["lost"],
                v["native"], v["exotic"], round(v["co2_stored"], 2), round(v["annual_co2"], 2), round(v["annual_o2"], 2),
            ]
            for v in sorted(z_stats.values(), key=lambda x: (-x["total"], x["zone"]))
        ]
        return title, headers, rows, []

    if rt == "native_exotic":
        headers = [
            "Tree ID", "Common Name", "Scientific Name", "Kannada Name", "Family",
            "Category", "Campus Zone", "Health Status", "CO2e Stored (kg)", "Geographical Distribution",
        ]
        sorted_t = sorted(trees, key=lambda x: (x["species_category"], x["common_name"]))
        rows = [
            [
                t["tree_code"], t["common_name"], t["scientific_name"], t["kannada_name"],
                t["family_name"], t["species_category"], t["zone_name"], t["health_status"],
                t["metrics"]["co2_stored_kg"], t.get("geographical_distribution") or "—",
            ]
            for t in sorted_t
        ]
        return title, headers, rows, []

    # Default: complete inventory
    headers = [
        "Tree ID", "Source", "Common Name", "Scientific Name", "Kannada Name",
        "Family", "Category", "Zone", "Health Status", "Girth (cm)", "Height (m)",
        "DBH (cm)", "Total Biomass (kg)", "CO2e Stored (kg)", "Est. Annual CO2 (kg/yr)",
        "Est. Annual O2 (kg/yr)", "Last Inspection", "Latitude", "Longitude",
        "Medicinal Uses", "Ecological Importance",
    ]
    rows = []
    for t in trees:
        rows.append([
            t["tree_code"], t["record_source"], t["common_name"], t["scientific_name"],
            t["kannada_name"], t["family_name"], t["species_category"], t["zone_name"],
            t["health_status"], t["girth_cm"], t["height_m"], t["metrics"]["dbh_cm"],
            t["metrics"]["total_biomass_kg"], t["metrics"]["co2_stored_kg"],
            t["metrics"]["annual_co2_kg"], t["metrics"]["annual_o2_kg"],
            t.get("last_inspection_date") or "—",
            t["latitude"] if t.get("has_gps", True) and t["latitude"] is not None else "Pending",
            t["longitude"] if t.get("has_gps", True) and t["longitude"] is not None else "Pending",
            t.get("medicinal_uses") or "", t.get("ecological_uses") or "",
        ])
        photo_paths.append(t.get("photo_path"))
    return title, headers, rows, photo_paths


def export_csv_response(report_type: str, headers: list[str], rows: list[list[Any]]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    data = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="bmsitm_{report_type}_report.csv"'},
    )


def export_excel_response(
    report_type: str,
    title: str,
    headers: list[str],
    rows: list[list[Any]],
    summary: dict[str, Any],
) -> Response:
    wb = Workbook()
    ws = wb.active
    ws.title = report_type[:31]

    title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    title_fill = PatternFill(start_color=EMERALD_HEX, end_color=EMERALD_HEX, fill_type="solid")
    sub_fill = PatternFill(start_color=EMERALD_LIGHT_HEX, end_color=EMERALD_LIGHT_HEX, fill_type="solid")
    header_fill = PatternFill(start_color="14533E", end_color="14533E", fill_type="solid")

    ncols = max(1, len(headers))
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c1 = ws.cell(row=1, column=1, value=f"BMSIT&M Tree Inventory — {title}")
    c1.font = title_font
    c1.fill = title_fill
    c1.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 26

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
    c2 = ws.cell(
        row=2,
        column=1,
        value=(
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} | "
            f"Total Records: {summary.get('total_records', 0)} | Active: {summary.get('active_trees', 0)} | "
            f"Lost: {summary.get('lost_count', 0)} | Active CO2e Stored: {summary.get('active_co2_kg', 0)} kg | "
            f"Est. Annual CO2: {summary.get('annual_co2_kg', 0)} kg/yr | Est. Annual O2: {summary.get('annual_o2_kg', 0)} kg/yr"
        ),
    )
    c2.fill = sub_fill
    c2.font = Font(name="Calibri", size=9, italic=True, color=EMERALD_HEX)

    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=col_idx, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[4].height = 22

    for r_idx, row in enumerate(rows, start=5):
        for c_idx, val in enumerate(row, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if r_idx % 2 == 0:
                cell.fill = PatternFill(start_color="F6FAF8", end_color="F6FAF8", fill_type="solid")

    for col_idx in range(1, ncols + 1):
        col_letter = get_column_letter(col_idx)
        max_len = len(str(headers[col_idx - 1]))
        for row in rows[:50]:
            max_len = max(max_len, min(42, len(str(row[col_idx - 1]))))
        ws.column_dimensions[col_letter].width = max(11, min(45, max_len + 3))

    ws.freeze_panes = "A5"

    # Second tab: Methodology & Disclaimers
    ws_meta = wb.create_sheet("Methodology & Notes")
    ws_meta.append(["BMSIT&M Environmental Calculations — Methodology & References"])
    ws_meta.cell(row=1, column=1).font = Font(bold=True, size=12, color=EMERALD_HEX)
    ws_meta.append([])
    for eq in METHODOLOGY_DOCS["equations"]:
        ws_meta.append([eq["metric"], eq["formula"], eq["notes"]])
    ws_meta.append([])
    ws_meta.append(["References"])
    for ref in METHODOLOGY_DOCS["references"]:
        ws_meta.append([ref["citation"], ref["url"]])
    ws_meta.append([])
    ws_meta.append(["Disclaimer", "Medicinal uses are traditional/botanical references only — NOT medical advice. Sample records are tagged record_source='sample'."])
    ws_meta.column_dimensions["A"].width = 34
    ws_meta.column_dimensions["B"].width = 56
    ws_meta.column_dimensions["C"].width = 60

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return Response(
        out.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="bmsitm_{report_type}_report.xlsx"'},
    )


def export_pdf_response(
    report_type: str,
    title: str,
    headers: list[str],
    rows: list[list[Any]],
    summary: dict[str, Any],
    photo_paths: list[str | None],
    upload_folder: str,
    static_dir: str,
) -> Response:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("PdfTitle", parent=styles["Heading1"], fontSize=15, textColor=colors.white, spaceAfter=2)
    sub_style = ParagraphStyle("PdfSub", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#d1fae5"))
    cell_style = ParagraphStyle("PdfCell", parent=styles["Normal"], fontSize=6.8, leading=8.4, textColor=colors.HexColor("#11221b"))
    hdr_style = ParagraphStyle("PdfHdr", parent=styles["Normal"], fontSize=7.0, leading=8.5, textColor=colors.white, fontName="Helvetica-Bold")
    note_style = ParagraphStyle("PdfNote", parent=styles["Normal"], fontSize=7.5, leading=10, textColor=TEXT_MUTED)

    story: list[Any] = []

    banner_tbl = Table(
        [[
            Paragraph(f"BMSIT&amp;M Campus Tree Inventory — {title}", title_style),
        ], [
            Paragraph(
                f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}  |  "
                f"BMSIT&amp;M, Yelahanka, Bengaluru (13.1331°N, 77.5685°E)  |  "
                f"Total: {summary.get('total_records', 0)}  |  Active: {summary.get('active_trees', 0)}  |  "
                f"Lost: {summary.get('lost_count', 0)}  |  CO2e Stored: {summary.get('active_co2_kg', 0)} kg  |  "
                f"Est. Annual CO2: {summary.get('annual_co2_kg', 0)} kg/yr  |  Est. Annual O2: {summary.get('annual_o2_kg', 0)} kg/yr",
                sub_style,
            )
        ]],
        colWidths=[272 * mm],
    )
    banner_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), EMERALD_COLOR),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(banner_tbl)
    story.append(Spacer(1, 5 * mm))

    include_photos = report_type in ("inventory", "health", "lost") and bool(photo_paths)
    # Trim ultra-wide columns cleanly for crisp landscape A4 PDF printing.
    if report_type == "inventory":
        keep_idx = [0, 2, 3, 6, 7, 8, 9, 10, 13, 14, 15, 16]
    elif report_type == "replanting":
        keep_idx = [1, 2, 3, 4, 5, 6, 7, 8, 10, 11]
    elif report_type == "co2":
        keep_idx = [0, 1, 2, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14]
    elif report_type == "inspections":
        keep_idx = [0, 1, 2, 3, 4, 5, 6, 7, 9, 11, 12]
    else:
        keep_idx = list(range(min(len(headers), 12)))

    disp_headers = (["Photo"] if include_photos else []) + [headers[i] for i in keep_idx]
    table_data: list[list[Any]] = [[Paragraph(str(h), hdr_style) for h in disp_headers]]

    for row_idx, r in enumerate(rows):
        row_cells: list[Any] = []
        if include_photos:
            p_rel = photo_paths[row_idx] if row_idx < len(photo_paths) else None
            abs_p = _safe_local_photo_path(p_rel, upload_folder, static_dir)
            thumb = _make_pdf_thumb(abs_p, size_mm=14.0) if abs_p else None
            row_cells.append(thumb if thumb else Paragraph("No local photo", cell_style))
        for i in keep_idx:
            raw_val = str(r[i]) if i < len(r) and r[i] is not None else "—"
            safe_val = raw_val.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            if len(safe_val) > 95:
                safe_val = safe_val[:92] + "..."
            row_cells.append(Paragraph(safe_val, cell_style))
        table_data.append(row_cells)

    if len(table_data) == 1:
        story.append(Paragraph("No records match this report filter.", note_style))
    else:
        avail_w = 272 * mm
        photo_col_w = 18 * mm if include_photos else 0
        other_cnt = len(disp_headers) - (1 if include_photos else 0)
        other_w = (avail_w - photo_col_w) / max(1, other_cnt)
        col_widths = ([photo_col_w] if include_photos else []) + [other_w] * other_cnt

        tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14533e")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4faf6")]),
            ("GRID", (0, 0), (-1, -1), 0.35, BORDER_COLOR),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        story.append(tbl)

    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(
        "<b>Methodology &amp; Transparency Notes:</b> AGB = 0.0673 × (ρ × DBH_cm² × H_m)^0.976 (Chave et al., 2014); "
        "BGB = 0.24 × AGB (IPCC 2006 / Mokany et al., 2006); Carbon = 0.47 × Total Biomass; "
        "CO2e Stored = Carbon × 44/12. Annual CO2 sequestration and O2 production (Nowak et al., 2007) are modeled estimates, "
        "NOT direct gas-exchange measurements. Traditional medicinal notes are NOT medical advice. "
        "Records tagged 'sample' are illustrative demo data (Wikimedia Commons photos) — not verified field survey records.",
        note_style,
    ))

    doc.build(story)
    buf.seek(0)
    return Response(
        buf.getvalue(),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="bmsitm_{report_type}_report.pdf"'},
    )
