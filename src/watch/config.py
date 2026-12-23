"""The watch config file: Pydantic models, a loader, and one error type (D14, D31, D32, D33)."""

from dataclasses import dataclass
from datetime import date
import hashlib
from pathlib import Path
import re
import tomllib
from types import MappingProxyType
from typing import Annotated
import unicodedata

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from pydantic_core import PydanticCustomError

from watch.item_type import ITEM_TYPES
from watch.keywords import compact_text, normalize_text

# Looked up at call time, so tests can point it at a temporary file (the db.CATALOG_PATH pattern).
CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "watches.toml"

# Every most-bid listing has 23000 in its path and every brand-branch listing has 23172,
# so either as a women's category would remove nearly everything.
_FORBIDDEN_CATEGORY_IDS = frozenset({23000, 23172})
_MAX_KEYWORD_LENGTH = 40  # keeps "negative keyword <keyword>" within GateResult's 80 characters
_MAX_REASON_LENGTH = 200


class WatchConfigError(ValueError):
    """The config file is missing, unreadable, not TOML, or invalid."""


def _located_error(*problems: tuple[tuple, str]) -> ValidationError:
    """A ValidationError whose problems point at an exact list position, such as unless[1].

    Pydantic merges it into the surrounding error, so the final location is the full path.
    The input is never included, so no config text is echoed.
    """
    return ValidationError.from_exception_data(
        "WatchConfig",
        [
            {"type": PydanticCustomError("config_value", message), "loc": loc, "input": None}
            for loc, message in problems
        ],
    )


def _list_to_tuple(value):
    # Strict mode rejects a list where a tuple is declared; only a real list is converted,
    # so every other type (a string, for example) still fails.
    return tuple(value) if isinstance(value, list) else value


def _checked_text(value: str) -> str:
    if not value.strip():
        raise ValueError("text must not be blank")
    # Edge whitespace (any str.isspace character, including U+3000) is a mistake: a keyword
    # that silently never matches is worse than an error (D48). Whitespace inside is fine.
    if value[0].isspace() or value[-1].isspace():
        raise ValueError("text must not start or end with whitespace")
    if any(unicodedata.category(character) == "Cc" for character in value):
        raise ValueError("text must not contain control characters")
    if len(value) > _MAX_KEYWORD_LENGTH:
        raise ValueError(f"text must be at most {_MAX_KEYWORD_LENGTH} characters")
    return value


def _checked_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("name must not be blank")
    return value


def _checked_reason(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("reason must not be blank")
    if len(value) > _MAX_REASON_LENGTH:
        raise ValueError(f"reason must be at most {_MAX_REASON_LENGTH} characters")
    return value


def _checked_brand_id(value: str) -> str:
    # The same rule as build_most_bid_url: non-empty ASCII digits.
    if not value or not value.isascii() or not value.isdigit():
        raise ValueError("Yahoo brand ID must be non-empty ASCII digits")
    return value


def _checked_category_id(value: int) -> int:
    if value in _FORBIDDEN_CATEGORY_IDS:
        raise ValueError("category ID is too broad: it would remove nearly every listing")
    return value


def _unique_ids(value: tuple[int, ...]) -> tuple[int, ...]:
    if len(value) != len(set(value)):
        raise ValueError("category IDs must not repeat")
    return value


def _checked_seller_hash(value: str) -> str:
    if re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("must be 64 lowercase hex characters, as printed by src/seller_hash.py")
    return value


def _checked_seller_note(value: str) -> str:
    # The repository is public, and a long unbroken run of letters and digits is probably a pasted seller ID.
    if re.search(r"[A-Za-z0-9]{20}", value):
        raise ValueError("note must not contain 20 or more letters and digits in a row")
    return value


def _checked_type_words(value: dict) -> MappingProxyType:
    # Checked here as one whole, not word by word, so that every problem is reported at once.
    problems = []
    seen = set()  # across all types: a word under two types could never name either
    for item_type, words in value.items():
        if item_type not in ITEM_TYPES:
            problems.append(((item_type,), f"not an item type; use {', '.join(ITEM_TYPES)}"))
        for index, word in enumerate(words):
            try:
                _checked_text(word)
            except ValueError as error:
                problems.append(((item_type, index), str(error)))
                continue
            text = normalize_text(word)
            if text in seen:
                problems.append(((item_type, index), "type words must not repeat, also not under another type"))
            seen.add(text)
    if problems:
        raise _located_error(*problems)
    return MappingProxyType(value)  # read-only, like the rest of a frozen config


StrictText = Annotated[str, StringConstraints(strict=True)]
KeywordText = Annotated[StrictText, AfterValidator(_checked_text)]
CategoryId = Annotated[int, Field(strict=True, ge=1), AfterValidator(_checked_category_id)]
CategoryIds = Annotated[tuple[CategoryId, ...], BeforeValidator(_list_to_tuple), AfterValidator(_unique_ids)]
# Any section may be listed here, even the broad ones that would be a mistake as a women's category.
SectionId = Annotated[int, Field(strict=True, ge=1)]
SectionIds = Annotated[tuple[SectionId, ...], BeforeValidator(_list_to_tuple), AfterValidator(_unique_ids)]
BrandKey = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]{0,39}$")]
TypeWords = Annotated[
    dict[StrictText, Annotated[tuple[StrictText, ...], BeforeValidator(_list_to_tuple)]],
    AfterValidator(_checked_type_words),
]


class _ConfigModel(BaseModel):
    # extra="forbid" turns a typo such as "negative_keyword" into an error instead of "no keywords".
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class NegativeKeyword(_ConfigModel):
    keyword: KeywordText
    unless: Annotated[tuple[KeywordText, ...], BeforeValidator(_list_to_tuple)] = ()
    reason: Annotated[StrictText, AfterValidator(_checked_reason)]
    added: date

    @model_validator(mode="after")
    def _check_exceptions(self):
        # The same comparison as KeywordRule in watch/gates.py (normalize_text on both sides, no strip),
        # so a config that loads can always build its gates.
        keyword = normalize_text(self.keyword)
        seen = set()
        problems = []
        for index, exception in enumerate(self.unless):
            text = normalize_text(exception)
            if text == keyword:
                problems.append((("unless", index), "an exception equal to the keyword would cancel every match"))
            elif keyword not in text:
                problems.append((("unless", index), "an exception must contain the keyword"))
            if text in seen:
                problems.append((("unless", index), "exceptions must not repeat"))
            seen.add(text)
        if problems:
            raise _located_error(*problems)
        return self


def _repeated_keywords(rules: tuple[NegativeKeyword, ...]) -> list[tuple[tuple, str]]:
    # No strip: the same comparison the gate makes (an NFKC edge space is a real difference).
    texts = [normalize_text(rule.keyword) for rule in rules]
    return [
        (("negative_keywords", index, "keyword"), "keywords must not repeat")
        for index, text in enumerate(texts)
        if text in texts[:index]
    ]


class SellerEntry(_ConfigModel):
    id_sha256: Annotated[StrictText, AfterValidator(_checked_seller_hash)]
    # KeywordText's limit of 40 characters keeps "banned seller: <note>" within GateResult's 80
    note: Annotated[KeywordText, AfterValidator(_checked_seller_note)]
    added: date


Sellers = Annotated[tuple[SellerEntry, ...], BeforeValidator(_list_to_tuple)]


def _repeated_sellers(loc: tuple, sellers: tuple[SellerEntry, ...]) -> list[tuple[tuple, str]]:
    hashes = [seller.id_sha256 for seller in sellers]
    return [
        ((*loc, index, "id_sha256"), "sellers must not repeat")
        for index, digest in enumerate(hashes)
        if digest in hashes[:index]
    ]


class PriceBidRule(_ConfigModel):
    """One way to pass: a current price over price_above_yen with more than bids_above bids (RC-30, D97)."""

    price_above_yen: Annotated[int, Field(strict=True, ge=0)]
    bids_above: Annotated[int, Field(strict=True, ge=0)]


class NotWomensConfig(_ConfigModel):
    category_ids: Annotated[CategoryIds, Field(min_length=1)]


class ClothingConfig(_ConfigModel):
    section_ids: Annotated[SectionIds, Field(min_length=1)]


class BrandConfig(_ConfigModel):
    name: Annotated[StrictText, AfterValidator(_checked_name)]
    yahoo_brand_id: Annotated[StrictText, AfterValidator(_checked_brand_id)]
    # Texts to search for across all of Yahoo, on top of the brand page (RC-27, RC-28).
    name_searches: Annotated[tuple[KeywordText, ...], BeforeValidator(_list_to_tuple)] = ()
    womens_category_ids: CategoryIds = ()
    negative_keywords: Annotated[tuple[NegativeKeyword, ...], BeforeValidator(_list_to_tuple)] = ()
    min_price_yen: Annotated[int, Field(strict=True, ge=1)] | None = None  # None means no minimum (D87)
    trusted_sellers: Sellers = ()  # their listings skip this brand's gates (RC-30, D99)
    category_page_id: SectionId | None = None  # read this section's page instead of the Fashion brand page
    only_category_ids: SectionIds = ()  # when given, a listing must be in one of these
    # a listing must fit at least one of these, if there are any
    price_bid_rules: Annotated[tuple[PriceBidRule, ...], BeforeValidator(_list_to_tuple)] = ()
    strict_everywhere: Annotated[bool, Field(strict=True)] = False  # other brands must respect these rules too
    # The brand's model names that always mean one item type (RC-24c2b).
    # A factory, because Pydantic copies a plain default and a read-only mapping cannot be copied.
    type_words: TypeWords = Field(default_factory=lambda: MappingProxyType({}))

    @model_validator(mode="after")
    def _check_texts_are_unique(self):
        problems = []
        searches = [normalize_text(text) for text in self.name_searches]
        for index, text in enumerate(searches):
            if text in searches[:index]:
                problems.append((("name_searches", index), "name searches must not repeat"))
            if not compact_text(text):
                problems.append((("name_searches", index), "a name search needs a letter or digit"))
        if searches and not compact_text(self.name):
            problems.append((("name",), "the name of a brand with name searches needs a letter or digit"))
        problems += _repeated_keywords(self.negative_keywords)
        problems += _repeated_sellers(("trusted_sellers",), self.trusted_sellers)
        rules = [(rule.price_above_yen, rule.bids_above) for rule in self.price_bid_rules]
        for index, pair in enumerate(rules):
            if pair in rules[:index]:
                problems.append((("price_bid_rules", index), "price and bid rules must not repeat"))
        # one limit or the other, so there is never a question of which applies
        if rules and self.min_price_yen is not None:
            problems.append((("price_bid_rules",), "a brand may have min_price_yen or price_bid_rules, not both"))
        # otherwise the brand's own page would find listings that its own category limit then removes
        if self.category_page_id is not None and self.category_page_id not in self.only_category_ids:
            problems.append((("category_page_id",), "must also be listed in only_category_ids"))
        if self.strict_everywhere and not (self.only_category_ids or rules):
            problems.append((("strict_everywhere",), "needs only_category_ids or price_bid_rules to be strict about"))
        if problems:
            raise _located_error(*problems)
        return self


class WatchConfig(_ConfigModel):
    not_womens: NotWomensConfig
    clothing: ClothingConfig | None = None  # required when a brand has name searches (RC-29)
    brands: dict[BrandKey, BrandConfig]
    banned_sellers: Sellers = ()  # one list for every brand (D99)
    # things nobody wants from any brand, such as socks (D104)
    negative_keywords: Annotated[tuple[NegativeKeyword, ...], BeforeValidator(_list_to_tuple)] = ()

    @model_validator(mode="after")
    def _check_brands(self):
        problems = []
        if not self.brands:
            problems.append((("brands",), "at least one brand is required"))
        if self.clothing is None and any(brand.name_searches for brand in self.brands.values()):
            problems.append((("clothing",), "section_ids is required when a brand has name_searches"))
        problems += _repeated_sellers(("banned_sellers",), self.banned_sellers)
        banned = {seller.id_sha256 for seller in self.banned_sellers}
        problems += _repeated_keywords(self.negative_keywords)
        shared_keywords = {normalize_text(rule.keyword) for rule in self.negative_keywords}
        general_ids = set(self.not_womens.category_ids)
        names = set()
        brand_ids = set()
        strict_keys = [key for key, brand in self.brands.items() if brand.strict_everywhere]
        for key in strict_keys[1:]:
            problems.append((("brands", key, "strict_everywhere"), "only one brand may set strict_everywhere"))
        for key, brand in self.brands.items():
            if brand.name in names:
                problems.append((("brands", key, "name"), "brand names must be unique"))
            names.add(brand.name)
            if brand.yahoo_brand_id in brand_ids:
                problems.append((("brands", key, "yahoo_brand_id"), "Yahoo brand IDs must be unique"))
            brand_ids.add(brand.yahoo_brand_id)
            for index, seller in enumerate(brand.trusted_sellers):
                if seller.id_sha256 in banned:
                    problems.append(
                        (("brands", key, "trusted_sellers", index, "id_sha256"), "seller is also in banned_sellers")
                    )
            for index, rule in enumerate(brand.negative_keywords):
                if normalize_text(rule.keyword) in shared_keywords:
                    problems.append(
                        (("brands", key, "negative_keywords", index, "keyword"),
                         "keyword is already in the shared negative_keywords")
                    )
            for index, category_id in enumerate(brand.womens_category_ids):
                if category_id in general_ids:
                    problems.append(
                        (("brands", key, "womens_category_ids", index), "ID is already in not_womens.category_ids")
                    )
        if problems:
            raise _located_error(*problems)
        return self


@dataclass(frozen=True)
class LoadedWatchConfig:
    config: WatchConfig
    sha256: str  # ties a recorded run (RC-24b2) to the exact bytes that produced it
    path: Path


def _hide_ids(text: str) -> str:
    """Blank out anything as long as a seller ID, which must never reach a log or the screen (RC-30)."""
    return re.sub(r"[A-Za-z0-9]{20,}", "(hidden)", text)


def _location(loc: tuple) -> str:
    text = ""
    for part in loc:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            # an unknown key's name is whatever was typed, so it can be a pasted seller ID
            name = _hide_ids(str(part))
            text += f".{name}" if text else name
    return text


def load_watch_config(path=None) -> LoadedWatchConfig:
    """Read, hash, parse, and validate the config; every failure is a WatchConfigError.

    Errors about the file's content are raised "from None": a traceback would print the original error too,
    and that one quotes the text that was typed.
    """
    path = Path(CONFIG_PATH if path is None else path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError as error:
        raise WatchConfigError(f"Watch config not found at {path}") from error
    except OSError as error:
        raise WatchConfigError(f"Watch config at {path} could not be read ({type(error).__name__})") from error

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise WatchConfigError(f"Watch config at {path} is not valid UTF-8") from error
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise WatchConfigError(f"Watch config at {path} is not valid TOML: {_hide_ids(str(error))}") from None

    try:
        config = WatchConfig.model_validate(data)
    except ValidationError as error:
        # Only each problem's location and message: the input is left out so no keyword text is echoed.
        lines = [f"- {_location(problem['loc'])}: {problem['msg']}" for problem in error.errors(include_input=False)]
        raise WatchConfigError(f"Watch config at {path} is invalid:\n" + "\n".join(lines)) from None
    return LoadedWatchConfig(config, hashlib.sha256(raw).hexdigest(), path)
