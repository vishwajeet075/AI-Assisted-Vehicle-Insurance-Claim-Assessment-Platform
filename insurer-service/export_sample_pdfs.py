from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from db import SEED_POLICIES


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _format_date(iso_date: str) -> str:
    return date.fromisoformat(iso_date).strftime("%d %b %Y")


def _build_simple_pdf(lines: list[tuple[str, int, bool]]) -> bytes:
    """Build a crisp single-page searchable PDF with Helvetica text."""
    stream_cmds = ["BT"]
    y = 760
    for text, size, bold in lines:
        if not text:
            y -= 8
            continue
        font = "/F2" if bold else "/F1"
        stream_cmds.append(f"{font} {size} Tf")
        stream_cmds.append(f"1 0 0 1 54 {y} Tm")
        stream_cmds.append(f"({_pdf_escape(text)}) Tj")
        y -= size + 7
    stream_cmds.append("ET")
    content_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
        (
            f"6 0 obj\n<< /Length {len(content_bytes)} >>\nstream\n".encode("ascii")
            + content_bytes
            + b"\nendstream\nendobj\n"
        ),
    ]

    header = b"%PDF-1.4\n"
    offsets: list[int] = []
    body = bytearray(header)
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)

    xref_start = len(body)
    body.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    body.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        body.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    body.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_start}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(body)


def render_policy_pdf(item: dict) -> bytes:
    coverage_label = item["coverage_type"].replace("_", " ").title()
    zero_dep_label = "Included" if item["zero_depreciation"] else "Not included"
    idv_label = (
        f"INR {int(item['insured_declared_value']):,}"
        if item.get("insured_declared_value") is not None
        else "Not applicable"
    )
    ncb_label = (
        f"{int(item['ncb_percentage'])} percent"
        if item.get("ncb_percentage") is not None
        else "0 percent"
    )
    add_ons = ", ".join(item.get("add_ons") or []) or "None"
    lines: list[tuple[str, int, bool]] = [
        ("VEHICLE MOTOR POLICY", 11, True),
        ("MOTOR INSURANCE POLICY SCHEDULE", 14, True),
        ("", 10, False),
        (f"POLICY NO. {item['policy_number']}", 12, True),
        (f"INSURER {item['insurer_name']}", 10, False),
        (f"POLICYHOLDER {item['insured_name']}", 10, False),
        (f"POLICY ISSUE DATE {_format_date(item['start_date'])}", 10, False),
        ("", 10, False),
        ("INSURED VEHICLE", 11, True),
        (f"Make and model {item['vehicle_make']} {item['vehicle_model']}", 10, False),
        (f"Model year and variant {item['vehicle_year']} {item.get('vehicle_variant') or ''}".strip(), 10, False),
        (f"Fuel type {item.get('fuel_type') or 'Petrol'}", 10, False),
        (f"Registration {item['vehicle_registration']}", 10, False),
        ("", 10, False),
        ("COVERAGE AND POLICY TERMS", 11, True),
        (f"Policy status {item['status'].replace('_', ' ').title()}", 10, False),
        (f"Coverage type {coverage_label}", 10, False),
        (f"Policy start date {_format_date(item['start_date'])}", 10, False),
        (f"Policy end date {_format_date(item['end_date'])}", 10, False),
        (f"Coverage limit INR {int(item['coverage_limit']):,}", 10, False),
        (f"Compulsory deductible INR {int(item['deductible']):,}", 10, False),
        (f"Insured declared value {idv_label}", 10, False),
        (f"No-claim bonus {ncb_label}", 10, False),
        (f"Zero depreciation add-on {zero_dep_label}", 10, False),
        (f"Additional add-ons {add_ons}", 10, False),
        ("", 10, False),
        ("SCHEDULE NOTES", 11, True),
        (str(item.get("notes") or "Official motor insurance policy schedule."), 9, False),
    ]
    return _build_simple_pdf(lines)


def _is_valid_demo_policy(item: dict) -> bool:
    return (
        item.get("status") == "active"
        and item.get("premium_status") == "paid"
        and item.get("coverage_type") == "comprehensive"
        and not item.get("total_loss_settled")
        and item.get("holder_email") is None
        and item.get("policy_number") not in {"NEX-2026-MTC-07", "POL001", "POL002"}
    )


def main() -> None:
    out_dir = Path(__file__).resolve().parent / "sample_pdfs"
    out_dir.mkdir(parents=True, exist_ok=True)
    for existing in out_dir.glob("*.pdf"):
        existing.unlink()
    valid_policies = [item for item in SEED_POLICIES if _is_valid_demo_policy(item)]
    for item in valid_policies:
        filename = f"{item['policy_number']}.pdf"
        (out_dir / filename).write_bytes(render_policy_pdf(item))
    print(f"Generated {len(valid_policies)} valid policy PDFs in {out_dir}")


if __name__ == "__main__":
    main()
