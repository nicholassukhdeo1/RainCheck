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

## Where the project stands (2026-11-28)

- Merged: RC-01 through RC-22, plus RC-23a (offline evaluation harness comparing keyword matching with Claude matching).
  The daily run is live on AWS Lambda, and live keyword management (RC-21) is deployed.
- The user's real database is upgraded with each schema change through the backup-first procedure in that feature's spec.
  Backups from each upgrade are in `~/RainCheck-backups`; ask the user before assuming which version their database is at.
- On 2026-11-28 the project pivoted from deal finding to listing finding: RC-23's per-item Claude matching is parked, and the active work is RC-24, the watch pipeline.
  Read `docs/specs/RC-24-watch-pipeline.md` first: it records every settled decision with the user's reason, outlines RC-24a to RC-24e, and gives RC-24a's acceptance criteria.
  Work happens on branch `rc-24-watch-pipeline`.
  All eight RC-24a design questions are settled and recorded in the spec's "Decisions on the RC-24a open questions" section; do not reopen them.
- Handoff, 2026-11-28 (Claude Code to Codex): the next step for RC-24a is stage 2 of the feature workflow, the user's approval of the spec.
  1. Confirm with the user that `docs/specs/RC-24-watch-pipeline.md` is approved; nothing is built from an unapproved spec.
  2. Then follow "How to work on a feature": the test-writer (`.codex/agents/test_writer.toml`) writes failing tests for RC-24a's 56 acceptance criteria and commits them on `rc-24-watch-pipeline`; the implementer works in its own worktree, fast-forwarded onto that branch; then reviewer, verifier, and a pull request.
  3. After the user merges, run the teach-back and list the new interview questions and any new design decisions in your final message, because Codex has no Notion access.
  Settled for RC-24b (D28): bids above 0 is a pre-filter, so 0-bid listings are only counted and get no stored gate results; every later gate still runs on every listing with bids. RC-24a is unaffected.
  The user, not you, decides every open design choice: give at least two viable options with a concrete RainCheck example each, and share any lean only after they choose.
  Not part of RC-24a: the user's own edit to `src/prompts/listing_match_v1.md`, `.claude/launch.json`, and the uncommitted description data and type experiment in `eval/` (a separate change).
- Labeled data and experiments behind RC-24: `eval/sneaker_labeling/` (874 hand-labeled sold Rick Owens listings, item types, descriptions) and `eval/text_models/` (rule versus model comparisons; the type classifier is the rule first with a text model as fallback).
- Read each item's "Depends on" and "Touches" lines in `docs/BACKLOG.md` first; items touching `src/schema.sql`, `src/db.py`, or `src/catalog.json` must not run in parallel.
- AWS work must use the project's single region, `us-east-2`.
