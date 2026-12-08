import pytest

from src.domain import sampling


def test_default_sample_size_matches_one_fifth_of_180():
    assert sampling.default_sample_size(180) == 36
    assert sampling.default_sample_size(35) == 7


def test_balanced_batch_proportional_and_representative_agree():
    populations = {1: 55, 2: 65, 3: 60}
    keys = {g: [f"k{g}-{i}" for i in range(c)] for g, c in populations.items()}
    plan = sampling.build_sample_plan(populations, keys, 36, "representative_first", fingerprint="fp")
    assert plan["sample_size"] == 36
    assert not plan["conflict"]
    assert plan["omitted_grades"] == []
    assert sum(a["allocated"] for a in plan["allocations"]) == 36
    alloc = {a["grade"]: a["allocated"] for a in plan["allocations"]}
    assert alloc == {1: 11, 2: 13, 3: 12}
    assert all(a["represented"] for a in plan["allocations"])
    assert len(plan["selected_keys"]) == 36


def test_rare_grade_conflict_proportional_side_omits_rare_grade():
    # 180 coupons: 165 / 13 / 2 -> proportional quota for grade 3 is 0.4 seat.
    populations = {1: 165, 2: 13, 3: 2}
    keys = {g: [f"g{g}-{i}" for i in range(c)] for g, c in populations.items()}
    plan = sampling.build_sample_plan(populations, keys, 36, "proportional", fingerprint="rare")
    assert plan["conflict"] is True
    assert plan["rare_grades"] == [3]
    assert plan["proportional_omitted_grades"] == [3]
    assert plan["omitted_grades"] == [3]
    alloc = {a["grade"]: a["allocated"] for a in plan["allocations"]}
    assert alloc == {1: 33, 2: 3, 3: 0}
    assert any(item["grade"] == 3 and "少抽" in plan["resolution_note"]
               for item in plan["under_sampled_detail"]) or "G3" in plan["resolution_note"]
    assert "占比优先" in plan["policy_label"]


def test_rare_grade_conflict_representative_side_keeps_all_three():
    populations = {1: 165, 2: 13, 3: 2}
    keys = {g: [f"g{g}-{i}" for i in range(c)] for g, c in populations.items()}
    plan = sampling.build_sample_plan(populations, keys, 36, "representative_first", fingerprint="rare")
    assert plan["conflict"] is True
    assert plan["omitted_grades"] == []
    alloc = {a["grade"]: a["allocated"] for a in plan["allocations"]}
    # One seat reserved for each grade; remaining 33 Hamilton -> (30,3,0); totals (31,4,1).
    assert alloc == {1: 31, 2: 4, 3: 1}
    assert plan["under_sampled_grades"] == [1]  # abundant grade funds the rare representative
    detail = {item["grade"]: item for item in plan["under_sampled_detail"]}
    assert detail[1]["shortfall_seats"] == 2
    grade3 = next(a for a in plan["allocations"] if a["grade"] == 3)
    assert grade3["represented"] is True and grade3["allocated"] == 1
    assert "代表优先" in plan["resolution_note"]
    assert "G1" in plan["resolution_note"] and "少抽2片" in plan["resolution_note"]
    # Selection counts exactly match allocation and use stable keys.
    for grade, selected in plan["selected_by_grade"].items():
        assert len(selected) == alloc[int(grade)]
        assert all(k in keys[int(grade)] for k in selected)


def test_plan_is_deterministic_and_label_independent():
    populations = {1: 165, 2: 13, 3: 2}
    keys_a = {g: [f"content-{g}-{i}" for i in range(c)] for g, c in populations.items()}
    keys_b = {g: [f"rotated-label-{g}-{i}" for i in reversed(range(c))] for g, c in populations.items()}
    plan_a = sampling.build_sample_plan(populations, keys_a, 36, "representative_first", fingerprint="fp")
    plan_b = sampling.build_sample_plan(populations, keys_b, 36, "representative_first", fingerprint="fp")
    # Allocation is identical; selection keys differ because key identities differ,
    # but re-running the same inputs is stable.
    plan_a2 = sampling.build_sample_plan(populations, keys_a, 36, "representative_first", fingerprint="fp")
    assert plan_a["selected_keys"] == plan_a2["selected_keys"]
    assert {a["allocated"] for a in plan_a["allocations"]} == \
           {a["allocated"] for a in plan_b["allocations"]}


def test_unknown_policy_rejected():
    with pytest.raises(sampling.SamplingError):
        sampling.allocate({1: 10, 2: 10, 3: 10}, 9, "magic")


def test_sample_size_cannot_exceed_batch():
    populations = {1: 3, 2: 3, 3: 4}
    keys = {g: [f"k{g}-{i}" for i in range(c)] for g, c in populations.items()}
    plan = sampling.build_sample_plan(populations, keys, 500, "representative_first", fingerprint="fp")
    assert plan["sample_size"] == 10
    assert len(plan["selected_keys"]) == 10
