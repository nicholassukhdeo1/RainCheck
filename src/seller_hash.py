"""Turn a Yahoo seller page address into a config entry for banned_sellers or trusted_sellers (RC-30).

The address is asked for at a prompt, not taken as an argument, so it does not stay in the shell's history.
No message contains the address or the ID, and nothing goes over the network.
"""

from datetime import date
import re

from watch.sellers import seller_hash

# At least 20 characters, because a shorter ID could be guessed from its hash. A query string is ignored.
_ADDRESS = re.compile(r"https://auctions\.yahoo\.co\.jp/seller/([A-Za-z0-9]{20,})/?(?:\?[^\s#]*)?")


def main(argv=None) -> int:
    try:
        text = input("Seller page address: ")
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 1
    except (EOFError, UnicodeDecodeError):
        text = ""
    match = _ADDRESS.fullmatch(text.strip())
    if match is None:
        # the input is never repeated, so an ID cannot end up in a copied error message
        print(
            "Error: that is not a seller page address. It must look like "
            "https://auctions.yahoo.co.jp/seller/<ID>, with an ID of at least 20 letters and digits."
        )
        return 1
    print(f'id_sha256 = "{seller_hash(match.group(1))}"')
    print('note = "describe without naming the seller"')
    print(f"added = {date.today().isoformat()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
