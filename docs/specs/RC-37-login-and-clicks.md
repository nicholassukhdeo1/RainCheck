# RC-37: A login page, and 3 clicks per user

**Status:** Approved on 2026-12-25
**Backlog item:** RC-37, which `docs/BACKLOG.md` gets with the first pull request

## Summary

The local website opens on a white page that asks for an email and a password, and sends no listing before a correct login.
A normal user can have at most 3 listings open at a time, and a click comes back when the auction of a listing they opened ends.
Nick's own account is an admin without a limit.

## Motivation

The listings are great deals, and nobody should hog them to resell.
Today nothing on the website asks who you are (the comment at `ADDRESS` in `src/website_server.py` says so), so nothing can be counted per person.

This is built on the Mac first, as the ground for a public website later.
It replaces D109 of RC-34, which had chosen no accounts.

## Decisions already made

| | Decision |
| --- | --- |
| D128 | Users are recognized by an email account, not only by a browser cookie |
| D129 | Built now, on the Mac; a public website comes later |
| D130 | Every link to Yahoo counts, the seller link too; links inside RainCheck and the listings on `/sold` are free |
| D131 | A listing's photo and its seller link share one click; opening again is free; the click returns when that auction ends |
| D132 | A white page with only `email` and `password`; they fade out, the screen is white for a moment, and the listings fade in; Nick is an admin without a limit or a label |
| D133 | Accounts live in the local SQLite database, without Supabase; the login stays replaceable |
| D134 | A login lasts 30 days in that browser |
| D138 | A photo of a hand shows 3, 2, 1, or 0 fingers, without words, 140 pixels tall, and bounces around like the DVD logo (replaces the hand of D135) |
| D136 | A normal user sees only the first 3 characters of a seller's name, then asterisks, until they open that listing |

## Scope

**In scope:** accounts made by a command on the Mac, the login page, sessions, the fades, the limit of 3, and the bouncing hand.

**Out of scope:**

- A sign-up page, any email, a password reset, and hosting.
- Supabase or another login service.
- Changing an account's kind; remove it and add it again.
- Any change to the daily email, the gates, the nightly lookup's choice of pages, or the rules of the price update.
- Stopping a person from finding a listing on Yahoo without us; see "What the limit cannot do".

## Pull requests

| Piece | Content | Live after it | Database upgrade |
| --- | --- | --- | --- |
| **RC-37a** | Schema version 12, the account command, the login page, sessions, and `log out` | Every page needs a login; no fades yet; only admin accounts can be made | Version 11 to 12 |
| **RC-37b** | The fades | Nick sees the login as in the preview | None |
| **RC-37c** | Normal accounts, the limit of 3, and the hand | Nick can try the 3 clicks with a second account | None |

RC-37c is built in two pull requests, so that each can be read in one sitting:
**RC-37c1** is the limit, normal accounts, the references, and the hidden names (criteria 31 to 47 and 57 to 59), and **RC-37c2** is the hand (criteria 48 to 54, except that c1 already checks 54).
`/status` gives `clicks` and `opened` from c1 on, and until c2 a normal user reads the number only at 0 clicks.

RC-37b and RC-37c each need only RC-37a, but both change `src/watch/website.py`, so they are built one after the other.
RC-37a creates every table at once, so that the database is upgraded once.
It refuses to make a normal account, because such an account would have no limit until RC-37c.

## Design: accounts and login (RC-37a)

### The account command

`src/website_accounts.py` is run on the Mac, from the main checkout:

```bash
.venv/bin/python src/website_accounts.py add user@example.com --admin
.venv/bin/python src/website_accounts.py add user@example.com
.venv/bin/python src/website_accounts.py password user@example.com
.venv/bin/python src/website_accounts.py remove user@example.com
```

- `add` and `password` ask for the password twice with `getpass`, which does not show it.
  There is no option for it, because a command's arguments stay in the shell's history and in the list of running programs.
- If the terminal cannot hide the typing, the command stops instead of showing it.
- A password has 12 to 200 characters.
- An email is trimmed and stored in lowercase, so `User@Example.com` is the same account.
- A value without `@` is refused, without repeating it, because it may be a password typed in the wrong place.
- `password` also ends every session of that account.
- `remove` deletes the account with its sessions and clicks.
- An unknown or already used email, two different passwords, or a database at another version prints one `Error:` line, exits with 1, and changes nothing.

### Passwords

Only a salted `hashlib.scrypt` hash is stored, from Python's standard library, so there is no new dependency.
The settings are `n=2**17, r=8, p=1` with 16 random bytes of salt.
One check takes about 0.17 seconds and 128 MB on this Mac (measured on 2026-12-25), which nobody notices once a month but which slows down guessing.
The settings are stored inside the hash text, so they can be raised later without breaking old passwords.
Checks run one at a time, so many requests cannot fill the memory.

Everything about passwords is in `src/website_accounts.py`, and the server only calls `check_login(email, password)`.
A login service can later replace that one function, while sessions and clicks keep pointing to `website_users.id`.

### Sessions

A correct login makes a random token of 32 bytes (`secrets.token_urlsafe`).
The browser gets the token, and the database stores only its SHA-256 hash, so a copied database lets nobody in.
A fast hash is fine here, because a random token cannot be guessed as a password can.

```text
Set-Cookie: raincheck_session=<token>; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax
```

- `HttpOnly`: no script can read it.
- `SameSite=Lax`: a request that another website sends does not carry it, except when you follow a link here.
  `Strict` would show the login page to a logged-in user who follows a link, and no `GET` here changes anything, so `Lax` is enough.
- There is no `Secure`: the page is plain `http`, and not every browser accepts such a cookie on `http://127.0.0.1`.
  The public version must use `https` and add it.
- A cookie does not belong to one port, so another program on `127.0.0.1` that you open in the same browser receives it too.
  That is accepted on one's own Mac.

A session ends 30 days after the login, whether it is used or not, so reading a page never writes to the database.
The server checks the time itself and does not rely on the browser.
It also ends at `log out`, at a password change, and when the account is removed.
Each login deletes sessions that are over, and the browser's earlier one.

### What needs a session

The session is checked before anything else is read or looked at.

| Request | Without a session | With one |
| --- | --- | --- |
| `GET /` | 200, the login page | The listings |
| `GET /sold`, with any query | 303 to `/` | As today |
| `GET /listings`, `GET /status`, `POST /update` | 401, with no data | As today |
| `POST /login` | Checks the login | The same, and replaces the session |
| `GET /login` | 303 to `/` | 303 to `/` |
| `POST /logout` | 303 to `/` | Ends the session, then 303 to `/` |
| `POST /open` (RC-37c) | 303 to `/` | See RC-37c |
| `GET /tab-picture.png` (D137) | The picture in the browser tab | The same |
| Anything else | 404 | 404 |

- `Host` is checked for every request and `Origin` for every `POST`, as today, so another website can neither log anybody in or out nor spend a click.
- The forms send `application/x-www-form-urlencoded`, at most 4,096 bytes, with each expected field exactly once.
  Anything else gives 400, or 413 when it is too long.
- An open tab whose session has ended gets 401 at its next request, and its script then loads `/`, which shows the login page.
- After the login, everything is as today for the admin, with real links.
- Opening the page starts a price update for every logged-in user alike.
  The waiting rules already allow one for everybody together about every 30 minutes, so more visitors do not mean more requests to Yahoo.
  The login page starts none.

### The login page

A white page with only `email` and `password` in the center, one above the other, in the page's font at 12 pixels.
They are the placeholders of two fields with the thin gray border of the order menu, as in the preview that the user saw, and each field also has its name for a screen reader.

- Enter submits.
  Browsers do that for two fields only when the form has a submit button, so there is one, named `log in`, which is invisible until the Tab key reaches it.
- The browser may fill in both fields (`autocomplete="username"` and `"current-password"`).
- The page does not say how many listings there are, when prices were read, or who has an account.
- The browser tab says `RainCheck`, as today.

| Situation | Status | Line under the fields |
| --- | --- | --- |
| Wrong password, unknown email, or an empty field | 401 | `wrong email or password` |
| Too many tries | 429 | `too many tries. wait 15 minutes.` |

Both fields are empty again, so nothing that was typed is ever written into a page.

**Same answer, same time:** for an unknown email the server checks the password against a fixed made-up hash with the same settings.
So both cases do the same slow work and send the same bytes.

**Limited tries:** after 10 wrong logins within 15 minutes, every login gets 429, also a correct one, without checking the password.
It works again when fewer than 10 of them are less than 15 minutes old.
The count is one number for everybody, in the server's memory, because every visitor here has the address `127.0.0.1`.
A restart of the server clears it.
Browsers that are already logged in are not affected.

### Logging out

`log out` stands below the last listing, at the left, in the blue of the links, on both pages.
The first line has no room for it at 375 pixels, and with 30 days it is rarely needed.
It is a button in a small form, because no `GET` changes anything here.

### The security policy

`form-action` changes from `'none'` to `'self'`, which the login and `log out` need.
`img-src` gets `'self'` for the picture in the browser tab (D137).
Everything else stays: scripts and the style only by hash, `connect-src 'self'`, listing photos only from Yahoo's photo host, no frames.
No page uses a `style="..."` attribute or a script inside a tag, because the policy blocks both.

### When the database cannot be read

This includes a database that is not at version 12 yet.
The server cannot know who asks, so `/` and `/sold` answer 503 with `The listings could not be read.` or `The sold listings could not be read.`, as today, without the login form.
The other requests that need the database answer 503, also `POST /login`.
The log names only the class of the error.
The nightly job refuses such a database exactly as it does now.

## Design: the fades (RC-37b)

### Why the page loads again after the login

The login page asks the server in the background, fades out, and then loads `/`, instead of putting the listings into itself.
Both pages are white at that moment, so nobody sees the change.
Each page keeps only its own script, and the login page never has to hold listings.

### What happens

| Time | On the screen |
| --- | --- |
| 0 s | The server has said that the login is correct |
| 0 to 0.6 s | `email` and `password` fade out |
| 0.6 s | The browser loads `/`, which starts white |
| From 1.0 s | The listings fade in over 1.2 s, as soon as the first photos are there |

- The listings page stays white for at least 0.4 s.
- "The first photos" are those inside the window.
  One that failed counts as done.
- The white screen ends 3 s after the page began to load, whatever the photos do.
- A wrong login fades nothing; the line of the table above appears.
  Without an answer from the server, or with one that is neither the redirect nor a login page (such as a 503), the line is `no answer. try again.`
  The same line and the fields come back when the listings have not begun to arrive 10 s after the fade, for example because the loading was stopped.
- **Only a login fades.**
  Opening, reloading, or returning to the page while logged in shows the listings at once, because Nick opens it several times a day.

### How

- The login script catches the form's submit, sends the same fields with `fetch` and `redirect: "manual"`, and treats the redirect as "correct".
  The server therefore gives one answer, with and without the script.
- It leaves a note in `sessionStorage` and replaces the page, so the Back button does not lead to the login page.
- A small script in the head of the listings page takes the note away and hides the page before anything is drawn.
  It has its own timer, so an error in the page's main script cannot leave the screen white.
- Without the note, for example when the browser blocks its storage, the listings show at once.
- **Without JavaScript** the form submits normally and the listings show at once.
- **With `prefers-reduced-motion: reduce`** nothing fades, in either direction, and the login leaves for `/` at once, without the 0.6 s.
- The two new scripts are constants of their own, and the security policy names their hashes.

## Design: 3 clicks (RC-37c)

### What a normal user's page contains

A normal user's page has no address of a Yahoo listing or seller, no auction ID, and no seller ID, anywhere: not in an attribute, the script, the hover text, or the answers of `/listings` and `/status`.

- The photo and the seller are buttons that look exactly like today's links.
  A photo or a seller that is not a link today is not a button either.
- All buttons belong to one hidden form, which sends `POST /open` into a new tab without access to ours (`target="_blank" rel="noopener"`).
  The button's name says `photo` or `seller`, and its value is the listing's reference.
- **The reference** is the first 32 hex digits of an HMAC-SHA256 of the auction ID, with a random key of that account (`website_users.link_key`).
  The key never leaves the database.
  A plain hash would not do, because auction IDs are short enough to try them all.
  The reference stays the same through reloads, price updates, and restarts, needs no table, and is worthless for another account.
- A listing that the user has opened carries the line `opened` below the seller, so that they see what is free to open again.

**What opening a listing reveals (D136).**

| | Before the user opens it | While their click on it is held |
| --- | --- | --- |
| The seller's name | Its first 3 characters and 8 asterisks, such as `exa********` | The full name |
| The text when the pointer is over the title, and the photo's alt text | Our short title | The seller's full original title |

- There are always 8 asterisks, so neither the length of a name nor a name of 3 characters or fewer is given away.
- The number of reviews and the rating stay visible, so that a user can judge a seller before spending a click.
- The server leaves the full name and title out of the page, so they are not in its source either.
- Both appear without a reload, because `/status` gives them for opened listings.
- A name that Yahoo itself shortens stays as Yahoo gives it, also after opening.
- A name of 1 to 3 characters shows whole before its 8 asterisks, and nobody can tell that it is whole.
- When a listing has no short title, because its brand has no settings, a normal user reads `untitled` until they open it.
- When a click comes back while the page is open, a name and title that were already shown may stay until the next load.
- The admin always sees both in full.

The admin's page keeps its real links and does not change.

### Opening a listing

`POST /open` does this in order:

1. Check `Host`, `Origin`, the session, and the form.
2. Find the listing among those that the page would show now, by its reference.
3. Build the address with the checks of today: `safe_listing_url` for the photo, and the rule for a seller link for the seller.
4. Spend the click in one database transaction.
5. Answer 303 to that address.

| Case | Answer |
| --- | --- |
| The user holds a click on this listing already | 303, and nothing is spent |
| Fewer than 3 clicks are held | One is spent, then 303 |
| 3 are held | 403, `0 clicks. one comes back when an auction you opened ends.` and a link to the listings |
| The listing has left the page (15 minutes after its end), or has no safe address, or the reference is unknown | 404, `this listing is no longer here.` and nothing is spent |
| The database cannot be used | 503, and no redirect |
| An admin | 404, because their page has no such buttons |

**Why POST and not a link:** browsers and extensions may load links ahead of time, and any website can point an image at an address here.
Both send only a `GET`, which gives 404 on `/open` and spends nothing.
A `POST` from another website fails the `Origin` check, and does not carry the cookie either.
This also keeps the rule of RC-34 that no `GET` changes anything.
The cost is that a normal user cannot copy a listing's address with a right click.

**Two tabs at once** cannot make 4: the transaction takes SQLite's write lock (`BEGIN IMMEDIATE`) before it counts.
The second one waits, then counts the first one's click.

**The security policy:** some browsers apply `form-action` also to the redirect that answers a form.
So it becomes `form-action 'self' https://auctions.yahoo.co.jp https://paypayfleamarket.yahoo.co.jp`.
The verifier must open a photo and a seller in Chrome and in Safari before the merge.
If Yahoo itself redirects further and a browser blocks that, step 5 answers instead with a small page that goes on by `<meta http-equiv="refresh">`, which that rule does not cover.

### When a click comes back

Each click row stores one moment, `returns_at`, and the click is held while the current time is before it.
Nothing has to run for it to come back: the time passes, and the next count is lower.

| What is known | `returns_at` |
| --- | --- |
| The auction's end time | 15 minutes after it, the moment at which the listing leaves the page |
| No end time | 7 days after the listing was last read |
| An end time more than 30 days after the last read, which must be an error | 30 days after the last read |
| That moment has already passed when the user opens the listing, because nothing has read it for so long | The 7 or 30 days count from the opening |

So a click that is spent is always held for a while, and no listing opens for free.
The moment is worked out from the stored listing inside the transaction that spends the click, so a check that moves the end time at the same moment is never missed.

The 15 minutes are the margin of today's page: a late bid extends an auction, so at the planned end nobody knows yet whether it is over.

| What happens later | The click |
| --- | --- |
| A daily check or price update reads a new end time | Every click on that auction gets the new `returns_at`, in the same transaction |
| A late extension is found after the click came back, within a day | It is held again, because the auction is known to be open |
| The listing becomes `uncertain`, no longer passes, or its brand leaves the config | Nothing changes; the stored time still counts |
| The nightly lookup learns that the auction is over, sold or not | The click comes back at once, in the same transaction |
| The Mac is off, or no job runs for weeks | It still comes back at its stored time |

So an auction that ends **early** gives the click back that night, when the lookup reads its page, and at its planned end at the latest.
RainCheck cannot know it sooner, because Yahoo is asked only by these jobs.

A click that is held again can bring a user to 4 held listings.
They then have 0 clicks, never a negative number, and lose nothing that they opened.

A click row is deleted when its user opens something more than a day after it came back.

### The hand (D138)

A cut-out photo of a hand bounces around like the DVD logo and shows 3, 2, 1, or 0 fingers for the clicks that are left.
It has no words, and it replaces the hand of D135.

- **Pictures:** four PNG files with a transparent background, `hand3.png` to `hand0.png`, 250 by 440 pixels each, with the wrist at the bottom edge, so the hand does not jump when the number changes.
  They are paid for, and the user confirmed that they may be in this public repository (D139).
  Without one of the files the page shows no hand, while the limit works all the same.
- **Serving:** our own server sends them at four fixed addresses, only with a session, and never builds a file's path from the address.
  The security policy's `img-src` has `'self'` since the tab picture (D137).
  All four are loaded with the page, so that the hand never disappears while it changes.
- **Size:** 140 pixels tall on every screen, also at 375 pixels, and so about 80 wide.
  The height is one constant, `HAND_HEIGHT`.
- **Movement:** 75 pixels per second sideways and 58 up and down, in straight lines, turning around at the edges of the window.
  A script does it, because the style can only fix how long a crossing takes, and the hand would then be faster on a wide screen than on a phone.
  It uses `requestAnimationFrame`, moves by the time since the last frame (at most 0.1 s, so it does not jump after the tab was hidden), and keeps the hand inside a window that was made smaller.
- **How that fits the security policy:** the script sets only `element.style.transform`, which the policy allows.
  This was checked on 2026-12-25 in Chrome with a policy of style and script hashes: `element.style.transform` worked, while a `style="..."` attribute, in the page or set with `setAttribute`, was blocked and reported.
  The size and the resting place are in the page's one style.
- **It blocks nothing:** it has `position: fixed` and `pointer-events: none`, so clicks reach what is below it.
  It always lies inside the window, so the page never scrolls sideways, and it covers the menu only while it passes.
- **Without the script, or with `prefers-reduced-motion: reduce`,** it stands still in the bottom right corner, where the style puts it.
- **Screen readers** get one image named `3 clicks`, `2 clicks`, `1 click`, or `0 clicks`, because they cannot see the fingers.
  It is not a live region, so it is read once, where it stands, and never announces itself.
  The script changes the name together with the picture.
- The price update keeps it when it replaces the listings, and it is not a `div`, because the page's script treats every `div` as a listing.
- Only the page of open listings has it, because nothing on `/sold` costs a click.
  The admin's page does not contain it.

**The number stays right without a reload.**
For a normal user, `/status` and the answer of `/update` also give `clicks` (the number left) and `opened` (the references of opened listings, each with the seller's full name and the original title).
The page asks for it one second after a listing was opened, when its tab is shown again, and once a minute, and then changes the hand, the `opened` lines, and the names and titles.
This reads only our own database and never starts a price update.

**At 0 clicks** the page also says `0 clicks. one comes back when an auction you opened ends.` above the listings.
Browsing, the menu, `/sold`, and opened listings work as before, and opening another listing shows the page of the 403 row above.

### What the limit cannot do

It makes hogging harder, but it does not make it impossible.

- A normal user still sees the photo, short title, price, bids, end time, and the seller's number of reviews, and can search Yahoo for them.
- After a click they know the seller's name, and can look up the seller's other auctions on Yahoo.
- The photo comes from Yahoo's address.
  It holds no auction ID, but it can hold a code that is the same for all photos of one seller.
- One click on a seller opens Yahoo's page with all of that seller's auctions, which may include others from our page.
- The sold page links to Yahoo's pages too, and those lead to their sellers.
- Whoever can use this Mac's files can read the database directly.

**Left for the public version:** `https` and the `Secure` cookie, serving photos from our own address, a limit of tries per visitor, stopping one person from having several accounts, a password reset, and deciding what a stranger may see at all.

## Files touched

| File | Piece | Change |
| --- | --- | --- |
| `src/schema.sql`, `src/db.py` | a | Version 12, accounts, and sessions |
| `src/db.py` | c | Spending a click, counting, and moving or ending `returns_at` in the existing saves |
| `src/website_accounts.py` (new) | a, c | Password hashes, `check_login`, and the command; normal accounts with RC-37c |
| `src/website_server.py` | a, b, c | The session check, the forms, the cookie, the limit of tries, `/open`, and the policy |
| `src/watch/website.py` | a, b, c | The login page, `log out`, the fade scripts, the buttons, the place of the hand, and the rule for `returns_at` |
| `src/watch/hand.py` (new), `src/watch/hand0.png` to `hand3.png` (new) | c | The hand, its style, its script, and its four pictures |
| `docs/aws-operations.md` | a | Also empty the three new tables in the copy that is uploaded |
| `README.md`, `docs/database.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md` | a, b, c | Version 12, the upgrade, the command, and the limit |
| `docs/specs/RC-34-website.md` | a, c | Its block of CSS, which a test compares with the page |
| Tests, `tests/tools/build_bench_db.py` | a, b, c | See the test plan |

`src/local_runner.py`, `src/watch_run.py`, and `src/seller_lookup.py` do not change.

## Schema changes and migration (RC-37a)

Version 12 only creates three tables, so no existing value changes:

```sql
-- website_users: who may log in (RC-37). Emails and password hashes; never logged or printed.
-- link_key is secret: it makes the references that stand for auction IDs on a normal user's page.
CREATE TABLE website_users (
    id             INTEGER PRIMARY KEY,
    email          TEXT NOT NULL UNIQUE CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)),
    password_hash  TEXT NOT NULL,
    is_admin       INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    link_key       BLOB NOT NULL CHECK (typeof(link_key) = 'blob' AND length(link_key) = 32),
    created_at     TEXT NOT NULL
);

-- website_sessions: one row per logged-in browser. Only the SHA-256 of its token is stored.
CREATE TABLE website_sessions (
    token_hash  TEXT PRIMARY KEY NOT NULL CHECK (length(token_hash) = 64),
    user_id     INTEGER NOT NULL REFERENCES website_users(id) ON DELETE CASCADE,
    expires_at  TEXT NOT NULL
);

-- website_clicks: the listings a user has opened. A click is held until returns_at.
-- It does not refer to website_listings, because those rows can leave before the auction ends.
CREATE TABLE website_clicks (
    user_id     INTEGER NOT NULL REFERENCES website_users(id) ON DELETE CASCADE,
    auction_id  TEXT NOT NULL,
    opened_at   TEXT NOT NULL,
    returns_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, auction_id)
);
```

All times are UTC with whole seconds, so that comparing the texts compares the times.

**On the Mac**, once, with RC-37a, and not between 18:30 (19:30 in summer) and the end of the daily check and its lookup.
These are the README's local steps, rewritten for version 12:

1. Stop the runner and the website (`uninstall` for both).
2. Pull `main`.
3. Make a read-only backup in a new folder under `~/RainCheck-backups`, and check that it is at version 11, its integrity, foreign keys, and row counts.
4. Copy the backup and run `src/db.py` on the copy.
   Require version 12, the same checks, every old value unchanged, and three new empty tables.
5. Replace the database with the copy, after checking that no `-journal` or `-wal` file is left.
6. Make the admin account with `website_accounts.py add <email> --admin`.
7. Install the runner and the website again.

RC-37b and RC-37c need only a pull.
Production goes from 5 to 12 in one run when AWS returns, and its website tables stay empty.

## Interfaces

- `website_accounts.hash_password(password) -> str` and `verify_password(password, stored) -> bool`.
- `website_accounts.check_login(email, password) -> dict | None` gives the account's `id` and the `password_hash` that was checked, and always runs one scrypt.
- `website_accounts.main(argv=None) -> int` is the command.
- `db.add_website_user(...)`, `db.set_website_password(...)`, and `db.remove_website_user(email)` each use one transaction.
- `db.add_website_session(token_hash, user_id, now, expires_at, *, password_hash, replaces=None) -> bool` stores the session only if `password_hash` is still the account's, so that a login cannot survive a password change made while it was checked; the server answers `False` like a wrong login.
  When it stores one, it also deletes the browser's earlier session (`replaces`) and sessions that are over, and `db.delete_website_session(token_hash)` ends one.
- `db.get_session_user(token_hash, now) -> dict | None` gives `id`, `is_admin`, and `link_key`, read-only, and closes the database before it returns.
- `website.click_returns_at(end_time, read_at) -> datetime` is the one place for the rule of the table above.
  `WebsiteRow` offers it for its own values, so that `db._apply_website_changes` can store it without importing the rules.
- `website.opening_returns_at(end_time, read_at, now)` is the same rule for a click spent now: it counts from `now` when the moment from `read_at` has passed, and gives None for a listing that has left the page.
- `db._apply_website_changes` sets `returns_at` for each saved row's auction, on clicks that came back at most a day before the read.
- `db._delete_auction` also deletes the clicks on that auction, so `save_website_sold` and `delete_website_listing` both do.
- `db.spend_click(user_id, auction_id, now, limit, *, returns_at) -> "opened" | "none_left" | "gone"` reads the listing, counts, and writes under one write lock; `returns_at` is `website.opening_returns_at`.
  `gone` means that the listing left `website_listings` meanwhile.
- `db.get_clicks(user_id, now) -> list[str]` gives the auction IDs of the held clicks.
- `website.page_html` and `website.listings_html` get an optional argument for a normal user's clicks.
  Without it they draw the admin's page, so today's callers and tests stay valid.
- `website_server.CLICK_LIMIT = 3` and `hand.HAND_HEIGHT = 140`.

## Privacy

- Emails and hashes are only in the local database and its backups, which the README says.
- The website's log says only `login ok`, `login wrong`, or `login refused`, and never an email, a password, a token, a reference, or an auction ID.
- `website_clicks` says who opened what; it is shown to nobody and leaves with the account.
- Tests use made-up addresses such as `user@example.com`.
- The AWS upload steps empty the three tables in the copy before `VACUUM`.

## Acceptance criteria

All are tested offline with made-up accounts, listings, and a fake clock, except where a real browser is named.

**RC-37a: the upgrade and the command**

1. A database at version 5 or 11 reaches 12 with every existing value unchanged and three new empty tables; a fresh one has the same shape, and a second run changes nothing.
2. With a version 11 database, `/`, `/sold`, `/listings`, `/status`, and `POST /login` answer 503, `/` shows `The listings could not be read.` without a form, and the daily job fails its version check as before.
3. `add user@example.com --admin` stores the email, a hash that starts with `scrypt$`, and an admin; the password is in no output, log, or table.
4. The command has no argument for a password, and stops without a change when the typing cannot be hidden, the two entries differ, or the password has 11 or 201 characters.
5. Adding `User@Example.com` after `user@example.com`, and changing or removing an unknown email, print one `Error:` line, exit with 1, and change nothing.
6. In RC-37a, `add` without `--admin` is refused; from RC-37c on it makes a normal account.
7. Two accounts with the same password have different hashes and different `link_key` values.
8. The AWS upload steps empty the three new tables in the copy before `VACUUM`.

**RC-37a: sessions**

9. Without a session, each request of the table "What needs a session" gets exactly its answer, and no answer holds a title, price, photo address, brand, count, or update line.
   The same holds with an unknown, malformed, or expired token.
10. A correct login answers 303 to `/` with the cookie's exact attributes, and the token itself is nowhere in the database.
11. A session works 29 days and 23 hours after the login and not after 30 days, also when it was used every day and the browser still sends the cookie.
12. After `log out`, the old token no longer works; another browser of the same account stays logged in.
13. After `password`, every session of that account is over; after `remove`, its sessions and clicks are gone too.
14. `GET /logout` changes nothing, and `POST /login` and `POST /logout` with a missing or foreign `Origin` give 403.
15. A `GET` writes nothing to the database, with and without a session.
16. An open tab whose session ends gets 401 and loads `/`, also during a price update.

**RC-37a: the login page**

17. The page shows only the fields `email` and `password`, has a submit button and a name for each field, and has no script in RC-37a.
18. In a real browser at full width and at 375 pixels, the two fields are in the center in the page's font with a thin gray border, and Enter in either one submits.
19. A wrong password and an unknown email give the same status, headers except the date, and body, and each runs scrypt exactly once with the same settings.
20. The 11th login after 10 wrong ones within 15 minutes gets 429 without running scrypt, also with the correct password; it works once the first wrong one is 15 minutes old.
    Twenty wrong logins sent at the same time run scrypt 10 times.
21. A body of 4,097 bytes gives 413; another content type, a missing field, or a repeated field gives 400; none of them is logged with its content.
22. Loading the login page starts no price update, and the first page after the login starts one if the rules allow it.
23. `log out` stands below the last listing on both pages, in every order and after a price update.

**RC-37b: the fades**

24. After a correct login the fields fade out in 0.6 s, then the browser replaces the page with `/`.
25. The listings stay hidden for at least 0.4 s and until every photo in the window has loaded or failed, and then fade in over 1.2 s.
26. With a photo that never answers, the listings begin to appear 3 s after the page began to load, also when the page's main script fails.
27. A wrong login shows its line without a reload and without a fade, and the next correct one works.
28. A reload, a new tab, and `open` on the sold page show the listings at once.
29. Without JavaScript, with blocked storage, or with reduced motion, the login works and the listings show at once.
30. In a real browser the screen shows nothing but white between the two fades, and there is no report of a violation of the security policy on any page.

**RC-37c: what is sent**

31. For a normal user, `/`, `/listings`, `/status`, and `/open` without a click left contain no auction ID, seller ID, or address of a Yahoo listing or seller, for listings with and without a photo, name, or end time.
32. The same listing has the same reference after a reload, a price update, and a restart, and another one for another account.
33. The admin's listings are the same as before RC-37, with real links, no hand, no `opened` line, and no limit.

**RC-37c: spending a click**

34. Opening a photo answers 303 to the listing's address and spends one click; opening its seller, or the photo again, answers 303 and spends none.
35. With 3 held, a fourth listing gives 403 with the text above and no Yahoo address, while the three opened ones still open.
36. Ten requests for ten listings at the same time, from two sessions of one account, spend exactly 3 clicks and give 7 times 403.
37. `GET /open` in any form, a `POST` with a missing or foreign `Origin`, and one without a session spend nothing.
38. A listing that has left the page, an unknown or malformed reference, another account's reference, and a listing without a safe address spend nothing and give no redirect.
39. When the database is locked, the answer is 503 without a redirect, and no click is spent.
40. Links inside RainCheck and every listing on `/sold` spend nothing.

**RC-37c: getting it back**

41. A click on an auction that ends at 12:00 is held at 12:14 and back at 12:15, with no job running and also after a restart.
42. When a read moves the end from 12:00 to 12:20, the click is held until 12:35, also when the read comes at 12:16.
43. A click on a listing that became `uncertain`, no longer passes, or whose brand left the config comes back at its stored time and not earlier.
44. When the lookup finds the auction closed, with or without a sale, or cancelled, the click is back in the same transaction; an open or unusable page changes nothing.
45. Without an end time the click comes back 7 days after the last read that found the listing; with an end time in 2099, 30 days after it.
46. An auction ID that is saved again more than a day after its click came back takes no click.
47. A user with 4 held clicks after a late extension sees `0 clicks`.

**RC-37c: the hand**

48. The picture shows 3, 2, 1, or 0 fingers and the image's name is `3 clicks`, `2 clicks`, `1 click`, or `0 clicks`, and both change together without a reload after an opening and after a click came back.
49. It survives a price update and every order of the menu, and the listing at the top of the window still does not move.
50. The hand is 140 pixels tall at full width and at 375 pixels, shows no background, and changing `HAND_HEIGHT` changes it on every screen.
51. In the fake clock it moves 75 pixels sideways and 58 up or down per second, turns around at all four edges, never leaves the window, also after the window shrank, and does not jump after an hour in a hidden tab.
52. In a real browser at both widths it causes no sideways scrolling, a click on a photo or the menu below it works, only the four pictures are requested for it, from our own server, and the security policy reports nothing.
    Without a session the pictures' addresses give 401, and with a missing file the page works without a hand.
53. With reduced motion or without JavaScript it stands still in the bottom right corner, and it has no live region.
54. In Chrome and in Safari, a photo and a seller open Yahoo's page in a new tab that has no access to ours (`window.opener` is null), and no referrer is sent.

**Every piece**

55. After runs that include failures, a made-up email, password, token, reference, and auction ID appear in no output or log.
56. Every criterion of RC-34 and RC-35 still holds for a logged-in admin, except for the added `log out`.

**RC-37c: names and titles**

57. For a normal user, `/`, `/listings`, and `/status` contain no full name of a seller and no original title of a listing that they have not opened, and the name shows as its first 3 characters and 8 asterisks, also for names of 1 to 3 characters and for Japanese names.
58. After an opening, the full name and the original title of that listing appear without a reload, and of no other listing, also when the same seller has several.
59. The admin sees every full name and original title, as today.

## Edge cases

- **Empty results:** with no open listing, a normal user sees `No open listings.` with the hand.
- **No account yet:** the login page shows, and every login is wrong until the command has made one.
- **`None` or missing values:** a listing without an end time follows its own row in the table; one without a safe address cannot be opened and costs nothing.
- **Network failure:** opening a listing asks Yahoo for nothing from the server, so a click is spent even if Yahoo then does not load; opening again is free.
- **The database is locked by a job:** the server waits up to SQLite's 5 seconds, then answers 503.
- **Malformed input:** see criteria 21 and 38.
- **Duplicates:** a double click opens two tabs and spends one click; a listing found by two brands is one listing.
- **Two accounts in one browser:** the last login counts, and an old tab of the other account gets 404 for its references.
- **A listing leaves the page while its click is held:** the click is counted until its time, although no listing shows `opened` for it.
- **The server restarts for new code:** sessions, clicks, and references stay, and only the count of wrong logins starts again.

## Test plan

**How the existing tests log in.**
All of them start the server through `serving()` and reach it through `ask()` in `tests/rc34b_helpers.py`, so the change is in one place:

- `serving()` adds a made-up admin and one session with a fixed made-up token, before the server starts, if the database is at version 12.
  The session ends in 9999, because some tests move their clock by days.
- `ask()` sends that cookie by default, and `cookie=None` sends none.
- `Tab` in `tests/rc34c_helpers.py` passes the same cookie to `tests/rc34b_dom.js`, whose live requests then carry it.
- No existing test logs in with a password, so none pays for scrypt.
  New tests lower its settings, except the one that checks them.

So the older criteria are tested as before, as the admin.
A new test sends every address of the old tests with `cookie=None` for criterion 9, so the default cannot hide a missing check.

**New fixtures and fakes:**

- A database at version 11, as `tests/fixtures/db/schema_v11.sql`, for the upgrade.
- `rc34b_dom.js` gets text fields, a form's submit, `sessionStorage`, `matchMedia`, a window that changes its size, photos that load one by one, and a redirect that is not followed.
  Its reader of the style must cope with `@media`.
- Threads against the real server for criteria 20 and 36.

The look and the behavior of the browsers (criteria 18, 24 to 26, 30, 50, 52, and 54) are checked by the verifier in a real browser, on a copy of the database, before each merge.

Tests that change on purpose: those that expect version 11, the exact list of tables, the exact security policy, or the exact words and elements of a page.

## Shared-file conflicts

Yes: `src/schema.sql` and `src/db.py` in RC-37a, and `src/db.py` in RC-37c.
The pieces run one after the other, and not beside RC-24c2c, RC-33, or RC-36.

## Assumptions

Approving the spec accepts these:

- A click comes back 15 minutes after the auction's planned end, when the listing also leaves the page.
- An auction that ends early gives the click back that night, or at its planned end.
- The 30 days count from the login, not from the last visit.
- Only a login fades; a visit while logged in shows the listings at once.
- `log out` is at the bottom of the page.
- An opened listing says `opened`.
- The hand is not on `/sold`, and keeps the preview's speed at its smaller size.
- A normal user's visit may start a price update, under the same rules.
- Wrong logins are counted for everybody together, 10 in 15 minutes.
- A password has at least 12 characters.
- Before a click, the pointer over a title shows our short title, and the reviews and the rating stay visible (D136).

## Open questions

None.

## Rollback

**RC-37c** and **RC-37b** can each be reverted without touching the database.
Before reverting RC-37c, remove the normal accounts, because the older code would show them every listing without a limit.

**RC-37a** needs the database back at version 11, after the others are reverted:

1. Stop the runner and the website, and make a backup.
2. On a copy of it, run the statements below, and check the version, integrity, and row counts.
3. Revert the merge, pull, replace the database with the copy, and install both again.

```sql
BEGIN IMMEDIATE;
DROP TABLE website_clicks;
DROP TABLE website_sessions;
DROP TABLE website_users;
PRAGMA user_version = 11;
COMMIT;
```

This loses only the accounts, sessions, and clicks.
The website is then open again to everyone who uses this Mac.
