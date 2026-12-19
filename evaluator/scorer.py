"""Independent Benchmark Evaluator: computes detection rate, precision, recall, F1, false positives, and cost/defect."""

from __future__ import annotations

import statistics
import uuid
from typing import Sequence

from api_qa_agent.core.models import (
    Classification,
    DefectFinding,
    EndpointSpec,
    EvaluationScorecard,
    HttpExecutionRecord,
    RunSummary,
)
from evaluator.ground_truth import SEEDED_DEFECTS


class BenchmarkEvaluator:
    """Scores one or more completed agent runs against hidden ground truth (or clean false-positive baseline)."""

    def score_run(
        self,
        summary: RunSummary,
        findings: list[DefectFinding],
        endpoints: list[EndpointSpec],
        executions: list[HttpExecutionRecord],
        target_profile: str = "seeded",
        regression_gen_success: bool = False,
        regression_pass_rate: float = 0.0,
    ) -> EvaluationScorecard:
        confirmed = [f for f in findings if f.classification == Classification.CONFIRMED]
        suspected = [f for f in findings if f.classification == Classification.SUSPECTED]

        detected_codes: set[str] = set()
        matched_finding_ids: set[str] = set()

        if target_profile == "seeded":
            for gt in SEEDED_DEFECTS:
                matches = [f for f in confirmed if gt.matcher(f)]
                if matches:
                    detected_codes.add(gt.defect_code)
                    for m in matches:
                        matched_finding_ids.add(m.defect_id)

            seeded_total = len(SEEDED_DEFECTS)
            tp_count = len(detected_codes)
            fp_count = sum(1 for f in confirmed if f.defect_id not in matched_finding_ids)
            missed = [gt.defect_code for gt in SEEDED_DEFECTS if gt.defect_code not in detected_codes]
            detection_rate = round((tp_count / seeded_total) * 100.0, 2) if seeded_total else 0.0
            recall = round(tp_count / seeded_total, 4) if seeded_total else 0.0
            precision = round(tp_count / (tp_count + fp_count), 4) if (tp_count + fp_count) else 1.0
            f1 = round(2 * precision * recall / (precision + recall), 4) if (precision + recall) else 0.0
        else:
            # Clean API profile: any confirmed finding is a false positive
            seeded_total = 0
            tp_count = 0
            fp_count = len(confirmed)
            missed = []
            detection_rate = 0.0
            recall = 0.0
            precision = 1.0 if fp_count == 0 else 0.0
            f1 = 0.0

        # Coverage calculations
        methods_total = {e.method.upper() for e in endpoints}
        methods_tested = {ex.method.upper() for ex in executions if ex.status_code > 0}
        method_cov = round((len(methods_tested) / len(methods_total) * 100.0) if methods_total else 0.0, 1)
        scenario_ids = {ex.scenario_id for ex in executions}
        scenario_cov = round(min(100.0, len(scenario_ids) * 2.5), 1)

        cost_per_defect = (
            round(summary.estimated_cost_usd / len(confirmed), 6) if confirmed else summary.estimated_cost_usd
        )

        return EvaluationScorecard(
            eval_id=f"eval_{uuid.uuid4().hex[:10]}",
            run_ids=[summary.run_id],
            provider=summary.provider.value,
            model_name=summary.model_name or summary.provider.value,
            target_profile=target_profile,
            runs_count=1,
            confirmed_defects=len(confirmed),
            suspected_defects=len(suspected),
            seeded_total=seeded_total,
            seeded_detected=tp_count,
            detected_defect_ids=sorted(detected_codes),
            missed_defect_ids=missed,
            false_positives=fp_count,
            detection_rate=detection_rate,
            precision=precision,
            recall=recall,
            f1_score=f1,
            endpoint_coverage=summary.coverage_pct,
            method_coverage=method_cov,
            scenario_coverage=scenario_cov,
            total_requests=summary.total_requests,
            duplicate_requests=summary.duplicate_requests,
            execution_time_s=summary.duration_seconds,
            tokens_used=summary.tokens_used,
            estimated_cost_usd=summary.estimated_cost_usd,
            cost_per_confirmed_defect=cost_per_defect,
            regression_gen_success=regression_gen_success,
            regression_pass_rate=regression_pass_rate,
            consistency_std_dev=0.0,
        )

    def aggregate_repeated_runs(self, cards: Sequence[EvaluationScorecard]) -> EvaluationScorecard:
        """Aggregate repeated benchmark runs to measure mean metrics and consistency (std dev)."""
        if not cards:
            raise ValueError("Cannot aggregate empty scorecard list")
        first = cards[0]
        if len(cards) == 1:
            return first

        det_rates = [c.detection_rate for c in cards]
        std_dev = round(statistics.stdev(det_rates), 2) if len(det_rates) > 1 else 0.0

        return EvaluationScorecard(
            eval_id=f"eval_agg_{uuid.uuid4().hex[:8]}",
            run_ids=[rid for c in cards for rid in c.run_ids],
            provider=first.provider,
            model_name=first.model_name,
            target_profile=first.target_profile,
            runs_count=len(cards),
            confirmed_defects=round(statistics.mean(c.confirmed_defects for c in cards)),
            suspected_defects=round(statistics.mean(c.suspected_defects for c in cards)),
            seeded_total=first.seeded_total,
            seeded_detected=round(statistics.mean(c.seeded_detected for c in cards)),
            detected_defect_ids=sorted(set().union(*(c.detected_defect_ids for c in cards))),
            missed_defect_ids=sorted(set(first.missed_defect_ids).intersection(*(c.missed_defect_ids for c in cards))),
            false_positives=round(statistics.mean(c.false_positives for c in cards)),
            detection_rate=round(statistics.mean(det_rates), 2),
            precision=round(statistics.mean(c.precision for c in cards), 4),
            recall=round(statistics.mean(c.recall for c in cards), 4),
            f1_score=round(statistics.mean(c.f1_score for c in cards), 4),
            endpoint_coverage=round(statistics.mean(c.endpoint_coverage for c in cards), 1),
            method_coverage=round(statistics.mean(c.method_coverage for c in cards), 1),
            scenario_coverage=round(statistics.mean(c.scenario_coverage for c in cards), 1),
            total_requests=round(statistics.mean(c.total_requests for c in cards)),
            duplicate_requests=round(statistics.mean(c.duplicate_requests for c in cards)),
            execution_time_s=round(statistics.mean(c.execution_time_s for c in cards), 2),
            tokens_used=round(statistics.mean(c.tokens_used for c in cards)),
            estimated_cost_usd=round(statistics.mean(c.estimated_cost_usd for c in cards), 6),
            cost_per_confirmed_defect=round(statistics.mean(c.cost_per_confirmed_defect for c in cards), 6),
            regression_gen_success=all(c.regression_gen_success for c in cards),
            regression_pass_rate=round(statistics.mean(c.regression_pass_rate for c in cards), 1),
            consistency_std_dev=std_dev,
        )
