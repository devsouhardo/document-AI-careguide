"""Keeps a stranger who tries keys away from the database. docs/mcp.md says what this can't stop."""

import threading
from collections import Counter
from ipaddress import IPv6Address, ip_address
from time import monotonic

from starlette.requests import Request

# Different wrong keys that one address can try in a minute.
MOST = 20
# Hashes that are remembered. After this many it starts again, so that memory can't run out.
REMEMBERED = 10_000


class Guesses:
    """Every process has its own, because a shared count would itself keep the database awake."""

    def __init__(self) -> None:
        self.minute = 0
        self.failed = Counter[str]()
        # Kept, because a key that is wrong or cancelled never works later. So an agent that goes on
        # with a cancelled key uses up nothing of its owner's address.
        self.wrong = set[str]()
        # These are never held back, whatever others at the same address do. They are still looked
        # up on every call.
        self.good = set[str]()
        self.lock = threading.Lock()

    def is_wrong(self, hashed: str) -> bool:
        return hashed in self.wrong

    def may_try(self, hashed: str, address: str) -> bool:
        with self.lock:
            self._begin()
            return hashed in self.good or self.failed[address] < MOST

    def learn(self, hashed: str, address: str, *, works: bool) -> None:
        with self.lock:
            self._begin()
            known = self.good if works else self.wrong
            if len(known) >= REMEMBERED:
                known.clear()
            known.add(hashed)
            if not works:
                self.good.discard(hashed)
                self.failed[address] += 1

    def _begin(self) -> None:
        minute = int(monotonic() // 60)
        if minute != self.minute:
            self.minute, self.failed = minute, Counter()


guesses = Guesses()


def address_of(request: Request) -> str:
    """Who is asking. Cloud Run adds the real address at the end of this header, whatever a caller
    wrote before it."""
    given = request.headers.get("x-forwarded-for", "").rpartition(",")[2].strip()
    given = given or (request.client.host if request.client else "")
    try:
        address = ip_address(given)
    except ValueError:
        return "unknown"
    # One connection usually has all addresses that begin with the same 64 bits.
    if isinstance(address, IPv6Address):
        return str(int(address) >> 64)
    return str(address)
