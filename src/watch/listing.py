"""Immutable, validated facts about one Yahoo listing."""

from datetime import datetime, timezone
import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints


def _valid_text(value: str) -> str:
    if not value.strip():
        raise ValueError("text must not be blank")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("text must be UTF-8 encodable") from error
    return value


def _strip_title(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("title must be text")
    return value.strip()


def _valid_auction_id(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9]+", value) is None:
        raise ValueError("auction ID must contain ASCII letters and digits only")
    return value


def _utc_datetime(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("datetime must include a timezone")
    return value.astimezone(timezone.utc)


NonBlankText = Annotated[
    str,
    StringConstraints(strict=True),
    AfterValidator(_valid_text),
]
Title = Annotated[NonBlankText, BeforeValidator(_strip_title)]
AuctionId = Annotated[NonBlankText, AfterValidator(_valid_auction_id)]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]
PositiveInt = Annotated[int, Field(strict=True, ge=1)]
UtcDatetime = Annotated[datetime, AfterValidator(_utc_datetime)]


def is_rating(value: str) -> bool:
    """A percentage from 0 to 100 in Yahoo's own form, such as 99.8%."""
    return re.fullmatch(r"[0-9]{1,3}(\.[0-9]{1,2})?%", value) is not None and float(value[:-1]) <= 100


class _ListingModel(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class Category(_ListingModel):
    id: int
    name: NonBlankText


class Listing(_ListingModel):
    auction_id: AuctionId
    url: NonBlankText
    title: Title
    bid_count: NonNegativeInt
    price_yen: PositiveInt
    buy_now_price_yen: PositiveInt | None
    is_fixed_price: bool | None
    is_fleamarket: bool
    end_time: UtcDatetime | None
    image_url: NonBlankText | None
    category: Category | None
    category_path: tuple[Category, ...]
    seller_id: NonBlankText | None
    seller_type: NonBlankText | None
    seller_rating: NonBlankText | None = None  # Yahoo's own text, such as 99.8%
    watch_count: NonNegativeInt | None
    yahoo_brand_id: PositiveInt | None = None  # the brand Yahoo files it under; None when the seller chose none
