"""Small, reusable gates that classify validated watch listings."""

from dataclasses import dataclass
import re
from typing import Protocol, Sequence

from watch.listing import Listing


@dataclass(frozen=True)
class GateResult:
    gate: str
    passed: bool
    reason: str

    def __post_init__(self):
        if not isinstance(self.gate, str) or re.fullmatch(r"[a-z][a-z0-9_]{0,39}", self.gate) is None:
            raise ValueError("gate must be a lowercase identifier of at most 40 characters")
        if type(self.passed) is not bool:
            raise ValueError("passed must be a bool")
        if not isinstance(self.reason, str) or not self.reason.strip() or len(self.reason) > 80:
            raise ValueError("reason must be non-blank and at most 80 characters")


class Gate(Protocol):
    name: str

    def check(self, listing: Listing) -> GateResult: ...


@dataclass(frozen=True)
class ListingVerdict:
    listing: Listing
    results: tuple[GateResult, ...]

    @property
    def passed(self) -> bool:
        return all(result.passed for result in self.results)


class BidsAboveZeroGate:
    name = "bids_above_zero"

    def check(self, listing: Listing) -> GateResult:
        bids = listing.bid_count
        return GateResult(self.name, bids > 0, f"{bids} bid" if bids == 1 else f"{bids} bids")


def run_gates(listings: Sequence[Listing], gates: Sequence[Gate]) -> tuple[ListingVerdict, ...]:
    names = [gate.name for gate in gates]
    if len(names) != len(set(names)):
        raise ValueError("gate names must be unique")

    verdicts = []
    for listing in listings:
        results = []
        for gate in gates:
            result = gate.check(listing)
            if result.gate != gate.name:
                raise ValueError("gate result name does not match gate name")
            results.append(result)
        verdicts.append(ListingVerdict(listing, tuple(results)))
    return tuple(verdicts)


def funnel_counts(
    verdicts: Sequence[ListingVerdict], gates: Sequence[Gate]
) -> tuple[tuple[str, int, int], ...]:
    return tuple(
        (
            gate.name,
            sum(1 for verdict in verdicts if any(result.gate == gate.name and result.passed for result in verdict.results)),
            sum(1 for verdict in verdicts if any(result.gate == gate.name and not result.passed for result in verdict.results)),
        )
        for gate in gates
    )
