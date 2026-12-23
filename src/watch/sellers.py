"""The one-way hash that lets the public config list sellers without naming them (RC-30)."""

import hashlib


def seller_hash(seller_id: str) -> str:
    """SHA-256 of the ID exactly as Yahoo writes it: upper and lower case are different sellers."""
    return hashlib.sha256(seller_id.encode("utf-8")).hexdigest()
