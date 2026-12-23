"""Build the shared gates for one brand and run them over a page of listings (RC-24b)."""

from dataclasses import dataclass
from typing import Sequence

from watch.config import BrandConfig, WatchConfig
from watch.gates import (
    BannedSellerGate,
    Gate,
    KeywordRule,
    ListingVerdict,
    MinPriceGate,
    NameMatchGate,
    NegativeKeywordsGate,
    NotWomensGate,
    PrefilterResult,
    TrustedSellerGate,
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
    """The brand's gates in their fixed order: not women's, negative keywords, then the optional ones.

    The seller ban is last. A brand's trusted sellers skip every one of its gates.
    """
    womens_ids = config.not_womens.category_ids + brand.womens_category_ids
    rules = tuple(KeywordRule(rule.keyword, rule.unless) for rule in brand.negative_keywords)
    # A new gate object per run, so the unconfigured-category warning appears once per run.
    gates = (NotWomensGate(womens_ids), NegativeKeywordsGate(rules))
    if brand.min_price_yen is not None:
        gates += (MinPriceGate(brand.min_price_yen),)
    if brand.name_searches:
        # a brand without searches reads only its brand page, where every listing has the brand's tag
        names = (brand.name, *brand.name_searches)
        gates += (NameMatchGate(int(brand.yahoo_brand_id), names, config.clothing.section_ids),)
    if config.banned_sellers:
        gates += (BannedSellerGate({seller.id_sha256: seller.note for seller in config.banned_sellers}),)
    if brand.trusted_sellers:
        trusted = frozenset(seller.id_sha256 for seller in brand.trusted_sellers)
        gates = tuple(TrustedSellerGate(gate, trusted) for gate in gates)
    return gates


def run_shared_stage(listings: Sequence[Listing], gates: Sequence[Gate]) -> SharedStage:
    """Pre-filter on bids, then run every gate on every listing that has bids (D24, D28)."""
    prefilter = apply_bids_prefilter(listings)
    verdicts = run_gates(prefilter.with_bids, gates)
    error_count = sum(1 for verdict in verdicts for result in verdict.results if result.error)
    return SharedStage(prefilter, verdicts, funnel_counts(verdicts, gates), error_count)
