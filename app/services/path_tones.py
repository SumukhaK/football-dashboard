"""Path ordering and colours shared by the assistant tables.

Both tables describe the same answer paths, so the colour a path wears must not
depend on which table it appears in: it comes from the path's position in the
contract's own order.
"""

from __future__ import annotations

from app.domain.assistant import PATH_ORDER

# The colour a path's slice and legend marker use, in contract order, so the
# stacked bar and the tables agree whichever paths the window holds.
PATH_TONES: tuple[str, ...] = ("accent", "4xx", "ok", "p50")


def path_tone(index: int) -> str:
    """The stacked bar's colour for the path at this position."""
    return PATH_TONES[index % len(PATH_TONES)]


def path_key(path: str) -> tuple[int, str]:
    """Sort the contract's paths first, in order, then any other path by name."""
    rank = PATH_ORDER.index(path) if path in PATH_ORDER else len(PATH_ORDER)
    return (rank, path)
