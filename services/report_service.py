"""Incident Report export service (PDF via ReportLab & UTF-8-SIG CSV from MySQL)."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from config.settings import sanitize_filename
from database.repositories.audit_repo import AuditRepository
from database.repositories.mission_repo import MissionRepository
from database.session import get_session
from services.media import is_image_file


def _esc(value: Any) -> str:
    """Escape XML special characters before embedding user text in ReportLab Paragraph."""
    if value is None:
        return ""
    return xml_escape(str(value))


def export_mission_pdf(
    mission_code: str,
    output_dir: Path,
    uploads_dir: Path,
    exported_by_user_id: Optional[int] = None,
) -> Path:
    """Export a comprehensive Incident Mission Report PDF directly from MySQL."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    up_dir = Path(uploads_dir)

    with get_session() as db:
        mission = MissionRepository.get_by_code(db, mission_code)
        if mission is None:
            raise ValueError(f"Mission '{mission_code}' not found in database.")

        station_code = mission.station.station_code if mission.station else "-"
        os_platform = mission.station.os_platform if mission.station else "-"
        operator = mission.user.username if mission.user else "-"

        meta = {
            "mission_code": mission.mission_code,
            "title": mission.title,
            "category": mission.category,
            "priority": mission.priority,
            "status": mission.status,
            "station_code": station_code,
            "os_platform": os_platform,
            "operator": operator,
            "location": mission.location or "N/A",
            "latitude": f"{mission.latitude:.6f}" if mission.latitude is not None else "N/A",
            "longitude": f"{mission.longitude:.6f}" if mission.longitude is not None else "N/A",
            "description": mission.description or "",
            "command_note": mission.command_note or "",
            "created_at": mission.created_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
        }

        files_data: list[dict[str, Any]] = []
        for f in mission.files:
            ts_list = [
                {
                    "packets_sent": ts.packets_sent,
                    "packets_retransmitted": ts.packets_retransmitted,
                    "packets_out_of_order": ts.packets_out_of_order,
                    "packets_corrupted": ts.packets_corrupted,
                    "avg_rtt_ms": float(ts.avg_rtt_ms),
                    "avg_speed_kbps": float(ts.avg_speed_kbps),
                    "result": ts.result,
                }
                for ts in f.transfer_sessions
            ]
            files_data.append(
                {
                    "file_role": f.file_role,
                    "original_name": f.original_name,
                    "stored_path": f.stored_path,
                    "file_size": f.file_size,
                    "sha256_expected": f.sha256_expected,
                    "sha256_actual": f.sha256_actual or "-",
                    "is_verified": bool(f.is_verified),
                    "sessions": ts_list,
                }
            )

        messages_data = [
            {
                "sender_role": msg.sender_role,
                "content": msg.content,
                "created_at": msg.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            }
            for msg in mission.messages
        ]

        AuditRepository.log_action(
            db,
            action="REPORT_EXPORTED_PDF",
            detail=f"mission={mission_code}",
            user_id=exported_by_user_id,
            station_id=mission.station_id,
        )

    pdf_path = out_dir / f"{sanitize_filename(mission_code)}_report.pdf"
    styles = getSampleStyleSheet()
    story: list[Any] = []

    exported_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    story.append(Paragraph("<b>FieldRelay Incident Mission Report</b>", styles["Title"]))
    story.append(
        Paragraph(
            f"Mission: <b>{_esc(meta['mission_code'])}</b> | "
            f"Priority: <b>{_esc(meta['priority'])}</b> | "
            f"Status: <b>{_esc(meta['status'])}</b> | Exported: {_esc(exported_ts)}",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 12))

    # Metadata table
    meta_rows = [
        ["Title", Paragraph(_esc(meta["title"]), styles["Normal"])],
        ["Category", _esc(meta["category"])],
        ["Station", f"{meta['station_code']} ({meta['os_platform']})"],
        ["Operator", _esc(meta["operator"])],
        ["Location / GPS", f"{_esc(meta['location'])} ({meta['latitude']}, {meta['longitude']})"],
        ["Created At", meta["created_at"]],
        ["Description", Paragraph(_esc(meta["description"]), styles["Normal"])],
        ["Command Note", Paragraph(_esc(meta["command_note"]), styles["Normal"])],
    ]
    meta_table = Table(meta_rows, colWidths=[110, 390])
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#E2E8F0")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
            ]
        )
    )
    story.append(meta_table)
    story.append(Spacer(1, 14))

    # Files & SHA-256 table
    story.append(Paragraph("<b>Files &amp; SHA-256 Integrity</b>", styles["Heading2"]))
    file_rows: list[list[Any]] = [["Role", "Filename", "Size (B)", "SHA-256 Actual", "Verified"]]
    for f in files_data:
        file_rows.append(
            [
                f["file_role"],
                Paragraph(_esc(f["original_name"]), styles["Normal"]),
                str(f["file_size"]),
                f["sha256_actual"][:16] + "..." if len(f["sha256_actual"]) > 16 else f["sha256_actual"],
                "VERIFIED" if f["is_verified"] else "UNVERIFIED",
            ]
        )
    if len(file_rows) == 1:
        file_rows.append(["-", "No files attached", "0", "-", "-"])
    ft_table = Table(file_rows, colWidths=[65, 185, 65, 115, 70])
    ft_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(ft_table)
    story.append(Spacer(1, 14))

    # Priority RUDP Transfer Metrics
    story.append(Paragraph("<b>Priority RUDP Transfer Metrics</b>", styles["Heading2"]))
    ts_rows: list[list[Any]] = [
        ["File", "Sent", "Retx", "OOO", "Corrupt", "RTT (ms)", "Speed (KB/s)", "Result"]
    ]
    for f in files_data:
        for ts in f["sessions"]:
            ts_rows.append(
                [
                    Paragraph(_esc(f["original_name"]), styles["Normal"]),
                    str(ts["packets_sent"]),
                    str(ts["packets_retransmitted"]),
                    str(ts["packets_out_of_order"]),
                    str(ts["packets_corrupted"]),
                    f"{ts['avg_rtt_ms']:.2f}",
                    f"{ts['avg_speed_kbps']:.2f}",
                    ts["result"],
                ]
            )
    if len(ts_rows) == 1:
        ts_rows.append(["-", "0", "0", "0", "0", "0.00", "0.00", "-"])
    ts_table = Table(ts_rows, colWidths=[130, 45, 45, 45, 50, 55, 65, 65])
    ts_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(ts_table)
    story.append(Spacer(1, 14))

    # Media Evidence Preview (graceful fallback if missing/corrupted)
    image_candidates = [
        f for f in files_data if f["file_role"] == "ORIGINAL" and is_image_file(Path(f["original_name"]))
    ] + [
        f for f in files_data if f["file_role"] == "THUMBNAIL" and is_image_file(Path(f["original_name"]))
    ]
    embedded_any = False
    for img_meta in image_candidates:
        candidate_path = up_dir / img_meta["stored_path"]
        if not candidate_path.is_file():
            candidate_path = up_dir / img_meta["original_name"]
        if not candidate_path.is_file():
            alt = Path(img_meta["stored_path"])
            if alt.is_file():
                candidate_path = alt
            else:
                continue
        try:
            with PILImage.open(candidate_path) as pil_img:
                pil_img = pil_img.convert("RGB")
                pil_img.thumbnail((420, 240), PILImage.Resampling.LANCZOS)
                buf = io.BytesIO()
                pil_img.save(buf, format="JPEG", quality=80)
                buf.seek(0)
                w, h = pil_img.size
            if not embedded_any:
                story.append(Paragraph("<b>Media Evidence Preview</b>", styles["Heading2"]))
                embedded_any = True
            story.append(Paragraph(_esc(img_meta["original_name"]), styles["Normal"]))
            story.append(RLImage(buf, width=float(w), height=float(h)))
            story.append(Spacer(1, 8))
        except Exception:
            continue

    # Two-Way Dispatch Log
    story.append(Paragraph("<b>Two-Way Dispatch Log</b>", styles["Heading2"]))
    if not messages_data:
        story.append(Paragraph("No dispatch messages recorded.", styles["Normal"]))
    else:
        for msg in messages_data:
            story.append(
                Paragraph(
                    f"[{_esc(msg['created_at'])}] <b>{_esc(msg['sender_role'])}</b>: "
                    f"{_esc(msg['content'])}",
                    styles["Normal"],
                )
            )

    doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
    doc.build(story)
    return pdf_path


def export_missions_csv(
    output_dir: Path,
    exported_by_user_id: Optional[int] = None,
) -> Path:
    """Export all Missions and aggregated RUDP metrics to a UTF-8-SIG CSV file."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    csv_path = out_dir / f"fieldrelay_missions_{ts_str}.csv"

    rows: list[dict[str, Any]] = []
    with get_session() as db:
        missions = MissionRepository.list_missions(db, limit=1000)
        for m in missions:
            files_total = len(m.files)
            files_verified = sum(1 for f in m.files if f.is_verified)
            rtts: list[float] = []
            speeds: list[float] = []
            for f in m.files:
                for ts in f.transfer_sessions:
                    if float(ts.avg_rtt_ms) > 0:
                        rtts.append(float(ts.avg_rtt_ms))
                    if float(ts.avg_speed_kbps) > 0:
                        speeds.append(float(ts.avg_speed_kbps))
            rows.append(
                {
                    "mission_code": m.mission_code,
                    "title": m.title,
                    "category": m.category,
                    "priority": m.priority,
                    "status": m.status,
                    "station_code": m.station.station_code if m.station else "",
                    "operator": m.user.username if m.user else "",
                    "location": m.location or "",
                    "latitude": f"{m.latitude:.6f}" if m.latitude is not None else "",
                    "longitude": f"{m.longitude:.6f}" if m.longitude is not None else "",
                    "files_total": files_total,
                    "files_verified": files_verified,
                    "avg_rtt_ms": f"{(sum(rtts) / len(rtts)):.2f}" if rtts else "0.00",
                    "avg_speed_kbps": f"{(sum(speeds) / len(speeds)):.2f}" if speeds else "0.00",
                    "created_at": m.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                }
            )

        AuditRepository.log_action(
            db,
            action="REPORT_EXPORTED_CSV",
            detail=f"count={len(rows)} file={csv_path.name}",
            user_id=exported_by_user_id,
        )

    fieldnames = [
        "mission_code",
        "title",
        "category",
        "priority",
        "status",
        "station_code",
        "operator",
        "location",
        "latitude",
        "longitude",
        "files_total",
        "files_verified",
        "avg_rtt_ms",
        "avg_speed_kbps",
        "created_at",
    ]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    return csv_path
