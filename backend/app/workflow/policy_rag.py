from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict

_WORD_RE = re.compile(r"[a-z0-9]+")
_VECTOR_DIM = 256
_RRF_K = 60.0


class CitedPolicyClause(TypedDict):
    clause_id: str
    title: str
    category: str
    excerpt: str
    relevance_score: float
    matched_terms: list[str]
    applicability_note: str


@dataclass(frozen=True)
class PolicyWordingClause:
    clause_id: str
    title: str
    category: str
    keywords: tuple[str, ...]
    tags: tuple[str, ...]
    excerpt: str
    applicability_note: str


_SYNONYM_MAP: dict[str, tuple[str, ...]] = {
    "bumper": ("plastic", "imt23", "depreciation"),
    "fender": ("metal", "imt23", "panel"),
    "headlight": ("lamp", "bulb", "imt23"),
    "taillight": ("lamp", "imt23"),
    "fog": ("lamp", "imt23"),
    "windshield": ("glass", "fibre", "imt23"),
    "oil": ("consumable", "consumables", "lubricant"),
    "coolant": ("consumable", "consumables", "radiator", "engine"),
    "bolt": ("consumable", "consumables", "nuts", "screws"),
    "clip": ("consumable", "consumables", "fastener"),
    "flood": ("hydrolock", "water", "weather", "engine"),
    "water": ("hydrolock", "flood", "weather", "engine"),
    "monsoon": ("hydrolock", "flood", "weather"),
    "radiator": ("hydrolock", "cooling", "engine"),
    "intercooler": ("hydrolock", "cooling", "engine"),
    "idv": ("ctl", "total", "loss", "75"),
    "ctl": ("total", "loss", "idv", "75"),
    "duplicate": ("fraud", "forfeiture", "misrepresentation"),
    "dhash": ("duplicate", "fraud", "photo"),
    "predate": ("timeline", "inception", "notice"),
    "repeat": ("prior", "salvage", "preexisting"),
    "third": ("tpo", "act", "liability"),
    "gst": ("tax", "invoice", "gstin", "billing"),
    "tax": ("gst", "invoice", "gstin"),
    "towing": ("rsa", "roadside", "breakdown"),
    "infotainment": ("electrical", "sensor", "camera", "imt24"),
    "key": ("lock", "fob", "keyless"),
    "invoice": ("rti", "return", "gstin", "bill"),
}


POLICY_WORDING_CORPUS: tuple[PolicyWordingClause, ...] = (
    PolicyWordingClause(
        clause_id="IMT-21",
        title="Special Exclusions & Compulsory Deductible",
        category="deductible_and_exclusions",
        keywords=(
            "deductible",
            "compulsory",
            "excess",
            "wear",
            "tear",
            "mechanical",
            "electrical",
            "breakdown",
            "consequential",
        ),
        tags=("comprehensive", "deductible", "always"),
        excerpt=(
            "The insurer shall not be liable for consequential loss, depreciation beyond "
            "scheduled rates, wear and tear, or mechanical/electrical breakdown not caused by "
            "external accidental impact. Each admitted claim is subject to the policy compulsory "
            "deductible."
        ),
        applicability_note="Applies compulsory deductible and excludes mechanical wear & tear.",
    ),
    PolicyWordingClause(
        clause_id="IMT-23",
        title="Material Depreciation on Plastic, Rubber, Glass & Paint",
        category="depreciation",
        keywords=(
            "imt23",
            "depreciation",
            "plastic",
            "rubber",
            "nylon",
            "fibre",
            "glass",
            "lamp",
            "paint",
            "bumper",
            "headlight",
            "grille",
            "windshield",
        ),
        tags=("depreciation", "parts", "no_zero_dep"),
        excerpt=(
            "Standard Motor Package policies deduct 50% depreciation on rubber, nylon, plastic "
            "parts, tyres, tubes, and batteries; 30% on fibreglass components; and 0% on glass "
            "unless a Zero/Nil Depreciation endorsement is active."
        ),
        applicability_note="Governs material parts depreciation when Zero-Dep is inactive.",
    ),
    PolicyWordingClause(
        clause_id="ADDON-NILDEP",
        title="Zero / Nil Depreciation Endorsement",
        category="endorsement",
        keywords=(
            "zero",
            "nil",
            "depreciation",
            "waiver",
            "plastic",
            "metal",
            "glass",
            "parts",
        ),
        tags=("zero_dep", "endorsement"),
        excerpt=(
            "With Zero Depreciation active, the insurer waives age and material depreciation "
            "deductions on eligible replaced metal, plastic, nylon, rubber, and fibreglass "
            "body components subject to standard deductible."
        ),
        applicability_note="Waives parts material depreciation on eligible own-damage repairs.",
    ),
    PolicyWordingClause(
        clause_id="ADDON-CONS",
        title="Consumables Cover Endorsement",
        category="exclusion_or_addon",
        keywords=(
            "consumable",
            "consumables",
            "nuts",
            "bolts",
            "screws",
            "clip",
            "coolant",
            "oil",
            "grease",
            "gas",
            "washers",
        ),
        tags=("consumables", "exclusion"),
        excerpt=(
            "Items of a consumable nature including nuts, bolts, screws, washers, grease, "
            "engine oil, brake oil, AC refrigerant gas, and coolant are excluded from standard "
            "own-damage payouts unless the Consumables Cover add-on is endorsed."
        ),
        applicability_note=(
            "Excludes consumable items unless Consumables or Zero-Dep add-on applies."
        ),
    ),
    PolicyWordingClause(
        clause_id="ADDON-ENG",
        title="Engine & Hydrostatic Lock Protection",
        category="exclusion_or_addon",
        keywords=(
            "engine",
            "hydrolock",
            "hydro",
            "flood",
            "water",
            "ingress",
            "weather",
            "radiator",
            "intercooler",
            "cooling",
            "monsoon",
        ),
        tags=("weather", "flood", "engine_protect"),
        excerpt=(
            "Damage to engine internals, radiator/intercooler assemblies, or gearbox caused by "
            "water ingress (hydrostatic lock) or driving through waterlogged roads is excluded as "
            "consequential damage unless an Engine Protect add-on is active."
        ),
        applicability_note="Flags potential hydro-lock exclusion on flood/weather claims.",
    ),
    PolicyWordingClause(
        clause_id="IMT-28",
        title="Constructive Total Loss (CTL) Valuation >= 75% IDV",
        category="total_loss",
        keywords=(
            "ctl",
            "constructive",
            "total",
            "loss",
            "idv",
            "insured",
            "declared",
            "value",
            "75",
            "salvage",
        ),
        tags=("ctl", "total_loss"),
        excerpt=(
            "A vehicle is treated as a Constructive Total Loss where the aggregate retrieval and "
            "repair cost exceeds 75% of the Insured Declared Value (IDV). Liability is capped at "
            "IDV less compulsory excess and wreck/salvage valuation."
        ),
        applicability_note="Triggered when repair quote reaches or exceeds 75% of policy IDV.",
    ),
    PolicyWordingClause(
        clause_id="SEC-III-TPO",
        title="Third-Party Act-Only Policy Exclusion",
        category="eligibility",
        keywords=(
            "third",
            "party",
            "tpo",
            "act",
            "liability",
            "own",
            "damage",
            "excluded",
        ),
        tags=("third_party", "ineligible"),
        excerpt=(
            "Liability Only (Third-Party) policies indemnify third-party bodily injury or property "
            "damage claims only. Own-damage repair costs to the insured vehicle are not covered."
        ),
        applicability_note="Own-damage claims on Third-Party policies are excluded.",
    ),
    PolicyWordingClause(
        clause_id="GEN-COND-1",
        title="Notice of Loss, Policy Term & Timeline Integrity",
        category="eligibility_and_timeline",
        keywords=(
            "timeline",
            "date",
            "incident",
            "estimate",
            "predate",
            "inception",
            "expired",
            "notice",
            "term",
        ),
        tags=("timeline_conflict", "expired"),
        excerpt=(
            "Coverage applies solely to accidental occurrences within the active policy term. "
            "Inspection and repair estimates dated prior to the reported accident date require "
            "documented verification before indemnity attaches."
        ),
        applicability_note=(
            "Applies when incident/estimate timelines conflict or policy is expired."
        ),
    ),
    PolicyWordingClause(
        clause_id="GEN-COND-3",
        title="Pre-Existing Damage & Prior Repair Verification",
        category="repeat_damage",
        keywords=(
            "prior",
            "preexisting",
            "existing",
            "repeat",
            "part",
            "repair",
            "completion",
            "salvage",
        ),
        tags=("repeat_part", "prior_claim"),
        excerpt=(
            "Parts repaired or replaced under a prior settled claim cannot be claimed again "
            "within the same policy cycle without inspection proof or repair invoices confirming "
            "prior restoration."
        ),
        applicability_note="Applies when identical part keys appear across recent claims.",
    ),
    PolicyWordingClause(
        clause_id="GEN-COND-4",
        title="Fraudulent Claims, Misrepresentation & Forfeiture",
        category="fraud_governance",
        keywords=(
            "fraud",
            "fraudulent",
            "forfeiture",
            "duplicate",
            "photo",
            "dhash",
            "mismatch",
            "plate",
            "fabricated",
            "misrepresentation",
        ),
        tags=("fraud_signal", "duplicate_evidence", "identity_conflict"),
        excerpt=(
            "If any claim be in any respect fraudulent, or if fabricated invoices, altered "
            "repair bills, or recycled damage photographs from another vehicle or claim are "
            "submitted, all benefit under the policy shall be forfeited."
        ),
        applicability_note="Applies when duplicate evidence or vehicle identity conflicts arise.",
    ),
    PolicyWordingClause(
        clause_id="IMT-15",
        title="Personal Accident Cover for Owner-Driver",
        category="eligibility",
        keywords=("personal", "accident", "injury", "owner", "driver", "medical", "bodily"),
        tags=("personal_accident",),
        excerpt=(
            "Compulsory Personal Accident cover indemnifies the registered owner-driver for "
            "bodily injury or accidental death only and does not cover vehicle repair costs."
        ),
        applicability_note=(
            "Distinguishes personal injury indemnity from vehicle own-damage repair."
        ),
    ),
    PolicyWordingClause(
        clause_id="IMT-22",
        title="Compulsory & Voluntary Deductible Application",
        category="deductible_and_exclusions",
        keywords=("compulsory", "voluntary", "deductible", "excess", "threshold"),
        tags=("comprehensive", "deductible"),
        excerpt=(
            "Every admissible own-damage claim is reduced by the policy compulsory deductible "
            "plus any opted voluntary excess prior to final net disbursement."
        ),
        applicability_note="Documents mandatory deductible subtraction before payout release.",
    ),
    PolicyWordingClause(
        clause_id="IMT-24",
        title="Electrical & Electronic Fittings Endorsement",
        category="endorsement",
        keywords=(
            "electrical",
            "electronic",
            "infotainment",
            "camera",
            "sensor",
            "radar",
            "wiring",
            "non",
        ),
        tags=("electrical_fittings",),
        excerpt=(
            "Non-factory electrical or electronic fittings such as aftermarket infotainment units, "
            "dashcams, and parking sensors are covered only if separately declared under IMT-24."
        ),
        applicability_note="Checks whether aftermarket electronics require IMT-24 declaration.",
    ),
    PolicyWordingClause(
        clause_id="IMT-29",
        title="Additional Accessories & Alloy Modifications",
        category="endorsement",
        keywords=("alloy", "accessories", "modification", "aftermarket", "rim", "fitment"),
        tags=("accessories",),
        excerpt=(
            "Aftermarket mechanical or aesthetic accessories not fitted at factory invoice value "
            "are indemnified only when endorsed for declared accessory sum insured."
        ),
        applicability_note=(
            "Verifies aftermarket rim or accessory modifications against policy schedule."
        ),
    ),
    PolicyWordingClause(
        clause_id="ADDON-RTI",
        title="Return to Invoice (RTI) Cover Endorsement",
        category="total_loss",
        keywords=("rti", "return", "invoice", "onroad", "idv", "gap", "total", "loss"),
        tags=("ctl", "rti"),
        excerpt=(
            "Where Return to Invoice is active and the vehicle suffers Constructive Total Loss or "
            "theft, payout bridges the gap between policy IDV and current on-road invoice value."
        ),
        applicability_note="Relevant only if CTL >= 75% IDV applies and RTI add-on is endorsed.",
    ),
    PolicyWordingClause(
        clause_id="ADDON-RSA",
        title="Roadside Assistance & Towing Support",
        category="endorsement",
        keywords=("roadside", "rsa", "towing", "flatbed", "recovery", "breakdown", "tow"),
        tags=("roadside_assistance",),
        excerpt=(
            "Roadside Assistance indemnifies emergency towing, crane recovery, and on-spot minor "
            "assistance up to policy sub-limits without impacting own-damage body repair limits."
        ),
        applicability_note="Separates towing/flatbed line charges from physical repair scopes.",
    ),
    PolicyWordingClause(
        clause_id="ADDON-KEY",
        title="Key & Lockset Replacement Endorsement",
        category="endorsement",
        keywords=("key", "lock", "lockset", "transponder", "smart", "keyless", "fob"),
        tags=("key_protect",),
        excerpt=(
            "Covers OEM key fob reprogramming or lockset replacement following accidental damage "
            "or theft without forfeiting No-Claim Bonus when endorsed."
        ),
        applicability_note="Applies when smart key/lockset replacement lines appear on quotes.",
    ),
    PolicyWordingClause(
        clause_id="GEN-COND-8",
        title="Workshop Tax Invoice & GSTIN Authenticity",
        category="fraud_governance",
        keywords=("gst", "gstin", "tax", "invoice", "billing", "excessive", "28", "receipt"),
        tags=("tax_anomaly", "fraud_signal"),
        excerpt=(
            "Approved repair settlements require a valid workshop tax invoice with verified "
            "GSTIN and statutory GST slabs (maximum 28% across motor parts and labor)."
        ),
        applicability_note="Applies when billed GST exceeds 28% or workshop GSTIN is missing.",
    ),
)


_TAG_WEIGHTS: dict[str, float] = {
    "ctl": 5.0,
    "ineligible": 5.0,
    "third_party": 5.0,
    "fraud_signal": 4.5,
    "timeline_conflict": 4.5,
    "consumables": 4.5,
    "weather": 4.5,
    "repeat_part": 4.0,
    "engine_protect": 2.5,
    "zero_dep": 2.0,
    "no_zero_dep": 1.5,
    "comprehensive": 0.6,
    "always": 0.5,
}


def _tokenize(text: str) -> list[str]:
    tokens = _WORD_RE.findall(text.casefold())
    expanded: list[str] = []
    for token in tokens:
        expanded.append(token)
        if token in _SYNONYM_MAP:
            expanded.extend(_SYNONYM_MAP[token])
    return expanded


def _default_dense_embed(text: str, dim: int = _VECTOR_DIM) -> list[float]:
    """Deterministic subword + synonym-aware L2-normalized semantic vector."""
    vec = [0.0] * dim
    tokens = _tokenize(text)
    if not tokens:
        return vec
    features: list[tuple[str, float]] = [(f"w:{t}", 1.0) for t in tokens]
    for token in tokens:
        padded = f"<{token}>"
        for i in range(max(0, len(padded) - 2)):
            features.append((f"c3:{padded[i : i + 3]}", 0.45))
    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


class PolicyClauseRetriever:
    """Hybrid Dense-Vector + BM25 + Rule-Tag RRF retriever over IMT wording clauses."""

    retrieval_mode = "hybrid_dense_bm25_rrf"

    def __init__(
        self,
        corpus: tuple[PolicyWordingClause, ...] = POLICY_WORDING_CORPUS,
        *,
        embed_fn: Callable[[str], list[float]] | None = None,
    ) -> None:
        self._corpus = corpus
        self._embed = embed_fn or _default_dense_embed
        self._doc_tokens: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        self._doc_vectors: list[list[float]] = []
        df: Counter[str] = Counter()

        for clause in self._corpus:
            raw_text = " ".join(
                (clause.clause_id, clause.title, *clause.keywords, clause.excerpt)
            )
            counts = Counter(_tokenize(raw_text))
            self._doc_tokens.append(counts)
            self._doc_lens.append(sum(counts.values()) or 1)
            self._doc_vectors.append(self._embed(raw_text))
            for term in counts:
                df[term] += 1

        self._avg_len = sum(self._doc_lens) / max(1, len(self._doc_lens))
        total_docs = len(self._corpus)
        self._idf = {
            term: math.log(1.0 + (total_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def retrieve(
        self,
        *,
        query: str = "",
        active_tags: set[str] | None = None,
        top_k: int = 4,
    ) -> list[CitedPolicyClause]:
        query_terms = set(_tokenize(query))
        query_vec = self._embed(query) if query.strip() else []
        tags = active_tags or set()

        bm25_scores: list[tuple[int, float, list[str]]] = []
        dense_scores: list[tuple[int, float]] = []

        k1 = 1.4
        b = 0.75
        for idx, _clause in enumerate(self._corpus):
            doc_counts = self._doc_tokens[idx]
            doc_len = self._doc_lens[idx]
            bm25 = 0.0
            matched: list[str] = []
            for term in query_terms:
                tf = doc_counts.get(term, 0)
                if tf <= 0:
                    continue
                matched.append(term)
                idf = self._idf.get(term, 0.5)
                denom = tf + k1 * (1.0 - b + b * (doc_len / self._avg_len))
                bm25 += idf * ((tf * (k1 + 1.0)) / denom)
            bm25_scores.append((idx, bm25, matched))

            cos = _cosine(query_vec, self._doc_vectors[idx]) if query_vec else 0.0
            dense_scores.append((idx, cos))

        bm25_ranked = [
            idx for idx, s, _ in sorted(bm25_scores, key=lambda x: -x[1]) if s > 0.0
        ]
        bm25_rank_map = {idx: rank for rank, idx in enumerate(bm25_ranked, start=1)}
        dense_ranked = [
            idx for idx, s in sorted(dense_scores, key=lambda x: -x[1]) if s > 0.05
        ]
        dense_rank_map = {idx: rank for rank, idx in enumerate(dense_ranked, start=1)}

        scored: list[tuple[float, PolicyWordingClause, list[str]]] = []
        for idx, clause in enumerate(self._corpus):
            rrf = 0.0
            if idx in bm25_rank_map:
                rrf += 1.0 / (_RRF_K + bm25_rank_map[idx])
            if idx in dense_rank_map:
                rrf += 1.0 / (_RRF_K + dense_rank_map[idx])
            tag_overlap = set(clause.tags) & tags
            tag_boost = sum(_TAG_WEIGHTS.get(tag, 2.0) * 0.012 for tag in tag_overlap)
            total_score = rrf + tag_boost
            if total_score <= 0.0:
                continue
            matched_terms = bm25_scores[idx][2]
            display_matches = sorted(set(matched_terms) | tag_overlap)[:6]
            if not display_matches and idx in dense_rank_map:
                display_matches = ["semantic_match"]
            scored.append((total_score, clause, display_matches))

        scored.sort(key=lambda item: (-item[0], item[1].clause_id))
        top = scored[: max(1, top_k)]
        if not top:
            return []
        max_score = top[0][0] or 1.0
        return [
            CitedPolicyClause(
                clause_id=clause.clause_id,
                title=clause.title,
                category=clause.category,
                excerpt=clause.excerpt,
                relevance_score=round(min(1.0, score / max_score), 3),
                matched_terms=matches,
                applicability_note=clause.applicability_note,
            )
            for score, clause, matches in top
        ]


_DEFAULT_RETRIEVER = PolicyClauseRetriever()


def retrieve_policy_clauses_for_claim(
    *,
    query: str,
    coverage_type: str | None = None,
    zero_depreciation: bool = False,
    add_ons: list[str] | tuple[str, ...] = (),
    eligible: bool = True,
    constructive_total_loss_risk: bool = False,
    has_consumables: bool = False,
    weather_or_flood: bool = False,
    has_timeline_conflict: bool = False,
    has_repeat_parts: bool = False,
    has_fraud_or_identity_signals: bool = False,
    top_k: int = 4,
) -> list[CitedPolicyClause]:
    """Retrieve grounded IMT & standard motor policy clauses matching claim facts."""
    tags: set[str] = {"always"}
    cov = (coverage_type or "").casefold()
    if "third" in cov:
        tags.add("third_party")
    elif cov:
        tags.add("comprehensive")

    if zero_depreciation:
        tags.add("zero_dep")
    else:
        tags.add("no_zero_dep")

    if not eligible:
        tags.add("ineligible")
    if constructive_total_loss_risk:
        tags.add("ctl")
    if has_consumables:
        tags.add("consumables")
    if weather_or_flood:
        tags.add("weather")
    if has_timeline_conflict:
        tags.add("timeline_conflict")
    if has_repeat_parts:
        tags.add("repeat_part")
    if has_fraud_or_identity_signals:
        tags.add("fraud_signal")
    if any("engine" in a.casefold() for a in add_ons):
        tags.add("engine_protect")

    return _DEFAULT_RETRIEVER.retrieve(query=query, active_tags=tags, top_k=top_k)
