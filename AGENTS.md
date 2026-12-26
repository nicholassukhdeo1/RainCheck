# RainCheck: instructions for Codex and other coding agents

This file is the handoff for coding agents that do not read `CLAUDE.md` (for example OpenAI Codex).
`CLAUDE.md` holds the same project rules plus Claude-specific workflow details; read it too.
When the two disagree, this file and `CLAUDE.md` should be fixed to match, not silently ignored.

## What RainCheck is

RainCheck scrapes Yahoo Auctions Japan for new listings of tracked Rick Owens items and emails the best deals.
Each listing is compared against a market price computed from active eBay listings (eBay Browse API).
It is Python 3 with a SQLite database.

## Layout

- `src/schema.sql` defines the tables at the latest schema version, stored in `PRAGMA user_version`; `SCHEMA_VERSION` in `src/db.py` is the source of truth.
- `src/db.py` holds every database function, the versioned migrations (`MIGRATIONS`), catalog validation, and seeding.
- `src/catalog.json` is seed input only: edit it, then run `python3 src/db.py --seed`.
  The jobs read item configuration from the database, never from `catalog.json`.
- `src/ebay_pricing.py` computes each item's market price from eBay and stores it.
- `src/yahoo_scrape.py` parses Yahoo's embedded `__NEXT_DATA__` JSON, finds new deals, and sends one digest per run.
- `src/digest.py` builds the digest email (pure: no database, network, clock, or print).
- `src/matching.py` holds the one shared keyword matcher used by both jobs.
- `src/sendemail.py` sends email over SMTP, or prints it when `RAINCHECK_DRY_RUN` is set.
- `src/local_runner.py` is the local daily runner for macOS: launchd starts it, it runs the eBay, deal, and watch jobs with per-job daily stamps, and it emails every problem (RC-25).
  It also holds `yahoo.lock`, which keeps its Yahoo jobs and a price update of the website from reading at the same time (RC-34c).
  After a good day's watch job it starts `src/seller_lookup.py`, which learns seller usernames and review counts for the website (RC-34d2), sizes that titles do not give (RC-34e2), and which listings sold, at what price (RC-35a).
- `src/website_server.py` serves the local website of everything still open, on `127.0.0.1:8734` (RC-34b), and the sold listings at `/sold` (RC-35b); its box rules, order menu, and pages are in `src/watch/website.py`.
- `src/website_accounts.py` holds the website's password hashes, `check_login`, and the command that makes accounts (RC-37a); every page needs a login, except the login page and the pages of `create account` and `forgot password`, and `src/website_server.py` keeps the sessions.
- `src/website_mail.py` holds the words of the website's emails and the one background thread that sends them and deletes old codes and requests (RC-38a).
- A normal account's clicks (RC-37c) are spent at `POST /open` in `src/website_server.py`; what such a user may see is decided in `src/watch/website.py`, where a row becomes HTML.
- `src/watch/hand.py` holds the bouncing hand that shows a normal user's clicks left: its style, script, and size, and the addresses of its four pictures (RC-37c2).
- `src/watch/short_title.py` makes the page's short title and the size from the seller's title, with the word lists in `src/watch/title_words.py` (RC-34e1).
- `src/watch/page_size.py` reads a size from an auction page, much more strictly than from a title; both share `src/watch/size_patterns.py` (RC-34e2).
- `scripts/capture_fixtures.py` records live Yahoo and eBay fixtures; only a human runs it (it needs real credentials).
- `docs/BACKLOG.md` is the prioritized feature list; `docs/specs/` holds one approved spec per feature.
- `.codex/agents/` defines the Codex subagents `planner`, `test_writer`, `implementer`, `reviewer`, and `verifier`.
  They are ported from `.claude/agents/` (the Claude Code versions); keep their role instructions in sync when either changes.
  Model names and effort settings are provider-specific.

## Setup and commands

- `python3 -m venv .venv && .venv/bin/python -m pip install -r requirements-dev.txt`
- Run the tests: `.venv/bin/python -m pytest` from the repository root.
  The suite must pass fully, with no warnings: `pyproject.toml` turns `ResourceWarning` and unraisable exceptions into errors, so a leaked database connection fails the suite.
- Create or rebuild a database: `python3 src/db.py --seed`.
- Safe manual runs: set `RAINCHECK_DRY_RUN=1` (prints the email instead of sending) and `RAINCHECK_DB_PATH=<temp file>` (never the real database).

## Rules that are never broken

- Never read, print, or commit `.env` or any secret.
- Never commit any `*.db` file; `src/raincheck.db` is untracked and holds the user's real data.
- Never read, write, migrate, or delete the user's real `src/raincheck.db`; use a throwaway copy via `RAINCHECK_DB_PATH`.
  A schema change ships with a migration in `MIGRATIONS` and a written, backup-first upgrade procedure in its spec.
- Tests never touch the network, never send email, and never use the real database (the fixtures in `tests/conftest.py` enforce this).
- Parameterized SQL only; single-value tuples need a trailing comma; every `UPDATE` and `DELETE` has a `WHERE`.
- Every network call has a timeout.
- Every database function closes its connection on every path, including errors.
- HTML built from scraped data is escaped with `html.escape(..., quote=True)`, and only `http`/`https` URLs become links or images.
- Never use the em dash character; use a plain dash.
- In Markdown, put each full sentence on its own line.
- Commit messages never include a Co-Authored-By trailer or any AI attribution.
- Never manually edit auto-generated files.

## Notion logging for RainCheck

During RainCheck work, save the following useful outcomes from Codex or Claude interactions in the existing Notion pages under School / RainCheck (https://app.notion.com/p/370206c9544a80549a25e17b80cd1207).
This is standing authorization to save these outcomes without asking again each time.
Keep concise records of the outcomes, rather than full chat transcripts or routine progress messages.

- **Design decisions and open design questions:** use Design Decisions (https://app.notion.com/p/426206c9544a81f89028f30f55f5073d), following the existing decision fields and Pending-toggle rules in this file.
- **Teach-back and interview preparation questions:** use Interview Q&A (https://app.notion.com/p/426206c9544a814f85a0e556269e039a), with the pull request, relevant files, and a short answer to say out loud.
- **Substantive learning explanations worth revisiting:** use Education (https://app.notion.com/p/370206c9544a80f797f0c2d20cbb97e1), updating the matching topic page or creating a clearly named topic page beneath it.
- **Durable project facts, implementation caveats, or operating notes:** use Important Project Notes (https://app.notion.com/p/371206c9544a8075b0f0dea832c69a23).
  Keep feature specifications and implementation handoffs in the repository as required by the feature workflow, and link them from Notion when useful.

Read the destination before editing, reuse existing entries instead of duplicating them, and preserve the user's notes.
Save each outcome in the most appropriate destination and link related records when useful.
Never save secrets.
Complete applicable logging before the final response, verify the saved content, and include links to the entries added or updated.
Check the current Notion connection instead of assuming Codex lacks access.
If Notion is unavailable or a save fails, say exactly what was not saved and include the intended entries in the final response for later saving.

## How to work on a feature

The user is learning and prioritizes quality, simplicity, robustness, and long-term maintainability over speed.
Explain what each step does and why, suggest better alternatives, and flag tradeoffs.

The user makes the design decisions, so present each one fairly:

- Give at least two genuinely viable options, each with its real strengths and real costs; never pad with a strawman alternative.
- Say plainly when options are close, and name the situations that favor each option, such as scale, team size, or how often something changes.
- Do not share a lean before the user chooses, because hearing one first anchors the choice.
  Let the user pick and give a reason, then share the lean (labeled as a lean) and, if it differs, why.
  Share it earlier only if the user asks.
- Under each option's strengths and costs, give a brief concrete RainCheck example (a real gate, listing, file, or number) so the tradeoff is intuitive, and say plainly when a cost is negligible at RainCheck's scale.
- The user often answers a numbered list one item at a time by voice.
  When one item is settled, resend the remaining unanswered items in full so they never have to scroll back.
- Every settled design decision gets an entry on the Notion page "Design Decisions" (School / RainCheck, https://app.notion.com/p/426206c9544a81f89028f30f55f5073d): the date, the options considered, the choice, the user's reason, and where it is applied.
  Without Notion access, list the new decisions in your final message so the user can add them.
- While a question is open, give it a toggle under "Pending" on that page for the user's own notes.
  When it is settled, add the decision beneath their notes inside the same toggle; never edit or delete the user's notes.

The main session is the orchestrator: it runs each stage by asking the matching subagent by name (for example "Have planner write the spec for RC-04"), checks the result itself, and only advances when a stage actually passes.
Codex does not enforce the subagents' read-only rules or isolate them in separate worktrees, so the orchestrator checks `git status` after each stage and keeps the implementer on the feature branch.

Codex subagent defaults for the Plus plan are:

| Agent | Model | Effort |
| --- | --- | --- |
| `planner` | `gpt-6-sol` | `medium` |
| `test_writer` | `gpt-6-luna` | `high` |
| `implementer` | `gpt-6-luna` | `high` |
| `reviewer` | `gpt-6-sol` | `high` |
| `verifier` | `gpt-6-luna` | `medium` |

For complex implementation such as RC-03 or RC-11, explicitly invoke `implementer` with `gpt-6-sol` and `high` effort.
The implementer agent file leaves its model settings unset so that this explicit choice overrides the project defaults in `.codex/config.toml`.

Every backlog item goes through these stages in order:

1. **Plan** (`planner`): write `docs/specs/<ID>-<slug>.md` from `docs/specs/TEMPLATE.md`, with testable acceptance criteria and an explicit out-of-scope list.
   Read every file the feature touches first; confirm external API behavior from official docs.
   Put decisions that belong to the user under "Open questions" with a recommendation.
2. **Approve:** the user reads and approves the spec; record their decisions in a "Resolved" note.
   Nothing is built from an unapproved spec.
3. **Test** (`test_writer`): write failing tests from the spec (not from an implementation), and confirm each fails for the right reason.
4. **Implement** (`implementer`): make the tests pass on a feature branch without editing the tests.
5. **Review** (`reviewer`): review the full diff against the spec with fresh context.
   Fix findings, including small pre-existing issues you notice (lint, flaky tests, leaks); record spec changes as dated "Amendments".
6. **Verify** (`verifier`): run the real entry points against a throwaway database with dry run on.
   For anything visual (the digest email), render it at phone (375px) and desktop widths and fix layout flaws.
7. **Merge:** push the branch and open a pull request; the user reviews and merges it.
8. **Teach-back:** quiz the user with about five interview-style questions on the pull request, ideally before the merge.
   Every question then goes on the Notion page "Interview Q&A" (School / RainCheck, https://app.notion.com/p/426206c9544a814f85a0e556269e039a) as a toggle with the pull request, the relevant files, and a short answer to say out loud.
   Without Notion access, put the questions and answers in your final message so the user can add them.

After a merge that changes the database schema or untracks files, the user's real database needs a careful, backup-first step on their machine; follow the procedure in that feature's spec.

## Where the project stands (2026-12-21)

- Merged: RC-01 through RC-22, RC-23a (offline evaluation harness comparing keyword matching with Claude matching), RC-24a (the read-only watch pipeline, PR #43), RC-24b (shared gates, watch config, review page, and stored runs, PRs #44 and #45), and RC-25 (the local daily runner, PR #46).
  The AWS account is suspended, so the Lambda does not run; the daily run moves to the user's Mac through `src/local_runner.py`.
- The user's real database is upgraded with each schema change through the backup-first procedure in that feature's spec.
  Backups from each upgrade are in `~/RainCheck-backups`; ask the user before assuming which version their database is at.
- On 2026-11-28 the project pivoted from deal finding to listing finding: RC-23's per-item Claude matching is parked, and the active work is RC-24, the watch pipeline.
  Read `docs/specs/RC-24-watch-pipeline.md` first: it records every settled decision with the user's reason, outlines RC-24a to RC-24e, and gives RC-24a's acceptance criteria.
  RC-24a was built on branch `rc-24-watch-pipeline` and merged into `main`.
  All eight RC-24a design questions are settled and recorded in the spec's "Decisions on the RC-24a open questions" section; do not reopen them.
- Handoff, 2026-12-23:
  1. The daily run works on the user's Mac; see the README section "Running daily on your Mac (RC-25)".
     The daily run uses whatever branch is checked out in the main checkout, so keep that checkout on `main` and do feature work in worktrees (D70).
  2. RC-24c1 (the bids email, `docs/specs/RC-24c1-bids-email.md`) is merged in [PR #49](https://github.com/nicholassukhdeo1/RainCheck/pull/49): `watch_run.py --email` sends each new survivor once, and the Mac's database was upgraded for it.
     The watched brands are Rick Owens, Kapital, Number Nine, Undercover, Visvim, Vetements, Chrome Hearts, and Supreme; only Undercover has a minimum price, ¥8,000 (D87, `config/watches.toml`).
     RC-26 (`docs/specs/RC-26-one-daily-email.md`), merged in [PR #52](https://github.com/nicholassukhdeo1/RainCheck/pull/52), puts every brand in one daily email, most bids first (D88, D89): the runner has one `watch` job, which runs `watch_run.py --all-brands --email`.
     RC-27 (`docs/specs/RC-27-name-search.md`), merged in [PR #54](https://github.com/nicholassukhdeo1/RainCheck/pull/54), adds a whole-site search for a brand's name to its brand page (D91, D92, D93).
     RC-28 (`docs/specs/RC-28-several-searches.md`), merged in [PR #55](https://github.com/nicholassukhdeo1/RainCheck/pull/55), allows several name searches per brand, and gives each listing one row in the email, whichever brands find it (D94).
     Every brand gets its three most common spellings as name searches (D95).
     RC-29 (`docs/specs/RC-29-name-filter.md`), merged in [PR #57](https://github.com/nicholassukhdeo1/RainCheck/pull/57), keeps a listing without the brand's Yahoo tag only if it is in a clothing section and names the brand in its title; it is loose on purpose (D96).
     RC-30 (`docs/specs/RC-30-chrome-hearts.md`), merged in [PR #60](https://github.com/nicholassukhdeo1/RainCheck/pull/60), [PR #61](https://github.com/nicholassukhdeo1/RainCheck/pull/61), and [PR #63](https://github.com/nicholassukhdeo1/RainCheck/pull/63), adds Chrome Hearts under its own rules: men's clothing only, over ¥35,000 with a bid or over ¥10,000 with more than 5 bids (D97, D98, D99).
     Six sellers are banned for every brand, and one trusted store's Chrome Hearts listings need only a bid; both lists hold hashes, because the repository is public, so never write a seller ID here.
     To add a brand or change its name searches, follow `.claude/skills/add-brand/SKILL.md`; its check, `src/brand_check.py`, decides which spellings need quotation marks.
     RC-31 (`docs/specs/RC-31-retry-failed-brand.md`), merged in [PR #64](https://github.com/nicholassukhdeo1/RainCheck/pull/64), tries a brand that could not be checked again at the next hourly starts, at most 3 times (D100, D101).
     What a retry finds comes in a second email whose subject starts with `RainCheck RETRY:`.
     RC-24c2 (`docs/specs/RC-24c2-types-and-skip-lists.md`, approved on 2026-12-23) is built in pieces.
     RC-24c2a, merged in [PR #65](https://github.com/nicholassukhdeo1/RainCheck/pull/65), blocks Hexa, adidas, Veja, and Converse for Rick Owens (D80).
     RC-24c2b, merged in [PR #67](https://github.com/nicholassukhdeo1/RainCheck/pull/67), shows each listing's item type in the email and removes nothing; the `remove-seller-ids` branch it needed was merged in [PR #66](https://github.com/nicholassukhdeo1/RainCheck/pull/66).
     Next is RC-24c2c (one daily page for listings without a type, D81, D103), which waits until the user has checked the types for a few days.
     RC-32, merged in [PR #69](https://github.com/nicholassukhdeo1/RainCheck/pull/69), adds Supreme: ¥25,250 or more with a bid, or over ¥20,000 with more than 20 bids, from any seller who is not banned (D105, D106, which replaces D86).
     RC-33 in `docs/BACKLOG.md`, price checks in an auction's last minutes, needs the user's decisions and a price sample first.
     RC-36 in `docs/BACKLOG.md`, sizes from photos with a fine-tuned model, is on hold until CARC and the AWS account are available (D125 to D127).
     RC-34 (`docs/specs/RC-34-website.md`, a website of everything still open) is approved and built in pieces.
     RC-34a, merged in [PR #70](https://github.com/nicholassukhdeo1/RainCheck/pull/70), stores what the website shows.
     RC-34b, the server and the page (`src/website_server.py`), is merged in [PR #71](https://github.com/nicholassukhdeo1/RainCheck/pull/71) and was installed on the Mac on 2026-12-23.
     RC-34c, the price update when the page is opened, is merged in [PR #72](https://github.com/nicholassukhdeo1/RainCheck/pull/72), and the website's photo size in [PR #73](https://github.com/nicholassukhdeo1/RainCheck/pull/73).
     RC-34d (`docs/specs/RC-34d-bids-order-sellers.md`, approved on 2026-12-23) is built in two pieces.
     RC-34d1, database version 9, the bid count, and the order menu, is merged in [PR #74](https://github.com/nicholassukhdeo1/RainCheck/pull/74).
     The Mac's database was at version 9 from 2026-12-23 to 2026-12-24.
     RC-34d2, the seller lookup (`src/seller_lookup.py`), is merged in [PR #75](https://github.com/nicholassukhdeo1/RainCheck/pull/75) and live on the Mac since 2026-12-23.
     After the daily email the runner opens one auction page per new seller, at most 60 a night and 5 seconds apart, so names appear after the next daily check (README, "Seller names and reviews").
     RC-34e (`docs/specs/RC-34e-short-titles-and-size.md`, approved on 2026-12-23), a short title and a size under each photo, is built in two pieces.
     RC-34e1, the title and the size that the title gives, is merged in [PR #76](https://github.com/nicholassukhdeo1/RainCheck/pull/76).
     RC-34e2, sizes from auction pages inside the nightly lookup, is merged in [PR #78](https://github.com/nicholassukhdeo1/RainCheck/pull/78).
     The Mac's database has been at version 11 since 2026-12-24.
     RC-35 (`docs/specs/RC-35-sold-listings.md`, approved on 2026-12-24), a page of sold listings with their final price, is built in two pieces (D123).
     RC-35a, database version 11 and saving each sale, comes first; RC-35b, the page, comes second.
     RC-35a is merged in [PR #79](https://github.com/nicholassukhdeo1/RainCheck/pull/79) and live on the Mac since 2026-12-24.
     It also raises the nightly lookup's cap from 40 to 60 auction pages.
     RC-35b, the page at `/sold` with its brand filter and order menu, is merged in [PR #80](https://github.com/nicholassukhdeo1/RainCheck/pull/80) and live on the Mac since 2026-12-24.
     With it, the two pages link to each other as `sold` and `open` at the right end of the menu's line, and every word on the website is lowercase (D124).
     To change a word of a title, edit the lists in `src/watch/title_words.py` in a pull request that shows each changed title before and after (README, "Short titles and sizes").
     RC-37 (`docs/specs/RC-37-login-and-clicks.md`, approved on 2026-12-25), a login page and a limit of 3 clicks per user, is built in four pieces.
     RC-37a, accounts, the login page, sessions, `log out`, and database version 12, is merged in [PR #82](https://github.com/nicholassukhdeo1/RainCheck/pull/82) and live on the Mac since 2026-12-25.
     The user's admin account exists.
     RC-37b, the fades after a login, is merged in [PR #84](https://github.com/nicholassukhdeo1/RainCheck/pull/84) and live on the Mac since 2026-12-25.
     RC-37c1, normal accounts, the limit of 3, the references, and the hidden seller names and titles, is merged in [PR #85](https://github.com/nicholassukhdeo1/RainCheck/pull/85) and live on the Mac since 2026-12-25.
     RC-37c2, the hand, is merged in [PR #86](https://github.com/nicholassukhdeo1/RainCheck/pull/86) and live on the Mac since 2026-12-25.
     The header, a drawing and the tab's picture on the open and sold pages (D140), is in its own pull request after it.
     RC-38 (`docs/specs/RC-38-create-account-and-forgot-password.md`, approved on 2026-12-25), creating an account and forgot password, is built in four pieces (D141 to D145).
     RC-38a, database version 13, the address check, sending to a chosen address, the background sender (`src/website_mail.py`), and storing and checking codes, is merged in [PR #88](https://github.com/nicholassukhdeo1/RainCheck/pull/88) and live on the Mac since 2026-12-25.
     The Mac's database has been at version 13 since then.
     RC-38b, `forgot password` for normal accounts, is merged in [PR #89](https://github.com/nicholassukhdeo1/RainCheck/pull/89) and live on the Mac since 2026-12-25.
     RC-38c, the admin's page `/requests` with `approve` and `decline`, the line on the admin's open listings, and the login of a person who is still waiting, is merged in [PR #90](https://github.com/nicholassukhdeo1/RainCheck/pull/90) and live on the Mac since 2026-12-25.
     RC-38d, `create account`, the last piece, is in its pull request.
     Socks are dropped for every brand, through the shared `[[negative_keywords]]` list at the top of `config/watches.toml`, even from the trusted store (D104).
  3. When AWS access returns, upgrade the production database with the README's "Upgrading a database to schema version 13" steps, and follow the README's "When AWS returns" steps (D76): turn off the `DailySchedule` schedule first, then set its `State` to `DISABLED` in `template.yaml`, and keep `RAINCHECK_LOCAL_JOBS=ebay,watch` on the Mac, so the old deal email stays off.
     Never upload a local database over the production one.
  The user, not you, decides every open design choice: give at least two viable options with a concrete RainCheck example each, and share any lean only after they choose.
  The user's prompt edit, description data, and type experiment are saved on the local branch `wip-local-notes-and-eval`; do not push it, because the description data's photo links can identify sellers.
- Labeled data and experiments behind RC-24: `eval/sneaker_labeling/` (874 hand-labeled sold Rick Owens listings, item types, descriptions) and `eval/text_models/` (rule versus model comparisons; the type classifier is the rule first with a text model as fallback).
- Read each item's "Depends on" and "Touches" lines in `docs/BACKLOG.md` first; items touching `src/schema.sql`, `src/db.py`, or `src/catalog.json` must not run in parallel.
- AWS work must use the project's single region, `us-east-2`.
