"""Numbering-invariant grading and handoff orchestration.

This is the reformed grading flow used by the background worker:

* all identity/sampling decisions use stable measurement content keys
  (:mod:`src.domain.identity`), never the import ``id``;
* the whole batch is first graded to obtain the true grade shares;
* the validation sample is drawn by :mod:`src.domain.sampling` with the
  declared proportion/rare-grade conflict policy;
* an honest validation model is fit on the sample complement and the gate
  metric is computed on the stratified sample;
* review piece numbers are reported as the canonical *original* numbers when
  a ``coupon_key -> original_id`` map is supplied by the physical-lot
  registry.

The same physical lot under any station-rotation renumbering therefore yields
the same metric, verdict, per-coupon grades and original review codes.
"""
from __future__ import annotations

from collections import Counter
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

import numpy as np
from sklearn.preprocessing import StandardScaler

from src.domain import algorithm, decision, sampling
from src.domain.identity import CHANNELS, IdentityError, coupon_key, lot_fingerprint
from src.domain.numeric import matrix, number

AMBIGUITY_AT = 0.76
REFERENCE_QUANTILE = 0.95
REFERENCE_FACTOR = 1.6


def _validation_model(
    canon: Any,
    canon_keys: Sequence[str],
    selected_keys: set[str],
    fuzziness: float,
) -> dict[str, Any]:
    """Fit scaler + fuzzy C-means on the complement; score the sample."""
    train_positions = [j for j, key in enumerate(canon_keys) if key not in selected_keys]
    sample_positions = [j for j, key in enumerate(canon_keys) if key in selected_keys]
    if not train_positions:
        raise ValueError("Validation sampling left no training coupons.")
    if not sample_positions:
        raise ValueError("Validation sample is empty.")

    scaler = StandardScaler().fit(canon[train_positions])
    normalized = scaler.transform(canon)
    centers, iterations = algorithm.fit(normalized[train_positions], fuzziness)
    distances, memberships = algorithm.distances_and_memberships(normalized, centers, fuzziness)
    best_distance = np.sqrt(distances.min(axis=1))
    reference_limit = REFERENCE_FACTOR * float(
        np.quantile(best_distance[train_positions], REFERENCE_QUANTILE)
    )
    metric = number(float(best_distance[sample_positions].mean()))
    ambiguous_share = number(
        float((memberships[sample_positions].max(axis=1) < AMBIGUITY_AT).mean())
    )
    return {
        "metric": metric,
        "ambiguous_share": ambiguous_share,
        "best_distance": best_distance,
        "memberships": memberships,
        "reference_limit": number(reference_limit),
        "iterations": iterations,
        "raw_centers": scaler.inverse_transform(centers),
        "training_rows": len(train_positions),
        "sample_rows": len(sample_positions),
    }


def _legacy_summary(rows: Sequence[Mapping[str, Any]], fuzziness: float) -> dict[str, Any]:
    """Run the pre-reform id-sorted every-5th holdout for admission comparison."""
    result = algorithm.evaluate(rows, SimpleNamespace(fuzziness=fuzziness))
    handoff = decision.handoff(result)
    return {
        "metric": result["metrics"][decision.RULE["metric"]],
        "eligible": handoff["eligible"],
        "review_ids": handoff["review_ids"],
        "review_count": len(handoff["review_ids"]),
        "eval_rows": result["metrics"]["eval_rows"],
    }


def _admission(metric: float) -> dict[str, Any]:
    eligible = metric <= decision.RULE["threshold"]
    return {
        "metric": metric,
        "threshold": decision.RULE["threshold"],
        "eligible": eligible,
        "action": decision.RULE["success_action"] if eligible else decision.RULE["fallback_action"],
    }


def grade_lot(
    rows: Sequence[Mapping[str, Any]],
    fuzziness: float = 2.0,
    *,
    policy: str = sampling.DEFAULT_POLICY,
    sample_size: int | None = None,
    fingerprint: str | None = None,
    original_by_key: Mapping[str, str] | None = None,
    canonical_rows: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Grade one physical lot and return the reformed report section."""
    row_count = len(rows)
    if row_count < 3:
        raise ValueError("At least three observations are required to grade a lot.")

    fingerprint = fingerprint or lot_fingerprint(rows)
    keys = [coupon_key(row) for row in rows]
    if len(set(keys)) != row_count:
        raise IdentityError("Physical coupon content keys are not unique within the batch.")

    # Canonical content order makes every numerical stage independent of the
    # incoming row order and of label strings.
    canonical_order = sorted(range(row_count), key=lambda i: keys[i])
    measures = matrix(rows, CHANNELS)
    canon = measures[canonical_order]
    canon_keys = [keys[i] for i in canonical_order]
    position_by_key = {key: position for position, key in enumerate(canon_keys)}

    # Pass 1: grade the WHOLE batch (standardized, same channel scaling as the
    # honest model) so sample allocations use the true whole-batch grade shares.
    full_scaler = StandardScaler().fit(canon)
    full_normalized = full_scaler.transform(canon)
    full_centers, _ = algorithm.fit(full_normalized, fuzziness)
    _, full_memberships = algorithm.distances_and_memberships(
        full_normalized, full_centers, fuzziness
    )
    provisional_grades = (
        np.argsort(-full_memberships, axis=1)[:, 0] + 1
    ).astype(int)
    grade_by_key = {
        canon_keys[j]: int(provisional_grades[j]) for j in range(row_count)
    }
    populations = Counter(grade_by_key.values())
    grade_keys = {
        grade: [key for key in canon_keys if grade_by_key[key] == grade]
        for grade in sorted(populations)
    }

    plan = sampling.build_sample_plan(
        populations, grade_keys, sample_size, policy, fingerprint=fingerprint
    )
    selected_set = set(plan["selected_keys"])

    primary = _validation_model(canon, canon_keys, selected_set, fuzziness)

    # The other conflict side, computed for the explicit admission-change note.
    alternative_policy = (
        sampling.POLICY_PROPORTIONAL
        if policy == sampling.POLICY_REPRESENTATIVE
        else sampling.POLICY_REPRESENTATIVE
    )
    alternative_plan = sampling.build_sample_plan(
        populations, grade_keys, sample_size, alternative_policy, fingerprint=fingerprint
    )
    alternative = _validation_model(
        canon, canon_keys, set(alternative_plan["selected_keys"]), fuzziness
    )

    ranked = np.argsort(-primary["memberships"], axis=1)
    records: list[dict[str, Any]] = []
    for input_position, row in enumerate(rows):
        key = keys[input_position]
        canon_position = position_by_key[key]
        top = int(ranked[canon_position, 0])
        second = int(ranked[canon_position, 1])
        top_membership = float(primary["memberships"][canon_position, ranked[canon_position, 0]])
        second_membership = float(
            primary["memberships"][canon_position, ranked[canon_position, 1]]
        )
        distance = float(primary["best_distance"][canon_position])
        review = bool(
            top_membership < AMBIGUITY_AT or distance > primary["reference_limit"]
        )
        original_id = (original_by_key or {}).get(key, str(row["id"]))
        records.append({
            "id": str(row["id"]),
            "original_id": original_id,
            "coupon_key": key,
            "texture_grade": top + 1,
            "alternate_grade": second + 1,
            "grade_membership": number(top_membership),
            "alternate_membership": number(second_membership),
            "reference_distance": number(distance),
            "in_validation_sample": key in selected_set,
            "provisional_grade": grade_by_key[key],
            "review": review,
        })

    review_records = [record for record in records if record["review"]]
    review_original_ids = sorted({record["original_id"] for record in review_records})
    review_coupon_keys = sorted({record["coupon_key"] for record in review_records})
    primary_admission = _admission(primary["metric"])
    alternative_admission = _admission(alternative["metric"])

    handoff = {
        **decision.RULE,
        "observed": primary["metric"],
        "eligible": primary_admission["eligible"],
        "action": primary_admission["action"],
        "review_ids": review_original_ids,
        "review_coupon_keys": review_coupon_keys,
        "review_count": len(review_original_ids),
        "review_id_basis": "canonical_original_number" if original_by_key else "import_id",
        "sampling_policy": plan["policy"],
        "validation_sample_size": plan["sample_size"],
        "sampling_conflict": plan["conflict"],
        "rare_grades": plan["rare_grades"],
        "under_sampled_grades": plan["under_sampled_grades"],
        "omitted_grades": plan["omitted_grades"],
        "sampling_note": plan["resolution_note"],
    }

    legacy_current = _legacy_summary(rows, fuzziness)
    legacy_canonical = (
        _legacy_summary(canonical_rows, fuzziness) if canonical_rows is not None else None
    )

    admission_assessment = {
        "threshold": decision.RULE["threshold"],
        "primary_policy": policy,
        "primary": primary_admission,
        "alternative_policy": alternative_policy,
        "alternative": alternative_admission,
        "policy_metric_delta": number(abs(primary["metric"] - alternative["metric"])),
        "sampling_conflict": plan["conflict"],
        "sampling_conflict_changes_admission": (
            primary_admission["eligible"] != alternative_admission["eligible"]
        ),
        "legacy_id_stride_current_numbering": legacy_current,
        "legacy_id_stride_canonical_numbering": legacy_canonical,
        "renumber_invariant_by_construction": True,
    }

    diagnostics = {
        "grades": [dict(zip(CHANNELS, map(number, center))) for center in primary["raw_centers"]],
        "fuzziness": fuzziness,
        "iterations": primary["iterations"],
        "membership_floor": AMBIGUITY_AT,
        "reference_distance_limit": primary["reference_limit"],
        "reference_rows": primary["training_rows"],
        "validation_policy": policy,
        "validation_sample_size": primary["sample_rows"],
        "whole_batch_grade_population": {str(g): populations[g] for g in sorted(populations)},
    }
    metrics = {
        # Backwards-compatible gate metric name; it is now the stratified sample metric.
        "holdout_mean_distance": primary["metric"],
        "validation_mean_distance": primary["metric"],
        "holdout_ambiguous_share": primary["ambiguous_share"],
        "eval_rows": primary["sample_rows"],
        "validation_sample_size": primary["sample_rows"],
        "training_rows": primary["training_rows"],
    }
    identity_block = {
        "lot_fingerprint": fingerprint,
        "coupon_count": row_count,
        "channel_order": list(CHANNELS),
        "label_independent": True,
        "order_independent": True,
        "review_id_kind": "original" if original_by_key else "current_import_id",
    }

    return {
        "fingerprint": fingerprint,
        "metrics": metrics,
        "diagnostics": diagnostics,
        "records": records,
        "handoff": handoff,
        "sampling": plan,
        "identity": identity_block,
        "admission_assessment": admission_assessment,
    }
