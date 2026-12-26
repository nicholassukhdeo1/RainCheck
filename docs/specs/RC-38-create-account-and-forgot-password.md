# RC-38: Create an account, and forgot password

**Status:** Approved on 2026-12-25
**Backlog item:** RC-38, which `docs/BACKLOG.md` gets with the first pull request

## Summary

Anybody who can open the website can ask for an account, and Nick approves or declines each request on the website.
A user who forgot the password sets a new one with a 6-digit code that comes by email.

## Motivation

Accounts are made today only by a command on the Mac (`src/website_accounts.py`), and only that command can change a password.
RC-37 left both a sign-up page and a password reset out of scope.

## Decisions already made

| | Decision |
| --- | --- |
| D141 | Anybody can ask for an account, but the admin approves each one; such an account is always a normal one with the 3 clicks |
| D142 | Nick approves on the website, logged in as admin, with `approve` and `decline`; an email tells them about each request |
| D143 | A 6-digit code, sent by email and typed into the page, proves the address, for new accounts and for forgotten passwords |
| D144 | `create account` always shows on the login page as a small link under the fields; `forgot password` shows only after a wrong password (this changes D132) |
| D145 | A person whose request is declined gets a short email |

Still true: the website runs on this Mac at `127.0.0.1:8734` and becomes public later (D129).
Accounts are in the local SQLite database (D133), a login lasts 30 days (D134), and every word on the website is lowercase (D124).
The header is only on the open and sold pages (D140).
A password has 12 to 200 characters and is stored only as a scrypt hash.

## Words used here

- **Ask:** one press of `send code`, for a new account or a forgotten password.
- **Code:** the 6 digits in the email.
- **Code cookie:** a random secret that the browser gets when it asks, so that a code works only in the browser that asked for it.
- **Request:** a proven address with a password hash that waits for Nick.

## Scope

**In scope:** the two links, the pages for both flows, codes and their limits, the emails, the admin's page of requests, and database version 13.

**Out of scope:**

- Making an admin account on the website.
- Resetting an admin account by email; see "The admin account".
- Changing a password while logged in, changing an email, and a list of accounts for the admin.
- Hosting, `https`, and limits for each visitor; see "Left for the public version".
- Any change to the daily email, the price update, or the 3 clicks.

## Pull requests

| Piece | Content | Live after it | Needs |
| --- | --- | --- | --- |
| **RC-38a** | Version 13, the address check, sending to a chosen address, the background sender, and storing and checking codes | The website looks the same; the database is upgraded | - |
| **RC-38b** | `forgot password` | A normal user can set a new password | RC-38a |
| **RC-38c** | The admin's page `/requests`, `approve`, `decline`, and the line for a person who is waiting | The page says that nobody is waiting | RC-38a |
| **RC-38d** | `create account` | The whole feature | RC-38a, b, and c |

RC-38b and RC-38c do not need each other, so either can come first.
They change the same files, so they are still built one after the other.
RC-38d comes last, because a request that nobody can approve is of no use, and it uses the code page of RC-38b.
Only RC-38a needs a database upgrade.

## Design: the pages

All new pages are white and without the header, like the login page, in the same font, with the same fields.
None of them has a script, so they work the same with and without JavaScript.
Their buttons are visible, in the blue of `log out`, because a person sees these pages rarely and has several fields to fill in.
No page ever repeats what was typed.

### The login page

- `create account` is a link to `/create`, directly under the fields and any line.
- `forgot password` is a link to `/forgot` beside it.
  It has the `hidden` attribute until a login was refused with 401 or 429.
  That happens for every address alike, so it tells nothing.
- 429 shows it too, because it only comes after wrong passwords, and someone who tried 10 times needs the link most.
- The server sends the refused page with the link visible, so it works without JavaScript.
  With JavaScript, `LOGIN_SCRIPT` shows the link when the answer's page shows it, and it stays until the page is loaded again.
- The links are not in a `<p>`, because the script reads the first `#login p` as the line.
- The invisible `log in` button takes no space between the fields and the links, and the links fade out with the fields.

### Creating an account

| Step | Address | On the page |
| --- | --- | --- |
| 1 | `GET /create` | The field `email`, the button `send code`, and the link `log in` |
| 2 | `POST /create` | Answers 303 to `/create/code` |
| 3 | `GET /create/code` | `look in your email for a code. it works for 15 minutes.`, the fields `code`, `password`, and `password again`, the button `create account`, and `no email? look in spam, or` with the link `ask for a new code` |
| 4 | `POST /create/code` | Answers 303 to `/create/done` |
| 5 | `GET /create/done` | `your request is waiting for approval. you get an email with the answer.` and the link `log in` |

### Forgotten password

| Step | Address | On the page |
| --- | --- | --- |
| 1 | `GET /forgot` | The same as `/create` |
| 2 | `POST /forgot` | Answers 303 to `/forgot/code` |
| 3 | `GET /forgot/code` | The same as `/create/code`, with the button `change password` |
| 4 | `POST /forgot/code` | Changes the password, then 303 to `/forgot/done` |
| 5 | `GET /forgot/done` | The login page with the line `password changed. log in.` |

The person is not logged in automatically.
So a session still starts in one place only, and the new password is tried at once.

### Why the password is chosen together with the code

The password is typed only on the page that also takes the code.
So the database never holds a password hash for an address that nobody has proven, and a stranger cannot prepare an account with their password and wait for the owner to confirm it.
It also needs no extra state for "proven, but without a password".
The cost is that a wrong code means typing the password again.

### Lines when something is refused

Each comes on the same page, with empty fields.

| Situation | Status | Line |
| --- | --- | --- |
| Not an address by the rules below | 400 | `that is not an email address.` |
| A limit on asks is reached | 429 | `too many codes. try again tomorrow.` |
| Emails are off or not set up on this Mac | 503 | `emails cannot be sent right now. try later.` |
| The two passwords differ | 400 | `the two passwords differ.` |
| Too short or too long | 400 | `a password has 12 to 200 characters.` |
| The code is wrong | 401 | `wrong code.` |
| No code for this browser, or it is used, replaced, 15 minutes old, or had 5 wrong tries | 401 | `this code is over. ask for a new one.` |
| The database cannot be used | 503 | The bare error page, as for `POST /login` |

The passwords are checked first, so a short password does not use up a try.
A code that is not 6 digits, after removing spaces, is a wrong code and does not use up a try either.

### Reload, Back, tabs, and a restart

- **Reload:** every step that worked ends with a 303, so a reload never sends a form again.
  After a refusal the browser asks before it sends the form again, as the login page does without JavaScript.
- **Back** from `/create/code` leads to the empty `/create`.
  Back from the last page leads to the code page, where the used code is over.
- **Two tabs of one browser** share one code cookie, so only the newest code works, also when one tab is for a new account and the other for a forgotten password.
- **Two browsers** have separate codes, and both work.
- **A double click** on `send code` can send two emails; the later code counts.
- **A restart of the server** loses no code, try, limit, or request, because they are in the database.
  An email that was still waiting to be sent may be lost; see "Sending".
- **Another person's session** in the browser does not matter: these pages do not look at it.

## Design: codes and limits

### What an ask does

`POST /create` and `POST /forgot` do exactly the same work for every address:

1. Check the form, that emails can be sent, and the address.
2. Make a random token of 32 bytes for the code cookie, and a code with `secrets.randbelow(10**6)`, written with 6 digits.
3. In one transaction, check the limits, end the browser's earlier code, and store the new one.
4. Hand the address and the code to the background sender.
5. Answer 303 with the code cookie.

The request never looks up whether the address has an account, is waiting, or was declined.
Only the background sender does, after the answer is on its way.
So neither the answer nor its time can tell, and a slow Gmail does not hold up the page.

```text
Set-Cookie: raincheck_code=<token>; Path=/; Max-Age=900; HttpOnly; SameSite=Lax
```

### How a code is stored

The database holds the SHA-256 of the token, and `HMAC-SHA256(key=token, message=code)`.
A plain hash of the code would not do, because a computer tries a million codes in a second.
Here the key is the token, which only the browser has, so a copy of the database does not let anybody try codes.
No secret file is needed.

One limit of this: a person who asks from their own browser and can also read this Mac's live database within 15 minutes could work out the code.
Someone who can read those files can already read everything else that RainCheck stores.

### The rules of a code

| Rule | Value |
| --- | --- |
| Life | 15 minutes |
| Wrong tries | 5, then it is over |
| Uses | 1 |
| Asks for one address, for both purposes together | 5 in any 24 hours |
| Asks for all addresses together | 40 in any 24 hours |

- A new code ends the earlier one **of the same browser**.
  It does not end a code from another browser, because a stranger could otherwise keep ending the code that the owner just got.
- The try is counted before the code is compared, in one transaction with SQLite's write lock, so many tries at once cannot make more than 5.
- The comparison is `hmac.compare_digest`.
- A code belongs to its purpose: one for a new account cannot change a password.
- Tries belong to the browser that asked, so a stranger's wrong codes never lock out anybody else.
- scrypt runs only after a correct code, so these pages cannot be used to keep the Mac busy.
- After scrypt, one transaction ends the code and stores the result, so of two correct uses at once only one works.

### What the limits mean

**Guessing:** a stranger gets at most 25 guesses a day for one address, one chance in 40,000 a day.
If they never stop, that is about 0.9 percent in a year, for a normal account, and its owner gets 5 emails every day.

**Gmail:** a personal account may send 500 emails a day ([Google's help page](https://support.google.com/mail/answer/22839)), and after that it is blocked for up to 24 hours.
One ask leads to at most 3 emails: the code, the notice to Nick, and the approval or the decline.
So 40 asks make at most 120 emails, and the daily email has room.
Answers to older requests come on top, but only as fast as Nick clicks.
An ask counts also when no email is sent, because the difference would tell who has an account.

**Being kept out:** a stranger can use up the 5 asks of an address, or the 40 of everybody.
Then nobody can get a code for that address, or for any, until the oldest ask is 24 hours old.
Nothing else stops: sessions and logins go on, and Nick can always use the command on the Mac.
The line for both limits is the same, and says only that somebody asked often, not whether there is an account.

### Which addresses are accepted

The check is on the form only, so it is the same for everybody:

- ASCII letters, digits, and the usual signs only, checked **before** the text is made lowercase, because some foreign letters become ASCII ones then.
- One `@`, at most 64 characters before it and 254 in all, and a domain of letters, digits, dots, and hyphens with at least one dot.
- No spaces, line breaks, commas, double quotes, or angle brackets.
  An apostrophe is allowed, as in `o'brien@example.com`, and so is `&`.

So an address cannot add a line to an email's header or a second receiver, and a foreign letter that only looks like a Latin one is refused.
An address can still imitate another with plain letters, such as `rn` for `m`.
An account made by the command with a looser address keeps working, but cannot get a code.

## Design: emails

### Sending

`sendemail.send_email` gets an optional `to`; without it, everything is as today.
A new file, `src/website_mail.py`, holds the words of the emails and one background thread with a queue in memory.

- The thread looks up the address, decides what to send, sends it, and tries once more after 30 seconds if that failed.
  A code that is over by then, also because it was used or replaced, is not sent.
  A failed email waits on the side, so that it does not hold up the others.
- When the server stops, also for new code, it waits at most 5 seconds for the email that is being sent.
- A queue in memory is enough, because each email can be missed: a person asks for a new code, Nick sees the request on the page, and an approved person can simply log in.
- Every hour, and when the server starts, the same thread deletes what is too old.
  So a `GET` still writes nothing.

### What is sent

| Asked | The address | Email |
| --- | --- | --- |
| New account | Has no account, or is waiting | 1, the code |
| New account | Has an account, also an admin's | 2, already an account |
| New account | Declined less than 30 days ago | None |
| Forgotten password | Has a normal account | 1, the code |
| Forgotten password | Has an admin account | 3, use the command |
| Forgotten password | Anything else | None |

When no code was sent, no code can be right, because nobody has seen it.
If someone guesses it all the same, the last transaction looks at the address again, changes nothing, and the page says `this code is over. ask for a new one.`

### The words

All are plain text with the same words as simple HTML, in lowercase, from `raincheck` and the Gmail address that RainCheck already uses.
Every stranger who asks can therefore see that Gmail address.
No subject holds an address or a code, because subjects show on a locked phone.

| | To | Subject | Text |
| --- | --- | --- | --- |
| 1 | The person | `your raincheck code` | `your code is 123 456. it works for 15 minutes, in the browser where you asked for it.` and `if you did not ask for it, ignore this email. never give the code to anybody.` |
| 2 | The person | `your raincheck account` | `somebody asked for an account with this address, but it already has one. log in, or use forgot password after a wrong password.` and `if it was not you, ignore this email.` |
| 3 | The admin | `your raincheck password` | `somebody asked to change the password of this admin account. that works only on the mac, with: .venv/bin/python src/website_accounts.py password <email>` and `if it was not you, ignore this email.` |
| 4 | Nick, at the daily email's address | `raincheck: somebody asks for an account` | `user@example.com asks for an account. approve or decline on the mac: http://127.0.0.1:8734/requests` |
| 5 | The person | `your raincheck account is approved` | `your account is approved. you can log in now.` |
| 6 | The person | `your raincheck password was changed` | `the password of your account was changed, and every browser was logged out. if it was not you, tell the person who runs raincheck.` |
| 7 | The person | `your raincheck request` | `your request for a raincheck account was declined.` |

In email 3, `<email>` is written as it stands here.
Email 5 has no link, because `127.0.0.1` means the reader's own computer.

### When emails do not work

- **Known beforehand:** when `SENDER_EMAIL` or `SENDER_PASSWORD` is missing, or `RAINCHECK_DRY_RUN` is on, both `POST /create` and `POST /forgot` give the 503 line above for every address, and store nothing.
  The website never calls `send_email` in a dry run, because that prints the address and the code into `website-launchd.log`.
- **Gmail fails while sending:** the page cannot say so, because the answer has already been sent.
  Showing it later would tell which address was sent an email.
  So the page says `no email? look in spam, or ask for a new code`, and the log says `email not sent`.
- Approving, declining, and changing a password work without emails.

## Design: finishing

### A forgotten password

One transaction ends the code, stores the new hash if the account is a normal one, deletes all its sessions, and ends every other code for that address.
A login that is still being checked with the old password fails, because `db.add_website_session` stores a session only for the hash that was checked.
Then email 6 goes out.
The command's `password` and `remove` also end the codes for that address.

### The admin account

**An admin account cannot be reset by email.**
The mailbox would otherwise be enough to become admin: to see everything and to approve accounts.
Now somebody inside Nick's mailbox can read the requests and the notices, but cannot log in as Nick or approve anybody.
Nothing is lost today, because the website opens only on this Mac, where the command works too.

For a normal user the mailbox is enough to take over the account.
That gives the intruder 3 clicks and nothing about anybody else, and email 6 tells the owner.

### A request

One transaction ends the code and stores the request with the address, the password hash, and the time.
Email 4 goes to Nick only for a new request.

| What happens | Result |
| --- | --- |
| The address proves itself again while waiting | The new password replaces the old one, the 30 days start again, and Nick gets no second email |
| The address gets an account meanwhile, by the command | The command deletes the request, and an open code is over |
| Nobody decides for 30 days | The request is deleted |
| Declined | The password hash is deleted at once; the address is kept for 30 days, and no code is sent to it in that time |

The 30 days after `decline` stop one person from asking Nick again every day.
To undo a wrong `decline`, Nick makes the account with the command.

### Logging in while waiting

The right password of a waiting request gives 403 and `your account is waiting for approval.`
Only the person who chose that password can see it.
It does not count as a wrong login.
Every login reads the accounts and the requests, and runs scrypt once: with the account's hash, the request's, or the made-up one.
So every other case gives `wrong email or password`, with the same bytes and the same work.

## Design: the admin's page

`/requests` is a page of its own, because an approval should not stand beside photos that are clicked all day.

- It lists the waiting requests, the oldest first: the address, `asked 2026-12-25`, and the buttons `approve` and `decline`, well apart.
  Without any, it says `nobody is waiting.`
  At the top is the link `open`.
  The date after `asked` is the day in this Mac's local time, like the other dates on the website.
- The admin's page of open listings gets the line `1 request` or `2 requests` below the menu, a link to `/requests`, only while someone waits.
  It is counted when the page is loaded, and a price update must keep it, so `kept` in `SCRIPT` has to name it.
- `approve` makes a normal account with a new `link_key` and deletes the request, in one transaction; then email 5 goes out.
- `decline` deletes the password hash and keeps the address for 30 days, in one transaction; then email 7 goes out.
- Both buttons send `POST /requests` with one field, `approve` or `decline`, whose value is the request's random reference of 32 hex digits.
  A counted number could be used again for another person, and an old tab would then approve the wrong one.
- Afterwards comes 303 to `/requests`.
  A request that is no longer there, for example decided in another tab, gives 404 and `this request is no longer here.`
- Neither button asks again, because `remove` and `add` of the command undo them.
- After the page loads, the buttons ignore the pointer for 0.8 seconds, because the list moves up after a press and the second click of a double click would decide about the next person.
- A decision leaves open codes of the address as they are, because ending them would tell a stranger who asked for one that the admin has just decided.
  So `finish_create` looks at the address again with the right code: if it has an account or was declined less than 30 days ago, nothing changes and the page says `this code is over. ask for a new one.`

| Who | `GET /requests` | `POST /requests` |
| --- | --- | --- |
| No session | 303 to `/`, as `/sold` | 303 to `/`, as `/open` |
| A normal user | 404, the same as an unknown address | 404 |
| The admin | The page | Decides |

`Host` and `Origin` are checked as for every form, and the admin's session is read again for each request.
An address is a stranger's text: it passed the check above, is escaped, and breaks inside the page's width at 375 pixels.
A normal user's page holds nothing about requests.

## The security policy

Its rules do not change.
Only the hashes of the style and of `LOGIN_SCRIPT` get new values, which `HEADERS` works out itself.
`form-action 'self'` already allows the new forms.
No new third party is contacted: the only one is Gmail, which the daily email already uses, and the browser never talks to it.

## Files touched

| File | Piece | Change |
| --- | --- | --- |
| `src/schema.sql`, `src/db.py` | a, b, c, d | Version 13; codes, requests, and the transactions above |
| `src/sendemail.py` | a | The optional `to` |
| `src/website_mail.py` (new) | a, b, c, d | The background sender and the words of the emails |
| `src/website_accounts.py` | a, b, c | The address check; the command ends codes and requests; `check_login` knows waiting requests |
| `src/website_server.py` | a, b, c, d | Starting and stopping the sender, the new addresses, and the code cookie |
| `src/watch/website.py` | b, c, d | The links, the new pages, the admin's line, `LOGIN_SCRIPT`, `SCRIPT`, and the style |
| `README.md`, `docs/database.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md` | a, b, c, d | Version 13, the upgrade, and the new pages |
| `docs/aws-operations.md` | a | Also empty the two new tables in the copy that is uploaded |
| `docs/specs/RC-34-website.md` | b, c | Its block of CSS, which a test compares with the page |
| Tests, `tests/fixtures/db/schema_v12.sql` (new) | a, b, c, d | See the test plan |

`src/local_runner.py` does not change: the website's launchd service already reads all of `.env`, so it already has the Gmail password.
A change to `.env` still needs `website_server.py install` again.

## Schema changes and migration (RC-38a)

Version 13 only creates two tables, so no existing value changes:

```sql
-- website_codes: one row per ask for a 6-digit code (RC-38), kept 24 hours to count the asks.
-- code_hash is an HMAC with the browser's token as its key, and NULL once the code is used or replaced.
CREATE TABLE website_codes (
    token_hash  TEXT PRIMARY KEY NOT NULL CHECK (length(token_hash) = 64),
    purpose     TEXT NOT NULL CHECK (purpose IN ('create', 'forgot')),
    email       TEXT NOT NULL CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)),
    code_hash   TEXT CHECK (code_hash IS NULL OR length(code_hash) = 64),
    tries       INTEGER NOT NULL DEFAULT 0 CHECK (tries >= 0),
    asked_at    TEXT NOT NULL
);

-- website_requests: proven addresses that wait for the admin, and declined ones for 30 days (RC-38).
CREATE TABLE website_requests (
    request_key    TEXT PRIMARY KEY NOT NULL CHECK (length(request_key) = 32),
    email          TEXT NOT NULL UNIQUE CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)),
    password_hash  TEXT,
    asked_at       TEXT NOT NULL,
    declined_at    TEXT,
    CHECK ((password_hash IS NULL) = (declined_at IS NOT NULL))
);
```

Times are UTC with whole seconds, as in the other account tables.
Every read checks the times itself, so a late cleanup never keeps a code or request alive.

**On the Mac**, once, with RC-38a, and not between 18:30 (19:30 in summer) and the end of the daily check and its lookup.
These are the README's local steps, rewritten for version 13:

1. Stop the runner and the website (`uninstall` for both).
2. Pull `main`.
3. Make a read-only backup in a new folder under `~/RainCheck-backups`, and check that it is at version 12, its integrity, foreign keys, and row counts, now also of the three account tables.
4. Copy the backup and run `src/db.py` on the copy.
   Require version 13, the same checks, every old value unchanged, and the two new tables, empty.
5. Replace the database with the copy, after checking that no `-journal` or `-wal` file is left.
6. Install the runner and the website again, and log in; the admin account and its sessions are still there.

Production goes from 5 to 13 in one run when AWS returns, and its website tables stay empty.

**`reports.py doctor`** gets no new check.
It checks the deal data, and the rules for the new tables are in their `CHECK` constraints.
It must still run on a version 13 database, and it refuses a version 12 one as every command does.

## Interfaces

- `sendemail.send_email(subject, html_body, text_body, *, inline_images=(), to=None) -> bool`.
  With `to`, the sender is `raincheck <SENDER_EMAIL>`; without it, the message is as today.
- `website_accounts.asked_email(text) -> str | None` gives the lowercase address, or None when the rules above refuse it.
- `website_accounts.code_hashes(token, code) -> (token_hash, code_hash)` gives what the database stores; the key of the HMAC is the cookie's text.
- `website_accounts.check_login(email, password)` still gives the account or None, and the constant `WAITING` for the right password of a waiting request.
- `website_mail.emails_work() -> bool` says whether the settings allow sending.
- `website_mail.Mailer(log)` has `put(kind, email, code=None)`, which returns at once, and `stop()`.
- `db.add_website_code(token_hash, purpose, email, code_hash, now, *, replaces=None) -> bool` is False when a limit is reached.
- `db.try_website_code(token_hash, purpose, code_hash, now) -> "right" | "wrong" | "over"` counts the try.
- `db.finish_forgot(token_hash, code_hash, password_hash, now) -> str | None` and `db.finish_create(token_hash, code_hash, password_hash, request_key, now) -> tuple[str, bool] | None` end the code and store the result.
  They give the address, and `finish_create` also whether the request is new; None means that the code is over.
- `db.get_website_requests(now)`, `db.approve_website_request(request_key, link_key, now) -> str | None`, and `db.decline_website_request(request_key, now) -> str | None`.
- `db.clean_website_accounts(now)` deletes codes after 24 hours, and requests 30 days after they were asked or declined.
- `_read_form` gets an optional largest size: 8,192 bytes for the two code pages, because two long passwords in Japanese do not fit in 4,096.
  All other forms keep 4,096.

## Privacy

- The log says only `code asked`, `code refused`, `code wrong`, `account asked`, `password changed`, `account approved`, `account declined`, `email sent`, `email not sent`, and `cleanup failed`.
  It never holds an address, a code, a password, a token, or a reference.
- An address that was typed but never proven is deleted within 25 hours while the server runs.
- A backup made before an upgrade can hold waiting requests and their password hashes; the README says so.

## Acceptance criteria

All are tested offline, with made-up addresses, a fake clock, and a fake `smtplib.SMTP`, except where a real browser is named.

**RC-38a: the ground**

1. A database at version 5 or 12 reaches 13 with every existing value unchanged and two new empty tables; a fresh one has the same shape, and a second run changes nothing.
2. With a version 12 database, every page answers as RC-37 says for a database that cannot be read, and `doctor` runs on a version 13 one.
3. `send_email` without `to` sends exactly the message of today to the same receiver; with `to` it sends to that address only.
4. `asked_email` accepts `User@Example.com` as `user@example.com`, and refuses a line break, a comma, a space, a double quote, `<`, a second `@`, a domain without a dot, 255 characters, a Cyrillic letter, and the Kelvin sign.
5. The code and the token are in no table, and the stored `code_hash` is not the SHA-256 or the HMAC with an empty key of any 6 digits.
6. A code is right at 14 minutes 59 seconds and over at 15 minutes; after 5 wrong tries the right one is over; twenty wrong tries at once are compared 5 times.
7. The 6th ask for one address within 24 hours, for both purposes together, and the 41st for all are refused and store nothing; both work again when the oldest is 24 hours old, and a restart changes none of this.
8. `put` returns while a fake Gmail hangs; a failed email is tried once more after 30 seconds, and the server stops within 5 seconds more than today.
9. The cleanup runs at the start and every hour, and deletes codes after 24 hours and requests after 30 days.
10. The AWS upload steps empty the two new tables before `VACUUM`.
11. The website's pages are the same, byte for byte, as before RC-38a.

**RC-38b: forgotten password**

12. `GET /` does not show `forgot password`; after a wrong login it shows for a known and for an unknown address with the same bytes, with and without JavaScript, and also with 429.
13. In a real browser at full width and at 375 pixels, the links stand directly under the fields in the page's font, Enter still logs in, and the links fade with the fields.
14. `POST /forgot` for a known, unknown, waiting, declined, and admin address gives the same status, headers except the date and the token, and body, runs no scrypt, and makes the same database calls.
15. It answers before the email is sent, also when Gmail takes 30 seconds.
16. The right code and a good password change the password: the old one is wrong, the new one works, every earlier session of that account is over, and other accounts are untouched.
17. A login with the old password that is being checked during the change gets no session.
18. The same code a second time, a code for the other purpose, a code from another browser, and a replaced code give `this code is over. ask for a new one.` or `wrong code.`, and change nothing.
    Two correct uses at once change the password once.
19. A code from another browser for the same address does not end the first browser's code, and 5 wrong tries there do not either.
20. Each refusal of the table gives its status and line with empty fields; a password of 11 or 201 characters or two different ones use no try and run no scrypt.
21. An admin's address gets email 3 and no code, and no code changes an admin's password, also when it is guessed.
22. With a missing Gmail password or a dry run, every address gets the same 503 line, nothing is stored, and nothing is printed.
23. A reload of `/forgot/done` sends nothing, and no `GET` writes to the database.
24. After the change email 6 is sent, and the command's `password` and `remove` end every open code of that address.

**RC-38c: approving**

25. Each cell of the table for `/requests` holds, and a normal user's 404 is the same, byte for byte, as for an unknown address.
26. A `POST /requests` with a missing or foreign `Origin` gives 403, and one with no field, two fields, or another name gives 400; none decides anything.
27. `approve` makes a normal account that can log in with the chosen password, has 3 clicks, and gets email 5; the request is gone.
28. `decline` deletes the password hash at once, the address cannot log in, and it gets email 7.
29. A second `approve`, or `decline` after `approve` from an old tab, gives 404 and changes nothing.
30. The admin's page shows `1 request` or `2 requests` while someone waits, also after a price update, and otherwise nothing; a normal user's pages never hold it.
31. The right password of a waiting request gives 403 and its line, and is not counted as a wrong login; a wrong one gives the same bytes as an unknown address, and every login runs scrypt once.
32. A request older than 30 days is not shown, cannot be approved, and cannot log in, also before the cleanup has run.
33. The command's `add` for a waiting or declined address makes the account and deletes the request.
34. An address with `&` and `'` is shown as text, and one of 254 characters causes no sideways scrolling at 375 pixels.

**RC-38d: creating an account**

35. `create account` shows on the login page at every load.
36. `POST /create` meets criteria 14 and 15 for the same five kinds of address.
37. Each row of the table "What is sent" sends exactly its email, or none.
38. After the right code there is one request, no account and no session, and Nick gets email 4 at the daily email's address; the address is in no header but `To` in any email.
39. A second proof of a waiting address replaces the password, keeps one request, and sends Nick nothing.
40. An address declined less than 30 days ago gets no code, and gets one again after that.
41. An account made this way is never an admin, whatever extra fields the form sends.
42. In a real browser with JavaScript off, both flows work from the login page to the new login.

**Every piece**

43. After runs that include failures, a made-up address, code, password, token, and reference appear in no log and no output.
44. No page contacts anything but our own server and Yahoo's photo host, and the browser reports no violation of the security policy.
45. Every criterion of RC-34, RC-35, and RC-37 still holds, except for D132's "only the two fields" and the version number.

## Edge cases

- **Empty results:** `nobody is waiting.`, and no line on the open page.
- **`None` or missing values:** a missing `RECEIVER_EMAIL` sends email 4 to `SENDER_EMAIL`, as the daily email does.
- **Network failure:** see "When emails do not work".
- **The database is locked:** 503 after SQLite's 5 seconds; no email is sent, because it is handed over only after storing.
- **It is locked for the sender:** that counts as a failed email and is tried once more.
- **Malformed input:** 400 or 413 as for the login form; a malformed cookie is no cookie.
- **Duplicates:** one address has at most one request, and never a request and an account together.
- **The account is removed between the code and the password:** the code is over.
- **Many aliases of one mailbox**, such as `user+1@example.com`, count as different addresses, so only the limit of 40 holds them.

## Test plan

- `tests/fixtures/db/schema_v12.sql` for the upgrade.
- `tests/rc38_helpers.py`: a fake Gmail that records, fails, or hangs, a helper that reads the code from the recorded email, and both flows as functions; it builds on `tests/rc37a_helpers.py` and its `FakeScrypt`.
- The sender gets a fake clock and a fake wait, so no test sleeps for 30 seconds.
- Criterion 14 compares whole answers and the recorded database calls, not measured times, which would make the tests flaky.
- Threads against the real server for criteria 6, 17, and 18.
- `tests/rc34b_dom.js` for the links and `LOGIN_SCRIPT`.
- The verifier checks criteria 13, 34, 42, and 44 in a real browser, on a copy of the database and with a fake Gmail.

Tests that change on purpose: those that expect version 12, the exact list of tables, or the exact login page.

## Shared-file conflicts

Yes: `src/schema.sql` in RC-38a, and `src/db.py` in every piece.
The pieces run one after the other, and not beside RC-24c2c, RC-33, or RC-36.

## Left for the public version

- `https`, the `Secure` attribute for both cookies, and the real address in emails 4 and 5.
- Limits for each visitor: today one person can use up the 40 asks of everybody.
- The limit of 10 wrong logins, which is one count for everybody, so a stranger could keep everybody without a session out.
- One queue for all emails: a user who asks for somebody else's address and then for their own can tell from the time of their own email whether the other address has an account.
- A sender address of our own, so that strangers do not see the private Gmail address and fewer emails land in spam.
- Another way for the admin to reset the password, if the Mac is not at hand.

## Assumptions

Approving the spec accepts these:

- An admin account is not reset by email, only by the command.
- Strangers who ask for a code see RainCheck's Gmail address.
- A code lives 15 minutes, has 5 tries, and works only in the browser that asked for it.
- At most 5 asks a day for one address, and 40 for everybody.
- A request is deleted after 30 days, and a declined address can ask again after 30 days.
- `forgot password` also shows after `too many tries`.
- After a new password the person logs in by hand.
- The new pages have visible buttons.

## Open questions

None.
Whether a declined person gets an email is settled by D145.

## Rollback

**RC-38d**, **RC-38c**, and **RC-38b** can each be reverted without touching the database, the last one first.
Decide every waiting request before reverting RC-38c, because nothing shows them afterwards.
Accounts that were approved stay, and the command still manages them.

**RC-38a** needs the database back at version 12, after the others are reverted:

1. Stop the runner and the website, and make a backup.
2. On a copy of it, run the statements below, and check the version, integrity, and row counts.
3. Revert the merge, pull, replace the database with the copy, and install both again.

```sql
BEGIN IMMEDIATE;
DROP TABLE website_requests;
DROP TABLE website_codes;
PRAGMA user_version = 12;
COMMIT;
```

This loses only open codes and undecided requests.
