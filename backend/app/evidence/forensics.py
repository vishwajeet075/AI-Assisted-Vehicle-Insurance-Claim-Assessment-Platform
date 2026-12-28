from __future__ import annotations

import re
from datetime import UTC, date, datetime
from io import BytesIO
from typing import Any

import pypdfium2 as pdfium
from PIL import ExifTags, Image

_IMAGE_EDITOR_KEYWORDS = (
    "photoshop",
    "lightroom",
    "gimp",
    "canva",
    "snapseed",
    "picsart",
    "pixlr",
    "paint.net",
    "affinity",
    "corel",
    "illustrator",
    "figma",
    "midjourney",
    "dall-e",
    "stable diffusion",
    "firefly",
    "snipping tool",
    "screenshot",
)

_PDF_EDITOR_KEYWORDS = (
    "photoshop",
    "canva",
    "gimp",
    "illustrator",
    "figma",
    "inkscape",
    "coreldraw",
    "picsart",
    "ilovepdf",
    "smallpdf",
    "sejda",
    "pdfescape",
    "online2pdf",
    "foxit pdf editor",
    "nitro pro",
)

HIGH_CONFIDENCE_FORENSICS_FLAGS = frozenset(
    {
        "photo_captured_before_incident",
        "photo_editing_software_detected",
        "c2pa_ai_provenance_detected",
        "spoofed_camera_exif_suspected",
        "pdf_editing_tool_detected",
        "pdf_modified_after_creation",
        "pdf_created_before_incident",
    }
)

_AI_PROVENANCE_MARKERS = (
    "trainedalgorithmicmedia",
    "compositewithtrainedalgorithmicmedia",
    "algorithmicmedia",
    "google imagen",
    "synthid",
    "midjourney",
    "dall-e",
    "openai",
    "stable diffusion",
    "comfyui",
    "automatic1111",
    "black forest labs",
    "adobe firefly",
)

_CAMERA_OPTICS_TAGS = (
    "ExposureTime",
    "FNumber",
    "ISOSpeedRatings",
    "PhotographicSensitivity",
    "FocalLength",
    "ShutterSpeedValue",
    "ApertureValue",
)

_EXIF_IFD_TAG = 0x8769
_GPS_IFD_TAG = 0x8825
_TAG_NAME_BY_ID = {tag_id: name for tag_id, name in ExifTags.TAGS.items()}
_GPS_TAG_NAME_BY_ID = {tag_id: name for tag_id, name in ExifTags.GPSTAGS.items()}

_PDF_DATE_RE = re.compile(
    r"^(?:D:)?(?P<year>\d{4})(?P<month>\d{2})?(?P<day>\d{2})?"
    r"(?P<hour>\d{2})?(?P<minute>\d{2})?(?P<second>\d{2})?"
)
_XMP_CREATOR_RE = re.compile(r"<xmp:CreatorTool>([^<]+)</xmp:CreatorTool>", re.IGNORECASE)


def _clean_text(value: object, *, max_len: int = 160) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="ignore").strip("\x00 ").strip()
    else:
        text = str(value).strip("\x00 ").strip()
    if not text:
        return None
    return text[:max_len]


def _parse_exif_datetime(raw: str | None) -> tuple[str | None, str | None]:
    if not raw:
        return None, None
    cleaned = raw.strip()
    for fmt in (
        "%Y:%m:%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y:%m:%d",
        "%Y-%m-%d",
    ):
        try:
            dt = datetime.strptime(cleaned[:19], fmt)
            return dt.isoformat(), dt.date().isoformat()
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        return dt.isoformat(), dt.date().isoformat()
    except ValueError:
        return None, None


def _parse_pdf_datetime(raw: str | None) -> tuple[datetime | None, str | None, str | None]:
    if not raw:
        return None, None, None
    cleaned = raw.strip()
    try:
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        dt_utc = dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo else dt
        return dt_utc, dt.isoformat(), dt_utc.date().isoformat()
    except ValueError:
        pass
    match = _PDF_DATE_RE.match(cleaned)
    if not match:
        return None, None, None
    try:
        year = int(match.group("year"))
        month = int(match.group("month") or 1)
        day = int(match.group("day") or 1)
        hour = int(match.group("hour") or 0)
        minute = int(match.group("minute") or 0)
        second = int(match.group("second") or 0)
        dt = datetime(year, month, day, hour, minute, second)
        return dt, dt.isoformat(), dt.date().isoformat()
    except ValueError:
        return None, None, None


def _rational_to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        if isinstance(value, tuple) and len(value) == 2 and value[1]:
            return float(value[0]) / float(value[1])
        return None


def _dms_to_decimal(dms: Any, ref: str | None) -> float | None:
    if not isinstance(dms, (tuple, list)) or len(dms) != 3:
        return None
    parts = [_rational_to_float(item) for item in dms]
    if any(part is None for part in parts):
        return None
    deg, mins, secs = parts  # type: ignore[misc]
    decimal = float(deg) + float(mins) / 60.0 + float(secs) / 3600.0
    if ref and ref.upper() in {"S", "W"}:
        decimal = -decimal
    return round(decimal, 5)


def _match_keywords(text: str | None, keywords: tuple[str, ...]) -> str | None:
    if not text:
        return None
    lowered = text.casefold()
    for kw in keywords:
        if kw in lowered:
            return kw
    return None


def _parse_date_like(value: str | date | datetime | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _detect_ai_or_c2pa_provenance(
    image_bytes: bytes,
    info_dict: dict[str, Any] | None,
    software: str | None,
) -> tuple[str | None, bool]:
    """Scan XMP/EXIF/PNG chunks and C2PA JUMBF segments for AI generation provenance."""
    segments: list[str] = []
    if software:
        segments.append(software)
    if isinstance(info_dict, dict):
        for key in (
            "Software",
            "software",
            "CreatorTool",
            "parameters",
            "Comment",
            "Description",
            "XML:com.adobe.xmp",
            "xmp",
        ):
            val = _clean_text(info_dict.get(key), max_len=4000)
            if val:
                segments.append(val)

    head_tail = image_bytes[:131072] + (
        image_bytes[-131072:] if len(image_bytes) > 131072 else b""
    )
    decoded_scan = head_tail.decode("latin-1", errors="ignore")
    has_c2pa_box = ("c2pa" in decoded_scan) or ("jumb" in decoded_scan)
    haystack = (" ".join(segments) + " " + decoded_scan).casefold()

    for marker in _AI_PROVENANCE_MARKERS:
        if marker in haystack:
            return marker, has_c2pa_box
    if has_c2pa_box and "digitalcapture" not in haystack:
        return "c2pa_unverified_manifest", True
    return None, has_c2pa_box


def extract_image_forensics(
    image_bytes: bytes,
    mime_type: str,
    *,
    kind: str = "image",
    capture_source: str = "gallery_upload",
) -> dict[str, Any]:
    """Extract camera, software, hardware MakerNote/optics, C2PA, and GPS metadata."""
    normalized_source = (
        capture_source if capture_source in {"live_camera", "gallery_upload"} else "gallery_upload"
    )
    base: dict[str, Any] = {
        "kind": kind,
        "mime_type": mime_type,
        "capture_source": normalized_source,
        "width": None,
        "height": None,
        "camera_make": None,
        "camera_model": None,
        "software": None,
        "captured_at": None,
        "captured_date": None,
        "has_exif": False,
        "has_maker_note": False,
        "has_camera_optics": False,
        "has_hardware_provenance": False,
        "c2pa_present": False,
        "ai_provenance_marker": None,
        "has_gps": False,
        "gps_coordinates": None,
        "flags": [],
    }
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            base["width"], base["height"] = img.size
            exif = img.getexif()
            exif_ifd = exif.get_ifd(_EXIF_IFD_TAG) if exif else {}
            gps_ifd = exif.get_ifd(_GPS_IFD_TAG) if exif else {}

            top_tags = {_TAG_NAME_BY_ID.get(k, str(k)): v for k, v in (exif or {}).items()}
            sub_tags = {_TAG_NAME_BY_ID.get(k, str(k)): v for k, v in (exif_ifd or {}).items()}
            gps_tags = {_GPS_TAG_NAME_BY_ID.get(k, str(k)): v for k, v in (gps_ifd or {}).items()}

            camera_make = _clean_text(top_tags.get("Make"))
            camera_model = _clean_text(top_tags.get("Model"))
            software = _clean_text(top_tags.get("Software"))

            if not software and isinstance(img.info, dict):
                info_sw = _clean_text(
                    img.info.get("Software")
                    or img.info.get("software")
                    or img.info.get("CreatorTool")
                )
                if not info_sw:
                    xmp_raw = _clean_text(
                        img.info.get("XML:com.adobe.xmp") or img.info.get("xmp"),
                        max_len=4000,
                    )
                    if xmp_raw:
                        match = _XMP_CREATOR_RE.search(xmp_raw)
                        if match:
                            info_sw = _clean_text(match.group(1))
                software = info_sw

            raw_capture = _clean_text(
                sub_tags.get("DateTimeOriginal")
                or sub_tags.get("DateTimeDigitized")
                or top_tags.get("DateTime")
            )
            captured_at, captured_date = _parse_exif_datetime(raw_capture)

            lat = _dms_to_decimal(
                gps_tags.get("GPSLatitude"), _clean_text(gps_tags.get("GPSLatitudeRef"))
            )
            lon = _dms_to_decimal(
                gps_tags.get("GPSLongitude"), _clean_text(gps_tags.get("GPSLongitudeRef"))
            )
            has_gps = bool(gps_tags) and lat is not None and lon is not None
            has_exif = bool(top_tags or sub_tags or gps_tags)
            has_maker_note = bool(sub_tags.get("MakerNote"))
            has_camera_optics = any(
                sub_tags.get(tag) is not None or top_tags.get(tag) is not None
                for tag in _CAMERA_OPTICS_TAGS
            )
            has_hardware_provenance = has_maker_note or has_camera_optics
            ai_marker, c2pa_present = _detect_ai_or_c2pa_provenance(
                image_bytes,
                img.info if isinstance(img.info, dict) else None,
                software,
            )

            flags: list[str] = []
            if _match_keywords(software, _IMAGE_EDITOR_KEYWORDS):
                flags.append("photo_editing_software_detected")
            if ai_marker is not None:
                flags.append("c2pa_ai_provenance_detected")
            if (camera_make or camera_model) and not has_hardware_provenance:
                flags.append("spoofed_camera_exif_suspected")
            if not has_exif:
                flags.append("photo_exif_stripped")

            base.update(
                {
                    "camera_make": camera_make,
                    "camera_model": camera_model,
                    "software": software,
                    "captured_at": captured_at,
                    "captured_date": captured_date,
                    "has_exif": has_exif,
                    "has_maker_note": has_maker_note,
                    "has_camera_optics": has_camera_optics,
                    "has_hardware_provenance": has_hardware_provenance,
                    "c2pa_present": c2pa_present,
                    "ai_provenance_marker": ai_marker,
                    "has_gps": has_gps,
                    "gps_coordinates": {"lat": lat, "lon": lon} if has_gps else None,
                    "flags": flags,
                }
            )
            return base
    except Exception:
        base["flags"] = ["photo_exif_stripped"]
        return base


def extract_document_forensics(document_bytes: bytes, mime_type: str) -> dict[str, Any]:
    """Extract PDF creator/producer/timestamp forensics or image EXIF for scanned documents."""
    if mime_type != "application/pdf":
        return extract_image_forensics(document_bytes, mime_type, kind="document_image")

    base: dict[str, Any] = {
        "kind": "pdf",
        "mime_type": mime_type,
        "page_count": None,
        "creator": None,
        "producer": None,
        "author": None,
        "title": None,
        "creation_at": None,
        "creation_date": None,
        "mod_at": None,
        "mod_date": None,
        "flags": [],
    }
    doc = None
    try:
        doc = pdfium.PdfDocument(document_bytes)
        base["page_count"] = len(doc)
        meta = doc.get_metadata_dict() or {}
        creator = _clean_text(meta.get("Creator"))
        producer = _clean_text(meta.get("Producer"))
        author = _clean_text(meta.get("Author"))
        title = _clean_text(meta.get("Title"))
        created_dt, creation_at, creation_date = _parse_pdf_datetime(
            _clean_text(meta.get("CreationDate"))
        )
        mod_dt, mod_at, mod_date = _parse_pdf_datetime(_clean_text(meta.get("ModDate")))

        flags: list[str] = []
        combined_tools = " ".join(part for part in (creator, producer) if part)
        if _match_keywords(combined_tools, _PDF_EDITOR_KEYWORDS):
            flags.append("pdf_editing_tool_detected")
        if created_dt and mod_dt and (mod_dt - created_dt).total_seconds() > 600:
            flags.append("pdf_modified_after_creation")
        if not any((creator, producer, creation_date, mod_date)):
            flags.append("pdf_metadata_stripped")

        base.update(
            {
                "creator": creator,
                "producer": producer,
                "author": author,
                "title": title,
                "creation_at": creation_at,
                "creation_date": creation_date,
                "mod_at": mod_at,
                "mod_date": mod_date,
                "flags": flags,
            }
        )
        return base
    except Exception:
        base["flags"] = ["pdf_metadata_unreadable"]
        return base
    finally:
        if doc is not None:
            doc.close()


def evaluate_claim_evidence_forensics(
    *,
    image_items: list[dict[str, Any]],
    document_items: list[dict[str, Any]],
    incident_at: str | date | datetime | None = None,
) -> dict[str, Any]:
    """Evaluate persisted EXIF/PDF forensics against the claim incident date."""
    incident_date = _parse_date_like(incident_at)
    all_flags: set[str] = set()
    warnings: list[str] = []
    analyzed_images: list[dict[str, Any]] = []
    analyzed_documents: list[dict[str, Any]] = []

    for img in image_items:
        meta = dict(img.get("forensics_metadata") or {})
        flags = list(meta.get("flags") or [])
        evidence_id = img.get("evidence_id")
        software = meta.get("software")
        captured_date_str = meta.get("captured_date")
        captured_date = _parse_date_like(captured_date_str)

        if "photo_editing_software_detected" in flags:
            warnings.append(
                f"Photo #{evidence_id} metadata references image editing software ({software})."
            )
        if "c2pa_ai_provenance_detected" in flags:
            warnings.append(
                f"Photo #{evidence_id} contains C2PA or generative-AI metadata markers "
                f"({meta.get('ai_provenance_marker')})."
            )
        if "spoofed_camera_exif_suspected" in flags:
            cam_label = " ".join(
                part for part in (meta.get("camera_make"), meta.get("camera_model")) if part
            )
            warnings.append(
                f"Photo #{evidence_id} claims camera hardware ({cam_label}) without "
                "hardware MakerNote or optical exposure tags."
            )
        if incident_date and captured_date and captured_date < incident_date:
            if "photo_captured_before_incident" not in flags:
                flags.append("photo_captured_before_incident")
            warnings.append(
                f"Photo #{evidence_id} EXIF capture date ({captured_date.isoformat()}) "
                f"precedes reported incident date ({incident_date.isoformat()})."
            )
        all_flags.update(flags)
        analyzed_images.append(
            {
                "evidence_id": evidence_id,
                "capture_source": meta.get("capture_source") or "gallery_upload",
                "camera_make": meta.get("camera_make"),
                "camera_model": meta.get("camera_model"),
                "software": software,
                "captured_date": captured_date_str,
                "has_exif": bool(meta.get("has_exif")),
                "has_hardware_provenance": bool(meta.get("has_hardware_provenance")),
                "c2pa_present": bool(meta.get("c2pa_present")),
                "ai_provenance_marker": meta.get("ai_provenance_marker"),
                "has_gps": bool(meta.get("has_gps")),
                "gps_coordinates": meta.get("gps_coordinates"),
                "flags": flags,
            }
        )

    for doc in document_items:
        meta = dict(doc.get("forensics_metadata") or {})
        flags = list(meta.get("flags") or [])
        evidence_id = doc.get("evidence_id")
        creator = meta.get("creator")
        producer = meta.get("producer")
        creation_date_str = meta.get("creation_date")
        creation_date = _parse_date_like(creation_date_str)

        if "pdf_editing_tool_detected" in flags:
            tool_label = creator or producer or "design/PDF editor"
            warnings.append(
                f"Estimate document #{evidence_id} was generated or edited with "
                f"{tool_label}."
            )
        if "pdf_modified_after_creation" in flags:
            warnings.append(
                f"Estimate PDF #{evidence_id} modification timestamp ({meta.get('mod_date')}) "
                f"is later than its creation timestamp ({creation_date_str})."
            )
        if "photo_editing_software_detected" in flags:
            warnings.append(
                f"Document image #{evidence_id} references editing software "
                f"({meta.get('software')})."
            )
        if incident_date and creation_date and creation_date < incident_date:
            if "pdf_created_before_incident" not in flags:
                flags.append("pdf_created_before_incident")
            warnings.append(
                f"Estimate PDF #{evidence_id} creation date ({creation_date.isoformat()}) "
                f"precedes reported incident date ({incident_date.isoformat()})."
            )
        all_flags.update(flags)
        analyzed_documents.append(
            {
                "evidence_id": evidence_id,
                "document_type": doc.get("document_type"),
                "creator": creator,
                "producer": producer,
                "creation_date": creation_date_str,
                "mod_date": meta.get("mod_date"),
                "page_count": meta.get("page_count"),
                "software": meta.get("software"),
                "captured_date": meta.get("captured_date"),
                "flags": flags,
            }
        )

    has_live_or_hardware_provenance = any(
        img.get("capture_source") == "live_camera" or img.get("has_hardware_provenance")
        for img in analyzed_images
    )
    unverified_gallery_upload = bool(analyzed_images) and not has_live_or_hardware_provenance

    tamper_signals = sorted(all_flags & HIGH_CONFIDENCE_FORENSICS_FLAGS)
    return {
        "status": "succeeded",
        "images": analyzed_images,
        "documents": analyzed_documents,
        "forensics_flags": sorted(all_flags),
        "tamper_signals": tamper_signals,
        "has_live_or_hardware_provenance": has_live_or_hardware_provenance,
        "unverified_gallery_upload": unverified_gallery_upload,
        "warnings": warnings,
    }
