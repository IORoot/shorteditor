import pytest

from collector_server.production.detect_chunks import merge_intervals, plan_chunks, shift_chunk_intervals


def test_piece_at_or_under_chunk_length_is_one_chunk():
    assert plan_chunks(90.0, chunk_length=110, overlap=5) == [(0.0, 90.0)]
    assert plan_chunks(110.0, chunk_length=110, overlap=5) == [(0.0, 110.0)]


def test_long_piece_splits_into_overlapping_chunks_covering_it():
    chunks = plan_chunks(250.0, chunk_length=110, overlap=5)
    assert chunks == [(0.0, 110.0), (105.0, 215.0), (210.0, 250.0)]


def test_every_chunk_is_at_most_chunk_length_and_consecutive_chunks_overlap_by_overlap():
    chunks = plan_chunks(1000.0, chunk_length=120, overlap=5)
    assert chunks[0][0] == 0.0
    assert chunks[-1][1] == 1000.0
    for start, end in chunks:
        assert end - start <= 120
    for (_, prev_end), (next_start, _) in zip(chunks, chunks[1:]):
        assert prev_end - next_start == pytest.approx(5)


def test_chunk_length_above_maximum_is_refused():
    with pytest.raises(ValueError, match="120"):
        plan_chunks(300.0, chunk_length=121, overlap=5)


def test_chunk_length_at_or_below_overlap_is_refused():
    with pytest.raises(ValueError, match="overlap"):
        plan_chunks(300.0, chunk_length=5, overlap=5)
    with pytest.raises(ValueError, match="overlap"):
        plan_chunks(300.0, chunk_length=4, overlap=5)


def test_merge_joins_overlapping_and_touching_intervals_and_sorts():
    merged = merge_intervals([(50.0, 60.0), (10.0, 20.0), (19.0, 25.0), (25.0, 30.0), (100.0, 110.0)])
    assert merged == [(10.0, 30.0), (50.0, 60.0), (100.0, 110.0)]


def test_merge_of_nothing_is_empty():
    assert merge_intervals([]) == []


def test_merge_keeps_an_interval_inside_another():
    assert merge_intervals([(0.0, 100.0), (20.0, 30.0)]) == [(0.0, 100.0)]


def test_shift_adds_chunk_start_to_relative_intervals():
    shifted = shift_chunk_intervals([(1.0, 4.0), (20.0, 30.0)], chunk_start=105.0, chunk_end=215.0, piece_length=250.0)
    assert shifted == [(106.0, 109.0), (125.0, 135.0)]


def test_shift_clamps_to_chunk_span_and_piece_length():
    # relative 100..120 on a chunk of span 0..110 is clamped to the chunk end at 110
    shifted = shift_chunk_intervals([(-2.0, 3.0), (100.0, 120.0)], chunk_start=0.0, chunk_end=110.0, piece_length=250.0)
    assert shifted == [(0.0, 3.0), (100.0, 110.0)]
    # a chunk that runs past the piece end is clamped to the piece length
    shifted = shift_chunk_intervals([(0.0, 50.0)], chunk_start=210.0, chunk_end=260.0, piece_length=250.0)
    assert shifted == [(210.0, 250.0)]


def test_shift_drops_intervals_that_clamp_to_nothing():
    shifted = shift_chunk_intervals([(115.0, 120.0)], chunk_start=0.0, chunk_end=110.0, piece_length=250.0)
    assert shifted == []
