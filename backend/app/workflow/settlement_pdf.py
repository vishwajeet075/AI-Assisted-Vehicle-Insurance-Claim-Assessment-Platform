from __future__ import annotations

from datetime import UTC, datetime
from textwrap import wrap


def _pdf_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("₹", "INR ")
    )


def _fmt_inr(value: float | None) -> str:
    if value is None:
        return "Not available"
    return f"INR {value:,.2f}"


def build_settlement_advice_pdf(
    *,
    claim_number: str,
    policy_number: str,
    insurer_name: str | None,
    vehicle_label: str,
    vehicle_registration: str,
    coverage_type: str,
    zero_depreciation: bool,
    reported_amount: float | None,
    approved_amount: float | None,
    parts_depreciation: float | None,
    excluded_consumables: float | None = None,
    coverage_limit: float | None,
    deductible: float | None,
    recommended_payout: float | None,
    rule_version: str | None,
    settlement_notes: str | None,
    cited_clause_labels: list[str] | None = None,
    generated_at: datetime | None = None,
) -> bytes:
    """Build a crisp, searchable single-page Settlement Calculation Advice PDF."""
    issued = (generated_at or datetime.now(UTC)).strftime("%d %b %Y %H:%M UTC")
    cmds: list[str] = []

    # Top emerald header banner
    cmds.append("0.075 0.176 0.169 rg")
    cmds.append("0 712 612 80 re f")

    # Header text in white / warm gold
    cmds.append("BT")
    cmds.append("0.839 0.663 0.345 rg")
    cmds.append("/F2 9 Tf")
    cmds.append("1 0 0 1 48 762 Tm")
    cmds.append("(CLAIMWISE MOTOR CLAIMS PLATFORM) Tj")
    cmds.append("1 1 1 rg")
    cmds.append("/F2 17 Tf")
    cmds.append("1 0 0 1 48 738 Tm")
    cmds.append("(Settlement Calculation Advice) Tj")
    cmds.append("/F1 9 Tf")
    cmds.append("1 0 0 1 420 740 Tm")
    cmds.append(f"(Issued: {_pdf_escape(issued)}) Tj")
    cmds.append("ET")

    y = 682
    cmds.append("0.10 0.18 0.16 rg")

    def add_line(text: str, *, size: int = 10, bold: bool = False, x: int = 48) -> None:
        nonlocal y
        font = "/F2" if bold else "/F1"
        cmds.append("BT")
        cmds.append(f"{font} {size} Tf")
        cmds.append(f"1 0 0 1 {x} {y} Tm")
        cmds.append(f"({_pdf_escape(text)}) Tj")
        cmds.append("ET")
        y -= size + 6

    def add_row(label: str, value: str, *, bold: bool = False) -> None:
        nonlocal y
        font = "/F2" if bold else "/F1"
        cmds.append("BT")
        cmds.append(f"{font} 10 Tf")
        cmds.append(f"1 0 0 1 56 {y} Tm")
        cmds.append(f"({_pdf_escape(label)}) Tj")
        cmds.append(f"1 0 0 1 390 {y} Tm")
        cmds.append(f"({_pdf_escape(value)}) Tj")
        cmds.append("ET")
        y -= 17

    def add_rule() -> None:
        nonlocal y
        cmds.append("0.84 0.88 0.86 RG 0.8 w")
        cmds.append(f"48 {y + 4} m 564 {y + 4} l S")
        y -= 10

    add_line("POLICY & VEHICLE SUMMARY", size=9, bold=True)
    add_row("Claim Reference", claim_number, bold=True)
    add_row("Policy Number", policy_number)
    if insurer_name:
        add_row("Issuing Insurer", insurer_name)
    add_row("Insured Vehicle", f"{vehicle_label} ({vehicle_registration})")
    add_row(
        "Coverage & Depreciation",
        f"{coverage_type.replace('_', ' ').title()} | "
        f"Zero-Dep: {'Included' if zero_depreciation else 'Standard IMT'}",
    )
    add_rule()

    add_line("SETTLEMENT WATERFALL CALCULATION", size=9, bold=True)
    add_row("Garage Estimate Billed", _fmt_inr(reported_amount))
    if zero_depreciation:
        add_row("Parts Material Depreciation", "INR 0.00 (Zero-Dep Waiver)")
    elif parts_depreciation is not None:
        add_row("Less Parts Depreciation", f"-{_fmt_inr(parts_depreciation)}")
    if excluded_consumables is not None and excluded_consumables > 0:
        add_row("Less Excluded Consumables", f"-{_fmt_inr(excluded_consumables)}")
    add_row("Approved Repair Basis", _fmt_inr(approved_amount))
    add_row("Policy Coverage Limit", _fmt_inr(coverage_limit))
    add_row("Less Compulsory Deductible", f"-{_fmt_inr(deductible)}")
    add_rule()

    # Highlight net payout box
    cmds.append("0.91 0.96 0.93 rg")
    cmds.append(f"48 {y - 14} 516 28 re f")
    cmds.append("0.075 0.369 0.294 rg")
    cmds.append("BT")
    cmds.append("/F2 12 Tf")
    cmds.append(f"1 0 0 1 56 {y - 4} Tm")
    cmds.append("(NET RECOMMENDED PAYOUT) Tj")
    cmds.append(f"1 0 0 1 390 {y - 4} Tm")
    cmds.append(f"({_pdf_escape(_fmt_inr(recommended_payout))}) Tj")
    cmds.append("ET")
    y -= 34

    cmds.append("0.10 0.18 0.16 rg")
    if settlement_notes:
        add_line("CALCULATION BASIS & NOTES", size=9, bold=True)
        for wrapped in wrap(settlement_notes, width=88)[:5]:
            add_line(wrapped, size=9, bold=False)
        y -= 4

    if cited_clause_labels:
        add_line("APPLICABLE POLICY & IMT WORDING REFERENCES", size=9, bold=True)
        for item in cited_clause_labels[:4]:
            for wrapped in wrap(f"- {item}", width=88)[:2]:
                add_line(wrapped, size=9, bold=False)
        y -= 4

    add_rule()
    add_line(
        f"Settlement Rule Engine: {rule_version or 'settlement-v2'}  |  "
        "System-generated calculation advice.",
        size=8,
        bold=False,
    )

    content_bytes = "\n".join(cmds).encode("latin-1", errors="replace")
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

    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    )
    pdf.extend(trailer.encode("ascii"))
    return bytes(pdf)
