from dataclasses import dataclass
from typing import Protocol

from app.workflow.state import (
    ClaimHistoryResult,
    ClaimState,
    DamageResult,
    EstimateExtractionResult,
    EstimateValidationResult,
    FraudAnalysisResult,
    IntakeResult,
    InvestigationResult,
    MarketEstimateResult,
    PolicyResult,
)


class AgentExecutionError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class ClaimAgentAdapter(Protocol):
    async def claim_intake(self, state: ClaimState) -> IntakeResult: ...

    async def policy_verification(self, state: ClaimState) -> PolicyResult: ...

    async def damage_assessment(self, state: ClaimState) -> DamageResult: ...

    async def estimate_extraction(self, state: ClaimState) -> EstimateExtractionResult: ...

    async def estimate_market_repair_cost(self, state: ClaimState) -> MarketEstimateResult: ...

    async def claim_history(self, state: ClaimState) -> ClaimHistoryResult: ...

    async def summarize_estimate_validation(
        self, state: ClaimState
    ) -> EstimateValidationResult: ...

    async def fraud_analysis(self, state: ClaimState) -> FraudAnalysisResult: ...


class ClaimIntakeAdapter(Protocol):
    model: str

    async def claim_intake(self, state: ClaimState) -> IntakeResult: ...

    async def aclose(self) -> None: ...


class DamageAssessmentAdapter(Protocol):
    model: str

    async def damage_assessment(self, state: ClaimState) -> DamageResult: ...

    async def aclose(self) -> None: ...


class PolicyInterpretationAdapter(Protocol):
    model: str

    async def policy_verification(self, state: ClaimState) -> PolicyResult: ...

    async def aclose(self) -> None: ...


class ClaimHistoryAdapter(Protocol):
    async def claim_history(self, state: ClaimState) -> ClaimHistoryResult: ...


class EstimateValidationAdapter(Protocol):
    model: str

    async def summarize_estimate_validation(
        self, state: ClaimState
    ) -> EstimateValidationResult: ...

    async def aclose(self) -> None: ...


class EstimateExtractionAdapter(Protocol):
    model: str
    prompt_version: str

    async def estimate_extraction(self, state: ClaimState) -> EstimateExtractionResult: ...

    async def aclose(self) -> None: ...


class MarketRepairEstimatorAdapter(Protocol):
    model: str
    prompt_version: str

    async def estimate_market_repair_cost(self, state: ClaimState) -> MarketEstimateResult: ...

    async def aclose(self) -> None: ...


class FraudAnalysisAdapter(Protocol):
    model: str

    async def fraud_analysis(self, state: ClaimState) -> FraudAnalysisResult: ...

    async def aclose(self) -> None: ...


class InvestigatorAdapter(Protocol):
    model: str

    async def investigate_anomalies(self, state: ClaimState) -> InvestigationResult: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True)
class MockClaimAgents:
    prior_claim_count: int = 0
    policy_behavior_flags: tuple[str, ...] = ()
    image_confidence: float = 0.9
    anomaly_indicators: tuple[str, ...] = ()
    claim_intake_adapter: ClaimIntakeAdapter | None = None
    damage_assessment_adapter: DamageAssessmentAdapter | None = None
    policy_interpretation_adapter: PolicyInterpretationAdapter | None = None
    estimate_extraction_adapter: EstimateExtractionAdapter | None = None
    market_repair_estimator_adapter: MarketRepairEstimatorAdapter | None = None
    claim_history_adapter: ClaimHistoryAdapter | None = None
    estimate_validation_adapter: EstimateValidationAdapter | None = None
    fraud_analysis_adapter: FraudAnalysisAdapter | None = None
    investigator_adapter: InvestigatorAdapter | None = None

    def __post_init__(self) -> None:
        if self.prior_claim_count < 0:
            raise ValueError("Prior claim count cannot be negative.")
        if not 0 <= self.image_confidence <= 1:
            raise ValueError("Image confidence must be between zero and one.")

    async def claim_intake(self, state: ClaimState) -> IntakeResult:
        if self.claim_intake_adapter is not None:
            return await self.claim_intake_adapter.claim_intake(state)
        return {
            "status": "succeeded",
            "accident_type": "collision",
            "normalized_description": " ".join(state["description"].split()),
        }

    async def aclose(self) -> None:
        if self.claim_intake_adapter is not None:
            await self.claim_intake_adapter.aclose()
        if self.damage_assessment_adapter is not None:
            await self.damage_assessment_adapter.aclose()
        if self.policy_interpretation_adapter is not None:
            await self.policy_interpretation_adapter.aclose()
        if self.estimate_extraction_adapter is not None:
            await self.estimate_extraction_adapter.aclose()
        if self.market_repair_estimator_adapter is not None:
            await self.market_repair_estimator_adapter.aclose()
        if self.estimate_validation_adapter is not None:
            await self.estimate_validation_adapter.aclose()
        if self.fraud_analysis_adapter is not None:
            await self.fraud_analysis_adapter.aclose()
        if self.investigator_adapter is not None:
            await self.investigator_adapter.aclose()

    async def policy_verification(self, state: ClaimState) -> PolicyResult:
        if self.policy_interpretation_adapter is not None:
            return await self.policy_interpretation_adapter.policy_verification(state)
        return {
            "status": "succeeded",
            "eligible": True,
            "coverage_type": "comprehensive",
            "coverage_limit": 500_000.0,
            "deductible": 1_000.0,
            "behavior_flags": list(self.policy_behavior_flags),
            "zero_depreciation": False,
            "coverage_summary": "Mock comprehensive coverage is active for this demo.",
        }

    async def damage_assessment(self, state: ClaimState) -> DamageResult:
        if self.damage_assessment_adapter is not None:
            return await self.damage_assessment_adapter.damage_assessment(state)
        description = state["description"].lower()
        known_parts = ("bumper", "headlight", "door")
        damaged_parts = [part for part in known_parts if part in description]
        return {
            "status": "succeeded",
            "damaged_parts": damaged_parts or ["unknown"],
            "severity": "moderate" if damaged_parts else "unknown",
            "confidence": (
                self.image_confidence if damaged_parts else min(self.image_confidence, 0.5)
            ),
        }

    async def estimate_extraction(self, state: ClaimState) -> EstimateExtractionResult:
        if self.estimate_extraction_adapter is not None:
            return await self.estimate_extraction_adapter.estimate_extraction(state)
        if state["reported_repair_amount"] is None:
            raise AgentExecutionError(
                "reported_estimate_amount_missing",
                "A reported demo estimate amount is required for estimate comparison.",
            )
        estimate = next(
            (item for item in state["evidence_refs"] if item["kind"] == "garage_estimate"),
            None,
        )
        return {
            "status": "succeeded",
            "reported_amount": state["reported_repair_amount"],
            "manual_reported_amount": state["reported_repair_amount"],
            "currency": "INR",
            "source_evidence_id": estimate["evidence_id"] if estimate else 0,
            "extraction_method": "manual_demo_input",
            "confidence": 1.0,
            "line_items": [],
        }

    async def claim_history(self, state: ClaimState) -> ClaimHistoryResult:
        if self.claim_history_adapter is not None:
            return await self.claim_history_adapter.claim_history(state)
        return {
            "status": "succeeded",
            "prior_claim_count": self.prior_claim_count,
        }

    async def estimate_market_repair_cost(self, state: ClaimState) -> MarketEstimateResult:
        if self.market_repair_estimator_adapter is not None:
            return await self.market_repair_estimator_adapter.estimate_market_repair_cost(state)
        raise AgentExecutionError(
            "market_estimator_unconfigured",
            "Market repair-cost research is not configured.",
        )

    async def summarize_estimate_validation(self, state: ClaimState) -> EstimateValidationResult:
        if self.estimate_validation_adapter is not None:
            return await self.estimate_validation_adapter.summarize_estimate_validation(state)
        estimate = state.get("estimate_validation")
        if estimate is None or estimate["status"] != "succeeded":
            return {
                "status": "failed",
                "error": "Deterministic estimate results are unavailable.",
            }
        if estimate.get("comparison_status") == "incomplete":
            return {
                "status": "succeeded",
                "summary": estimate.get("comparison_note")
                or "Estimate comparison is incomplete and requires human review.",
            }
        return {
            "status": "succeeded",
            "summary": (
                f"Demo reference cost is INR {estimate['expected_amount']:.2f}; "
                f"reported amount is INR {estimate['reported_amount']:.2f}."
            ),
        }

    async def fraud_analysis(self, state: ClaimState) -> FraudAnalysisResult:
        if self.fraud_analysis_adapter is not None:
            return await self.fraud_analysis_adapter.fraud_analysis(state)
        return {
            "status": "succeeded",
            "anomaly_indicators": list(self.anomaly_indicators),
        }

    async def investigate_anomalies(self, state: ClaimState) -> InvestigationResult:
        if self.investigator_adapter is not None:
            return await self.investigator_adapter.investigate_anomalies(state)
        signals = (state.get("fraud_result") or {}).get("evidence_risk_signals") or []
        return {
            "status": "succeeded",
            "triggered_by": list(signals),
            "executive_brief": (
                "Anomalous claim signals detected; review highlighted "
                "discrepancies before approval."
            ),
            "key_findings": [f"Active signal: {s.replace('_', ' ')}." for s in signals[:5]],
            "recommended_actions": [
                "Inspect supporting evidence and policy alignment before finalizing decision."
            ],
            "tool_trace": [],
        }
