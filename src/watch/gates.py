"""Small, reusable gates that classify validated watch listings."""

from dataclasses import dataclass
import logging
import re
import unicodedata
from typing import Iterable, Protocol, Sequence

from watch import keywords
from watch.item_type import TypeRule
from watch.listing import Listing
from watch.sellers import seller_hash

logger = logging.getLogger(__name__)

# A gate that raises is recorded with this reason prefix, so an error can never be mistaken for a normal fail.
ERROR_REASON_PREFIX = "error: "
# The email footer tells these apart from other results by their reasons, so both files share the text.
UNKNOWN_SELLER_REASON = "seller unknown"
TRUSTED_SKIP_PREFIX = "trusted seller, skipped: "


@dataclass(frozen=True)
class GateResult:
    gate: str
    passed: bool
    reason: str
    error: bool = False

    def __post_init__(self):
        if not isinstance(self.gate, str) or re.fullmatch(r"[a-z][a-z0-9_]{0,39}", self.gate) is None:
            raise ValueError("gate must be a lowercase identifier of at most 40 characters")
        if type(self.passed) is not bool:
            raise ValueError("passed must be a bool")
        if not isinstance(self.reason, str) or not self.reason.strip() or len(self.reason) > 80:
            raise ValueError("reason must be non-blank and at most 80 characters")
        if type(self.error) is not bool:
            raise ValueError("error must be a bool")
        if self.error and (self.passed or not self.reason.startswith(ERROR_REASON_PREFIX)):
            raise ValueError("an error result must fail and its reason must start with 'error: '")
        if not self.error and self.reason.startswith(ERROR_REASON_PREFIX):
            raise ValueError("only an error result may have a reason starting with 'error: '")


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


@dataclass(frozen=True)
class PrefilterResult:
    with_bids: tuple[Listing, ...]
    zero_bid_count: int


def apply_bids_prefilter(listings: Iterable[Listing]) -> PrefilterResult:
    """Keep listings with bids (D28); zero-bid listings are only counted."""
    gate = BidsAboveZeroGate()
    kept = []
    zero_bid_count = 0
    for listing in listings:
        if gate.check(listing).passed:
            kept.append(listing)
        else:
            zero_bid_count += 1
    return PrefilterResult(tuple(kept), zero_bid_count)


def looks_womens(name: str) -> bool:
    text = unicodedata.normalize("NFKC", name).strip()
    return text == "女性用" or text.startswith("レディース") or text.startswith("女性")


class NotWomensGate:
    """Fails a listing with a configured women's category anywhere in its path (D32: IDs decide, names warn)."""

    name = "not_womens"

    def __init__(self, womens_category_ids):
        try:
            ids = frozenset(womens_category_ids)
        except TypeError as error:
            raise ValueError("womens_category_ids must be a collection of integers") from error
        if not ids or any(type(category_id) is not int for category_id in ids):
            raise ValueError("womens_category_ids must be a non-empty collection of integers")
        self._ids = ids
        # Each instance warns once per category ID; the pipeline builds a new instance per run.
        self._warned_ids = set()

    def check(self, listing: Listing) -> GateResult:
        entries = list(listing.category_path)
        if listing.category is not None:
            entries.append(listing.category)

        for entry in entries:
            if entry.id not in self._ids and entry.id not in self._warned_ids and looks_womens(entry.name):
                self._warned_ids.add(entry.id)
                # Only the ID is logged: never a title, auction ID, or category name.
                logger.warning(
                    "Category %s looks like a women's category but is not in the watch config", entry.id
                )

        # Path root first, then the leaf, so the ID nearest the root is reported.
        for entry in entries:
            if entry.id in self._ids:
                return GateResult(self.name, False, f"women's category {entry.id}")
        if not entries:
            return GateResult(self.name, True, "no category data")
        return GateResult(self.name, True, "not a women's category")


@dataclass(frozen=True)
class KeywordRule:
    keyword: str
    unless: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.keyword, str) or not self.keyword.strip():
            raise ValueError("keyword must be non-blank text")
        if not isinstance(self.unless, tuple):
            raise ValueError("unless must be a tuple")
        keyword_text = keywords.normalize_text(self.keyword)
        for exception in self.unless:
            if not isinstance(exception, str) or not exception.strip():
                raise ValueError("each exception must be non-blank text")
            # An exception that cannot contain a match could never apply, so it is a mistake.
            if keyword_text not in keywords.normalize_text(exception):
                raise ValueError("each exception must contain the keyword")


class NegativeKeywordsGate:
    """Fails a title containing a keyword unless every occurrence sits inside one of its exceptions (D33)."""

    name = "negative_keywords"

    def __init__(self, rules):
        if not isinstance(rules, tuple) or not all(isinstance(rule, KeywordRule) for rule in rules):
            raise ValueError("rules must be a tuple of KeywordRule values")
        self._rules = rules

    def check(self, listing: Listing) -> GateResult:
        text = keywords.normalize_text(listing.title)
        for rule in self._rules:
            exception_spans = [
                span for exception in rule.unless for span in keywords.keyword_spans(text, exception)
            ]
            for start, end in keywords.keyword_spans(text, rule.keyword):
                # An occurrence fully inside an exception does not count.
                if not any(a <= start and end <= b for a, b in exception_spans):
                    return GateResult(self.name, False, f"negative keyword {rule.keyword}")
        return GateResult(self.name, True, "no negative keyword")


class MinPriceGate:
    """Fails a listing whose current price is below the brand's minimum (D87)."""

    name = "min_price"

    def __init__(self, min_price_yen):
        if type(min_price_yen) is not int or min_price_yen < 1:
            raise ValueError("min_price_yen must be a positive integer")
        self._minimum = min_price_yen

    def check(self, listing: Listing) -> GateResult:
        passed = listing.price_yen >= self._minimum
        side = "at or above" if passed else "below"
        return GateResult(self.name, passed, f"¥{listing.price_yen:,}, {side} the ¥{self._minimum:,} minimum")


class NameMatchGate:
    """Fails a listing a name search found that is not clothing or does not name the brand (RC-29, D96).

    Loose on purpose: the name may be anywhere in the title, and a listing with the brand's Yahoo tag always passes.
    """

    name = "name_match"

    def __init__(self, yahoo_brand_id, brand_names, section_ids):
        self._names = tuple(keywords.compact_text(name) for name in brand_names)
        if not self._names or not all(self._names):
            raise ValueError("brand_names must be non-empty, and each needs a letter or digit")
        self._yahoo_brand_id = yahoo_brand_id
        self._section_ids = frozenset(section_ids)

    def check(self, listing: Listing) -> GateResult:
        if listing.yahoo_brand_id == self._yahoo_brand_id:
            return GateResult(self.name, True, "has the brand's Yahoo tag")
        if listing.category_path and not any(entry.id in self._section_ids for entry in listing.category_path):
            return GateResult(self.name, False, "outside the clothing sections")
        title = keywords.compact_text(listing.title)
        passed = any(name in title for name in self._names)
        return GateResult(self.name, passed, "brand name in the title" if passed else "brand name not in the title")


class CategoryMatchGate:
    """Fails a listing outside the brand's watched categories, even one with the brand's Yahoo tag (RC-30).

    Separate from name_match because the clothing sections there include jewelry and accessories.
    """

    name = "category_match"

    def __init__(self, category_ids):
        self._ids = frozenset(category_ids)

    def check(self, listing: Listing) -> GateResult:
        entries = list(listing.category_path)
        if listing.category is not None:
            entries.append(listing.category)
        if not entries:
            return GateResult(self.name, False, "no category data")
        passed = any(entry.id in self._ids for entry in entries)
        reason = "in a watched category" if passed else "outside the watched categories"
        return GateResult(self.name, passed, reason)


class PriceBidsGate:
    """Fails a listing whose current price and bid count fit none of the rules (RC-30, D97).

    Both limits of a rule are strict, and the buy-now price is never looked at.
    """

    name = "price_bids"

    def __init__(self, rules):
        self._rules = tuple(rules)  # (price above, bids above) pairs

    def check(self, listing: Listing) -> GateResult:
        price, bids = listing.price_yen, listing.bid_count
        for price_above, bids_above in self._rules:
            if price > price_above and bids > bids_above:
                reason = f"fits the rule: over ¥{price_above:,} with more than {bids_above} bids"
                return GateResult(self.name, True, reason[:80])
        noun = "bid" if bids == 1 else "bids"
        return GateResult(self.name, False, f"¥{price:,} with {bids} {noun} fits no rule"[:80])


class ItemTypeGate:
    """Records a listing's item type (RC-24c2b). It always passes: nothing is removed by type yet.

    It does not catch exceptions, so a rule that raises becomes a gate error like any other (D37).
    """

    name = "item_type"

    def __init__(self, rule: TypeRule):
        self._rule = rule

    def check(self, listing: Listing) -> GateResult:
        answer = self._rule.classify(listing)
        return GateResult(self.name, True, f"{answer.item_type or 'unsure'} ({answer.source})")


class BannedSellerGate:
    """Fails a listing from a banned seller, and one whose seller is not known (RC-30, D99)."""

    name = "banned_seller"

    def __init__(self, banned):
        self._banned = dict(banned)  # seller ID hash -> the config's note

    def check(self, listing: Listing) -> GateResult:
        # if Yahoo renames the seller field, every ban would otherwise stop working without a sign
        if listing.seller_id is None:
            return GateResult(self.name, False, UNKNOWN_SELLER_REASON)
        note = self._banned.get(seller_hash(listing.seller_id))
        if note is None:
            return GateResult(self.name, True, "seller not banned")
        return GateResult(self.name, False, f"banned seller: {note}")


class TrustedSellerGate:
    """Wraps a gate so that a trusted seller's listing passes it, and the reason says what was skipped (D99).

    A wrapper rather than leaving the gate out: the database requires a survivor to have passed every gate.
    never_skipped is a stricter gate that even a trusted seller must pass, such as the shared skip words (D104).
    It does not catch exceptions, because a bug must not be hidden.
    """

    def __init__(self, gate: Gate, trusted_hashes, never_skipped: Gate | None = None):
        self.name = gate.name  # the funnel, footer, and stored results must see the same gate
        self._gate = gate
        self._trusted = frozenset(trusted_hashes)
        self._never_skipped = never_skipped

    def check(self, listing: Listing) -> GateResult:
        result = self._gate.check(listing)
        if result.passed or result.error or listing.seller_id is None:
            return result
        if seller_hash(listing.seller_id) not in self._trusted:
            return result
        if self._never_skipped is not None and not self._never_skipped.check(listing).passed:
            return result
        return GateResult(self.name, True, (TRUSTED_SKIP_PREFIX + result.reason)[:80])


class StrictBrandGate:
    """Holds one brand's listings to that brand's rules when another brand's search finds them (RC-30, D99).

    A listing is that brand's by Yahoo's tag or its own section page, never by its title.
    gates are that brand's own, already carrying its trusted sellers' bypass.
    """

    name = "strict_brand"

    def __init__(self, brand_name, yahoo_brand_id, category_page_id, gates: Sequence[Gate]):
        self._brand_name = brand_name
        self._yahoo_brand_id = yahoo_brand_id
        self._category_page_id = category_page_id
        self._gates = tuple(gates)

    def _is_the_brands(self, listing: Listing) -> bool:
        if listing.yahoo_brand_id == self._yahoo_brand_id:
            return True
        entries = (*listing.category_path, listing.category)
        return self._category_page_id is not None and any(
            entry is not None and entry.id == self._category_page_id for entry in entries
        )

    def check(self, listing: Listing) -> GateResult:
        if not self._is_the_brands(listing):
            return GateResult(self.name, True, f"not a {self._brand_name} listing"[:80])
        # Judged as the brand's own page would show it, with its tag, so the title need not name the brand.
        # A copy, because the listing is frozen and this brand's other gates must see it unchanged.
        tagged = listing.model_copy(update={"yahoo_brand_id": self._yahoo_brand_id})
        # Every gate runs before any result is read, and none is caught here: one that raises makes this
        # gate an error in run_gates, so a bug can never look like a pass or an ordinary removal.
        results = [gate.check(tagged) for gate in self._gates]
        for result in results:
            if not result.passed:
                return GateResult(self.name, False, f"{self._brand_name} rule: {result.reason}"[:80])
        for result in results:
            # Store what the bypass skipped, with the brand's name first: the brand that found the listing may
            # not trust this seller itself, so its footer must not count this as its own trust.
            if result.reason.startswith(TRUSTED_SKIP_PREFIX):
                return GateResult(self.name, True, f"{self._brand_name} {result.reason}"[:80])
        return GateResult(self.name, True, f"fits the {self._brand_name} rules"[:80])


def run_gates(listings: Sequence[Listing], gates: Sequence[Gate]) -> tuple[ListingVerdict, ...]:
    names = [gate.name for gate in gates]
    if len(names) != len(set(names)):
        raise ValueError("gate names must be unique")

    verdicts = []
    for listing in listings:
        results = []
        for gate in gates:
            try:
                result = gate.check(listing)
            except Exception as error:
                # One bad listing must not stop the day (D37). Only the class name is kept,
                # because the exception message could carry a title.
                logger.warning("Gate %s raised %s on listing %s", gate.name, type(error).__name__, listing.auction_id)
                result = GateResult(
                    gate.name, False, (ERROR_REASON_PREFIX + type(error).__name__)[:80], error=True
                )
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
