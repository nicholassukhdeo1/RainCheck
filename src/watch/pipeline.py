"""Build the shared gates for one brand and run them over a page of listings (RC-24b)."""

from dataclasses import dataclass
from typing import Sequence

from watch.config import BrandConfig, WatchConfig
from watch.gates import (
    Gate,
    KeywordRule,
    ListingVerdict,
    NegativeKeywordsGate,
    NotWomensGate,
    PrefilterResult,
    apply_bids_prefilter,
    funnel_counts,
    run_gates,
)
from watch.listing import Listing


@dataclass(frozen=True)
class SharedStage:
    prefilter: PrefilterResult
    verdicts: tuple[ListingVerdict, ...]
    counts: tuple[tuple[str, int, int], ...]
    error_count: int


def build_shared_gates(config: WatchConfig, brand: BrandConfig) -> tuple[Gate, ...]:
    """The shared gates in their fixed order: not women's, then negative keywords."""
    womens_ids = config.not_womens.category_ids + brand.womens_category_ids
    rules = tuple(KeywordRule(rule.keyword, rule.unless) for rule in brand.negative_keywords)
    # A new gate object per run, so the unconfigured-category warning appears once per run.
    return (NotWomensGate(womens_ids), NegativeKeywordsGate(rules))


def run_shared_stage(listings: Sequence[Listing], gates: Sequence[Gate]) -> SharedStage:
    """Pre-filter on bids, then run every gate on every listing that has bids (D24, D28)."""
    prefilter = apply_bids_prefilter(listings)
    verdicts = run_gates(prefilter.with_bids, gates)
    error_count = sum(1 for verdict in verdicts for result in verdict.results if result.error)
    return SharedStage(prefilter, verdicts, funnel_counts(verdicts, gates), error_count)
