"""Build the shared gates for one brand and run them over a page of listings (RC-24b)."""

from dataclasses import dataclass
from typing import Sequence

from watch.config import BrandConfig, NegativeKeyword, WatchConfig
from watch.gates import (
    BannedSellerGate,
    CategoryMatchGate,
    Gate,
    ItemTypeGate,
    KeywordRule,
    ListingVerdict,
    MinPriceGate,
    NameMatchGate,
    NegativeKeywordsGate,
    NotWomensGate,
    PrefilterResult,
    PriceBidsGate,
    StrictBrandGate,
    TrustedSellerGate,
    apply_bids_prefilter,
    funnel_counts,
    run_gates,
)
from watch.item_type import TypeRule
from watch.listing import Listing


@dataclass(frozen=True)
class SharedStage:
    prefilter: PrefilterResult
    verdicts: tuple[ListingVerdict, ...]
    counts: tuple[tuple[str, int, int], ...]
    error_count: int


def _keyword_rules(entries: Sequence[NegativeKeyword]) -> tuple[KeywordRule, ...]:
    return tuple(KeywordRule(entry.keyword, entry.unless) for entry in entries)


def _brand_gates(config: WatchConfig, brand: BrandConfig) -> tuple[Gate, ...]:
    """The gates that judge a listing for this brand: not women's, negative keywords, then the optional ones."""
    womens_ids = config.not_womens.category_ids + brand.womens_category_ids
    # The shared words come first, so theirs is the reason shown when a title has both kinds.
    rules = _keyword_rules(config.negative_keywords + brand.negative_keywords)
    # A new gate object per run, so the unconfigured-category warning appears once per run.
    gates = (NotWomensGate(womens_ids), NegativeKeywordsGate(rules))
    if brand.min_price_yen is not None:
        gates += (MinPriceGate(brand.min_price_yen),)
    if brand.name_searches:
        # a brand without searches reads only its brand page, where every listing has the brand's tag
        names = (brand.name, *brand.name_searches)
        gates += (NameMatchGate(int(brand.yahoo_brand_id), names, config.clothing.section_ids),)
    if brand.only_category_ids:
        gates += (CategoryMatchGate(brand.only_category_ids),)
    if brand.price_bid_rules:
        gates += (PriceBidsGate((rule.price_above_yen, rule.bids_above) for rule in brand.price_bid_rules),)
    return gates


def type_rule(brand: BrandConfig) -> TypeRule:
    """The brand's item type rule. The gate and the email both build it here, so their answers agree."""
    return TypeRule(brand.type_words)


def _with_bypass(config: WatchConfig, brand: BrandConfig, gates: tuple[Gate, ...]) -> tuple[Gate, ...]:
    """The brand's trusted sellers skip every one of these gates, but not the skip words shared by every brand."""
    if not brand.trusted_sellers:
        return gates
    trusted = frozenset(seller.id_sha256 for seller in brand.trusted_sellers)
    shared_words = NegativeKeywordsGate(_keyword_rules(config.negative_keywords))
    return tuple(
        TrustedSellerGate(gate, trusted, shared_words if gate.name == shared_words.name else None) for gate in gates
    )


def build_shared_gates(config: WatchConfig, brand: BrandConfig) -> tuple[Gate, ...]:
    """The brand's gates in their fixed order: its own, the seller ban, then the strict brand's rules."""
    # The type gate is added here, not in _brand_gates, so the strict_brand gate below does not repeat it:
    # the brand that found the listing already types it, and a second verdict would count one problem twice.
    gates = _brand_gates(config, brand) + (ItemTypeGate(type_rule(brand)),)
    if config.banned_sellers:
        gates += (BannedSellerGate({seller.id_sha256: seller.note for seller in config.banned_sellers}),)
    gates = _with_bypass(config, brand, gates)
    # Added after the wrapping: trusting a seller for this brand must not excuse the strict brand's rules.
    for strict in config.brands.values():
        if strict.strict_everywhere and strict.yahoo_brand_id != brand.yahoo_brand_id:
            # the ban is not repeated inside, because every brand already has that gate
            inner = _with_bypass(config, strict, _brand_gates(config, strict))
            gates += (StrictBrandGate(strict.name, int(strict.yahoo_brand_id), strict.category_page_id, inner),)
    return gates


def run_shared_stage(listings: Sequence[Listing], gates: Sequence[Gate]) -> SharedStage:
    """Pre-filter on bids, then run every gate on every listing that has bids (D24, D28)."""
    prefilter = apply_bids_prefilter(listings)
    verdicts = run_gates(prefilter.with_bids, gates)
    error_count = sum(1 for verdict in verdicts for result in verdict.results if result.error)
    return SharedStage(prefilter, verdicts, funnel_counts(verdicts, gates), error_count)
