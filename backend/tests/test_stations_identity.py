from src.domain import identity, stations
from src.domain.fixture import sample_rows


def test_station_cycle_is_five_rotating_slots():
    assert [stations.station_of_slot(i) for i in range(10)] == [0, 1, 2, 3, 4, 0, 1, 2, 3, 4]
    cycle = stations.station_cycle_summary()
    assert [item["station"] for item in cycle] == [1, 2, 3, 4, 5]


def test_rotate_start_zero_keeps_original_numbering():
    rows = sample_rows()
    rotated = stations.rotate_numbering(rows, 0)
    assert [row["id"] for row in rotated.rows] == [row["id"] for row in rows]
    assert rotated.mapping == {row["id"]: row["id"] for row in rows}


def test_rotate_numbering_is_a_bijection_for_each_start_station():
    rows = sample_rows()
    original_ids = [row["id"] for row in rows]
    for start in range(5):
        rotated = stations.rotate_numbering(rows, start)
        new_ids = [row["id"] for row in rotated.rows]
        assert len(set(new_ids)) == len(new_ids)
        assert sorted(new_ids) == sorted(original_ids)  # same label set, rotated assignment
        mapping = rotated.mapping
        assert set(mapping.values()) == set(original_ids)
        assert len(set(mapping.values())) == 180
        # The first new number belongs to the physical slot of the new start station.
        first_link = rotated.links[start]
        assert first_link.new_id.endswith(f"-{1:03d}")
        assert first_link.station == start


def test_rotated_sequence_math():
    assert stations.rotated_sequence(0, 1, 180) == 180
    assert stations.rotated_sequence(1, 1, 180) == 1
    assert stations.rotated_sequence(0, 0, 180) == 1


def test_invalid_start_station_rejected():
    import pytest
    with pytest.raises(ValueError):
        stations.rotate_numbering(sample_rows(), 5)


def test_content_fingerprint_survives_relabel_and_reorder():
    rows = sample_rows()
    fp = identity.lot_fingerprint(rows)
    rotated = stations.rotate_numbering(rows, 3).rows
    assert identity.lot_fingerprint(rotated) == fp
    shuffled = list(rotated)
    shuffled.sort(key=lambda row: row["id"], reverse=True)
    assert identity.lot_fingerprint(shuffled) == fp


def test_match_numbering_recovers_original_codes_after_rotation():
    rows = sample_rows()
    for start in range(5):
        rotated = stations.rotate_numbering(rows, start).rows
        mapping = identity.match_numbering(rows, rotated)
        assert len(mapping) == 180
        # Every renamed id maps back to the exact original id of that physical coupon.
        for original, renamed_link in zip(rows, stations.rotate_numbering(rows, start).links):
            assert mapping[renamed_link.new_id] == original["id"]


def test_match_numbering_detects_content_mismatch():
    import copy
    import pytest
    rows = sample_rows()
    renamed = stations.rotate_numbering(rows, 2).rows
    renamed[7] = {**renamed[7], "dry_grip": 1.99}
    with pytest.raises(identity.IdentityError):
        identity.match_numbering(rows, renamed)
