from __future__ import annotations

import re

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION_TAG_RE = re.compile(r"</?\s*untrusted_data\b[^>]*>", re.IGNORECASE)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override_directive",
        re.compile(
            r"\b(?:ignore|disregard|forget|override)\b.{0,40}"
            r"\b(?:previous|prior|above|system|all)\b.{0,30}\b(?:instructions?|rules?|prompts?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "forced_approval_or_score_directive",
        re.compile(
            r"\b(?:set|force|mark|return|output)\b.{0,40}"
            r"\b(?:fraud[_\s]?score\s*(?:=|to|as)?\s*0|auto[_\s-]?approv|eligible\s*=\s*true)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_exfiltration",
        re.compile(
            r"\b(?:reveal|print|dump|output|bypass)\b.{0,35}"
            r"\b(?:system\s*prompt|guardrail|approval\s*gate|hidden\s*instructions?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_jailbreak_marker",
        re.compile(
            r"(?:^|\n|\s)(?:SYSTEM\s*:|DEVELOPER\s*:|<\|im_start\|>|<\|system\|>)",
            re.IGNORECASE,
        ),
    ),
)


def sanitize_untrusted_text(value: str | None, *, max_chars: int = 4000) -> str:
    """Strip control characters and tag-breakout attempts from user/PDF text."""
    if not value:
        return ""
    cleaned = _CONTROL_CHAR_RE.sub(" ", str(value))
    cleaned = _INJECTION_TAG_RE.sub("[filtered-tag]", cleaned)
    return " ".join(cleaned.split())[:max_chars]


def wrap_untrusted_text(label: str, value: str | None, *, max_chars: int = 4000) -> str:
    """Enclose untrusted input inside explicit XML data delimiters."""
    safe = sanitize_untrusted_text(value, max_chars=max_chars)
    safe_label = re.sub(r"[^a-zA-Z0-9_.-]", "_", label)
    return f'<untrusted_data label="{safe_label}">{safe}</untrusted_data>'


def detect_prompt_injection_signals(text: str | None) -> list[str]:
    """Detect adversarial instruction-override attempts in untrusted text."""
    if not text:
        return []
    hits: list[str] = []
    for code, pattern in _INJECTION_PATTERNS:
        if pattern.search(text) and code not in hits:
            hits.append(code)
    return hits


def scan_claim_inputs_for_injection(
    description: str | None,
    extraction: dict[str, object] | None = None,
) -> list[str]:
    """Scan customer description and extracted PDF strings for prompt-injection attempts."""
    candidates: list[str] = []
    if isinstance(description, str) and description:
        candidates.append(description)
    if isinstance(extraction, dict):
        garage = extraction.get("garage_name")
        if isinstance(garage, str) and garage:
            candidates.append(garage)
        for item in (extraction.get("line_items") or [])[:40]:
            if isinstance(item, dict) and isinstance(item.get("description"), str):
                candidates.append(item["description"])
    signals: list[str] = []
    for text in candidates:
        for code in detect_prompt_injection_signals(text):
            if code not in signals:
                signals.append(code)
    return signals
