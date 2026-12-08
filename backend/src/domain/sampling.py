"""Grade-proportional validation sampling with explicit rare-grade conflict policy.

The validation sample (校验样本) replaces the old id-sorted ``every 5th``
holdout, which silently depended on label numbering.  The new sampler:

1. reads the whole-batch grade shares (三个档位, grades ``1..3``);
2. allocates the sample seats proportionally (Hamilton / largest remainder);
3. guarantees every grade that exists in the batch has a representative under
   the ``representative_first`` policy (the default);
4. when strict proportional allocation would starve a rare grade, makes the
   chosen side explicit and reports exactly which grades are under-sampled or
   omitted, together with the admission impact computed by the grading layer.

Selection inside a grade is deterministic from a lot-derived seed and the
stable ``coupon_key`` content identity, so renumbering never changes the
sample.
"""
from __future__ import annotations

import hashlib
import math
from typing import Mapping, Sequence

POLICY_PROPORTIONAL = "proportional"
POLICY_REPRESENTATIVE = "representative_first"
POLICIES = (POLICY_REPRESENTATIVE, POLICY_PROPORTIONAL)
DEFAULT_POLICY = POLICY_REPRESENTATIVE

DEFAULT_SAMPLE_RATIO = 0.20
MIN_SAMPLE_SIZE = 3
MAX_SAMPLE_SIZE = 180

# Human-readable decision text kept with the machine-readable report so the
# "写明少抽的档位和准入变化" requirement is satisfied inside every run report.
POLICY_LABELS = {
    POLICY_REPRESENTATIVE: "代表优先：三个档位各至少抽 1 片，剩余名额按整批占比分配",
    POLICY_PROPORTIONAL: "占比优先：严格按各档占比做最大余数分配，稀有档可能少抽甚至 0 片",
}


class SamplingError(ValueError):
    pass


def default_sample_size(row_count: int, ratio: float = DEFAULT_SAMPLE_RATIO) -> int:
    return max(MIN_SAMPLE_SIZE, int(round(row_count * ratio)))


def _hamilton(populations: Mapping[int, int], sample_size: int) -> dict[int, int]:
    """Largest-remainder apportionment; deterministic tie-break by grade."""
    total = sum(populations.values())
    if total == 0:
        raise SamplingError("Cannot sample from an empty batch.")
    if sample_size > total:
        sample_size = total
    quotas = {grade: sample_size * count / total for grade, count in populations.items()}
    alloc = {grade: math.floor(quota) for grade, quota in quotas.items()}
    remaining = sample_size - sum(alloc.values())
    # Largest fractional remainder first; ties go to the lower grade label.
    order = sorted(
        populations,
        key=lambda grade: (-(quotas[grade] - math.floor(quotas[grade])), grade),
    )
    for grade in order[:remaining]:
        alloc[grade] += 1
    return alloc


def _cap_to_population(alloc: dict[int, int], populations: Mapping[int, int]) -> dict[int, int]:
    """Ensure no grade is asked for more coupons than it contains; redistribute."""
    alloc = dict(alloc)
    for grade in sorted(alloc):
        if alloc[grade] > populations[grade]:
            excess = alloc[grade] - populations[grade]
            alloc[grade] = populations[grade]
            for _ in range(excess):
                candidates = [g for g in alloc if alloc[g] < populations[g]]
                if not candidates:
                    break
                # Give the seat to the grade with the largest unmet proportional headroom.
                target = max(candidates, key=lambda g: (populations[g] - alloc[g], -g))
                alloc[target] += 1
    return alloc


def allocate(populations: Mapping[int, int], sample_size: int, policy: str) -> dict[int, int]:
    """Return the seat allocation for ``policy`` (keys are grade labels)."""
    if policy not in POLICIES:
        raise SamplingError(f"Unknown sampling policy {policy!r}; choose one of {POLICIES}.")
    populations = {int(g): int(c) for g, c in populations.items() if int(c) > 0}
    if not populations:
        raise SamplingError("Grade populations are empty.")
    sample_size = max(MIN_SAMPLE_SIZE, min(int(sample_size), sum(populations.values())))

    proportional = _hamilton(populations, sample_size)
    if policy == POLICY_PROPORTIONAL:
        return _cap_to_population(proportional, populations)

    # Representative-first: one seat per present grade, then Hamilton distribute
    # the remaining seats by population share.
    grade_count = len(populations)
    if sample_size < grade_count:
        raise SamplingError(
            f"sample_size={sample_size} is smaller than the {grade_count} present grades; "
            "cannot guarantee one representative per grade."
        )
    reserved = {g: 1 for g in populations}
    remaining_seats = sample_size - grade_count
    if remaining_seats > 0:
        rest_pop = populations  # shares are over the whole batch; reserves are fixed
        extra = _hamilton(rest_pop, remaining_seats)
        # _hamilton targets `remaining_seats` seats across all grades; add on top.
        allocation = {g: reserved[g] + extra[g] for g in populations}
    else:
        allocation = dict(reserved)
    return _cap_to_population(allocation, populations)


def deterministic_rank_seed(fingerprint: str, policy: str, sample_size: int) -> int:
    digest = hashlib.sha256(
        f"mat-validation-sample-v1|{fingerprint}|{policy}|{sample_size}".encode("utf-8")
    ).hexdigest()
    return int(digest[:16], 16)


def select_keys(
    grade_keys: Mapping[int, Sequence[str]],
    allocation: Mapping[int, int],
    seed: int,
) -> dict[int, list[str]]:
    """Select stable coupon keys within each grade via hash ranking.

    Hash ranking (rather than RNG state) keeps selection identical across
    Python processes and independent of label ids or row order.
    """
    selected: dict[int, list[str]] = {}
    for grade in sorted(grade_keys):
        keys = sorted(grade_keys[grade])
        wanted = int(allocation.get(grade, 0))
        if wanted > len(keys):
            raise SamplingError(f"Grade {grade}: requested {wanted} samples but only {len(keys)} exist.")
        ranked = sorted(
            keys,
            key=lambda key: hashlib.sha256(
                f"mat-sample-pick|{seed}|{grade}|{key}".encode("utf-8")
            ).hexdigest(),
        )
        selected[grade] = ranked[:wanted]
    return selected


def build_sample_plan(
    grade_populations: Mapping[int, int],
    grade_keys: Mapping[int, Sequence[str]],
    sample_size: int | None = None,
    policy: str = DEFAULT_POLICY,
    *,
    fingerprint: str = "",
) -> dict:
    """Build the full, JSON-serializable sampling plan and conflict report."""
    populations = {int(g): int(c) for g, c in grade_populations.items() if int(c) > 0}
    total = sum(populations.values())
    size = int(sample_size) if sample_size is not None else default_sample_size(total)
    size = max(MIN_SAMPLE_SIZE, min(size, MAX_SAMPLE_SIZE, total))

    proportional_alloc = _hamilton(populations, size)
    allocation = allocate(populations, size, policy)
    seed = deterministic_rank_seed(fingerprint or "no-fingerprint", policy, size)
    selected_by_grade = select_keys(grade_keys, allocation, seed)
    selected_keys = [key for grade in sorted(selected_by_grade) for key in selected_by_grade[grade]]

    quotas = {g: size * populations[g] / total for g in sorted(populations)}
    rare_grades = [g for g in sorted(populations) if quotas[g] < 1.0]
    proportional_omitted = [g for g in sorted(populations) if proportional_alloc[g] == 0]
    chosen_omitted = [g for g in sorted(populations) if allocation[g] == 0]
    under_sampled = [
        {
            "grade": g,
            "population": populations[g],
            "proportion": round(populations[g] / total, 6),
            "proportional_quota": round(quotas[g], 4),
            "proportional_allocation": proportional_alloc[g],
            "allocated": allocation[g],
            "shortfall_seats": proportional_alloc[g] - allocation[g],
        }
        for g in sorted(populations)
        if allocation[g] < proportional_alloc[g]
    ]
    over_sampled = [
        {
            "grade": g,
            "population": populations[g],
            "proportion": round(populations[g] / total, 6),
            "proportional_quota": round(quotas[g], 4),
            "proportional_allocation": proportional_alloc[g],
            "allocated": allocation[g],
            "overage_seats": allocation[g] - proportional_alloc[g],
        }
        for g in sorted(populations)
        if allocation[g] > proportional_alloc[g]
    ]
    conflict = bool(proportional_omitted) or any(quotas[g] < 1.0 for g in populations)

    allocations = []
    for g in sorted(populations):
        allocated_fraction = allocation[g] / size if size else 0.0
        status = "representative" if allocation[g] >= 1 else "omitted"
        if allocation[g] < proportional_alloc[g]:
            status = "under_sampled" if allocation[g] > 0 else "omitted"
        elif allocation[g] > proportional_alloc[g]:
            status = "over_sampled_vs_proportion"
        allocations.append({
            "grade": g,
            "population": populations[g],
            "proportion": round(populations[g] / total, 6),
            "proportional_quota": round(quotas[g], 4),
            "proportional_allocation": proportional_alloc[g],
            "allocated": allocation[g],
            "sampled_fraction_of_grade": round(allocation[g] / populations[g], 6),
            "sample_share": round(allocated_fraction, 6),
            "represented": allocation[g] >= 1,
            "status": status,
        })

    if policy == POLICY_REPRESENTATIVE:
        choice_side = "representation"
        if conflict:
            rare_text = "、".join(f"G{g}({populations[g]}片,占比{populations[g]/total:.2%})" for g in rare_grades)
            under_text = "、".join(f"G{item['grade']}少抽{item['shortfall_seats']}片" for item in under_sampled) or "无"
            resolution = (
                f"占比与稀有档冲突：稀有档 {rare_text} 的比例名额不足 1 片。"
                f"按『三个档位都要有代表』选边代表优先，稀有档保底 1 片；"
                f"相对严格比例分配，少抽档位：{under_text}。"
            )
        else:
            resolution = "各档比例名额均不少于 1 片，代表优先与比例分配结果一致。"
    else:
        choice_side = "proportion"
        if conflict:
            omitted_text = "、".join(f"G{g}({populations[g]}片)" for g in chosen_omitted) or "无"
            under_text = "、".join(
                f"G{item['grade']}少抽{item['shortfall_seats']}片(比例名额{item['proportional_quota']:.2f})"
                for item in under_sampled
            ) or "无"
            resolution = (
                f"占比与稀有档冲突时选边占比优先：严格按各档占比抽取；"
                f"少抽/漏抽档位：{under_text}；完全无代表档位：{omitted_text}。"
            )
        else:
            resolution = "严格按各档占比分配，三个档位均获得代表。"

    return {
        "policy": policy,
        "policy_label": POLICY_LABELS[policy],
        "choice_side": choice_side,
        "sample_size": size,
        "row_count": total,
        "seed": seed,
        "conflict": conflict,
        "rare_grades": rare_grades,
        "proportional_omitted_grades": proportional_omitted,
        "omitted_grades": chosen_omitted,
        "under_sampled_grades": [item["grade"] for item in under_sampled],
        "under_sampled_detail": under_sampled,
        "over_sampled_detail": over_sampled,
        "allocations": allocations,
        "selected_keys": selected_keys,
        "selected_by_grade": {str(g): selected_by_grade[g] for g in selected_by_grade},
        "resolution_note": resolution,
    }


def selection_fingerprint(plan: Mapping) -> str:
    """Stable hash of the selected coupon keys (for tests/audit)."""
    return hashlib.sha256(
        ("|".join(plan.get("selected_keys", []))).encode("utf-8")
    ).hexdigest()
