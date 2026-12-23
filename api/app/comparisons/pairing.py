"""Pairs things of two lists, one to one, and never guesses between two that fit equally well."""

from collections import defaultdict
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field

# For each level, the best fit first, the keys of one thing. Two that share a key fit.
type Levels = Sequence[frozenset[Hashable]]


@dataclass
class Pairs:
    """Positions in both lists, from 0."""

    pairs: list[tuple[int, int]] = field(default_factory=list)
    # What fits several equally well, with those it fits.
    tied_left: dict[int, list[int]] = field(default_factory=dict)
    tied_right: dict[int, list[int]] = field(default_factory=dict)


def pair(
    left: Sequence[Levels],
    right: Sequence[Levels],
    settle: Callable[[list[int], list[int]], list[tuple[int, int]]] = lambda lefts, rights: [],
) -> Pairs:
    """Go through the levels, and leave out what has found its place. `settle` may pair a group
    in which it makes no difference which get which. It gives nothing when it does."""
    found = Pairs()
    free_left, free_right = dict.fromkeys(range(len(left))), dict.fromkeys(range(len(right)))
    for level in range(len(left[0]) if left else 0):
        for lefts, rights in _groups(left, right, free_left, free_right, level):
            alone = len(lefts) == len(rights) == 1
            if chosen := [(lefts[0], rights[0])] if alone else settle(lefts, rights):
                found.pairs += chosen
                for one, other in chosen:
                    del free_left[one], free_right[other]
                continue
            for one in lefts:
                found.tied_left[one] = rights
                del free_left[one]
            for other in rights:
                found.tied_right[other] = lefts
                del free_right[other]
    found.pairs.sort()
    return found


def _groups(
    left: Sequence[Levels],
    right: Sequence[Levels],
    free_left: dict[int, None],
    free_right: dict[int, None],
    level: int,
) -> list[tuple[list[int], list[int]]]:
    """Everything that is connected by keys on this level, directly or through others."""
    holders: dict[Hashable, tuple[list[int], list[int]]] = defaultdict(lambda: ([], []))
    for side, (things, free) in enumerate(((left, free_left), (right, free_right))):
        for one in free:
            for key in things[one][level]:
                holders[key][side].append(one)
    shared = {key: both for key, both in holders.items() if both[0] and both[1]}
    groups = []
    seen: set[Hashable] = set()
    for start in shared:
        if start in seen:
            continue
        seen.add(start)
        waiting, members = [start], (set[int](), set[int]())
        while waiting:
            key = waiting.pop()
            for side, things in enumerate((left, right)):
                for one in set(shared[key][side]) - members[side]:
                    members[side].add(one)
                    more = {other for other in things[one][level] if other in shared} - seen
                    seen |= more
                    waiting += more
        groups.append((sorted(members[0]), sorted(members[1])))
    return groups
