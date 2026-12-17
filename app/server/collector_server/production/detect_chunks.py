"""Pure chunk planning and interval merging for the AI detect stage.

A piece longer than the chunk length is split into chunks that overlap by a
fixed amount. Each chunk is one model call. The intervals a chunk returns are
shifted to clip seconds, then merged across the whole piece so cut points are
never worked out per chunk.
"""

DEFAULT_CHUNK_SECONDS = 110.0
MAX_CHUNK_SECONDS = 120.0
DEFAULT_OVERLAP_SECONDS = 5.0


def check_chunking(chunk_length: float, overlap: float) -> None:
    """The one rule for chunk length and overlap: the length is at most MAX_CHUNK_SECONDS, and the overlap is shorter than it. Raises ValueError with the reason."""
    if chunk_length > MAX_CHUNK_SECONDS:
        raise ValueError(f"The chunk length is {chunk_length:g} seconds, above the most the model takes, {MAX_CHUNK_SECONDS:g}. Use {MAX_CHUNK_SECONDS:g} seconds or less")
    if overlap >= chunk_length:
        raise ValueError(f"The chunk overlap ({overlap:g} s) must be shorter than the chunk length ({chunk_length:g} s)")


def plan_chunks(
    piece_length: float,
    chunk_length: float = DEFAULT_CHUNK_SECONDS,
    overlap: float = DEFAULT_OVERLAP_SECONDS,
) -> list[tuple[float, float]]:
    """Return (start, end) chunks in clip seconds covering the whole piece."""
    check_chunking(chunk_length, overlap)
    if piece_length <= chunk_length:
        return [(0.0, float(piece_length))]
    step = chunk_length - overlap
    chunks = []
    start = 0.0
    while True:
        end = min(start + chunk_length, piece_length)
        chunks.append((start, end))
        if end >= piece_length:
            return chunks
        start += step


def merge_intervals(intervals) -> list[tuple[float, float]]:
    """Merge intervals that overlap or touch, returning sorted non-overlapping intervals."""
    merged: list[tuple[float, float]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def shift_chunk_intervals(
    intervals,
    chunk_start: float,
    chunk_end: float,
    piece_length: float,
) -> list[tuple[float, float]]:
    """Shift a chunk's own relative intervals to clip seconds.

    Relative intervals are clamped to the chunk's span first, then shifted by
    the chunk start, then clamped to the piece length. Intervals that clamp to
    nothing are dropped.
    """
    span = chunk_end - chunk_start
    limit = min(chunk_end, piece_length)
    shifted = []
    for rel_start, rel_end in intervals:
        rel_start = min(max(rel_start, 0.0), span)
        rel_end = min(max(rel_end, 0.0), span)
        start = min(max(chunk_start + rel_start, chunk_start), limit)
        end = min(max(chunk_start + rel_end, chunk_start), limit)
        if end > start:
            shifted.append((start, end))
    return shifted
