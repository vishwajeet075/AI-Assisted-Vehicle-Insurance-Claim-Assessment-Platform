import asyncio

from evals.run_eval import run_golden_evals


def test_golden_genai_evaluation_suite() -> None:
    report = asyncio.run(run_golden_evals())
    assert report["total_cases"] == 8
    assert report["passed_cases"] == 8, report["results"]
    assert report["case_pass_rate_pct"] == 100.0
    assert report["assertion_pass_rate_pct"] == 100.0
