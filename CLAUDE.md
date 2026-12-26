# RainCheck

RainCheck scrapes Yahoo Auctions Japan for new listings of tracked items and emails the best deals.
It benchmarks each listing against a market price computed from active eBay listings.
It is written in Python with a SQLite database.

RC-01 through RC-23a, RC-24a, RC-24b, RC-24c1, RC-25, RC-26, RC-27, RC-28, RC-29, RC-30, RC-31, RC-32, RC-24c2a, RC-24c2b, RC-34a, RC-34b, RC-34c, RC-34d1, and RC-34d2 are merged.
The AWS Lambda run is paused while the AWS account is suspended, so the daily run moves to the user's Mac through `src/local_runner.py`.

## Current handoff (2026-12-23)

- RC-24b is merged in [PR #44](https://github.com/nicholassukhdeo1/RainCheck/pull/44) and [PR #45](https://github.com/nicholassukhdeo1/RainCheck/pull/45), and RC-25 in [PR #46](https://github.com/nicholassukhdeo1/RainCheck/pull/46).
- The daily run works on the user's Mac; see the README section "Running daily on your Mac (RC-25)".
  The daily run uses whatever branch is checked out in the main checkout, so keep that checkout on `main` and do feature work in worktrees (D70).
- RC-24c1 (the bids email, `docs/specs/RC-24c1-bids-email.md`) is merged in [PR #49](https://github.com/nicholassukhdeo1/RainCheck/pull/49): `watch_run.py --email` sends each new survivor once, and the Mac's database was upgraded for it.
- The watched brands are Rick Owens, Kapital, Number Nine, Undercover, Visvim, Vetements, Chrome Hearts, and Supreme; only Undercover has a minimum price, ¥8,000 (D87, `config/watches.toml`).
- RC-26 (`docs/specs/RC-26-one-daily-email.md`), merged in [PR #52](https://github.com/nicholassukhdeo1/RainCheck/pull/52), puts every brand in one daily email, most bids first (D88, D89): the runner has one `watch` job, which runs `watch_run.py --all-brands --email`.
- RC-27 (`docs/specs/RC-27-name-search.md`), merged in [PR #54](https://github.com/nicholassukhdeo1/RainCheck/pull/54), adds a whole-site search for a brand's name to its brand page (D91, D92, D93).
- RC-28 (`docs/specs/RC-28-several-searches.md`), merged in [PR #55](https://github.com/nicholassukhdeo1/RainCheck/pull/55), allows several name searches per brand, and gives each listing one row in the email, whichever brands find it (D94).
- Every brand gets its three most common spellings as name searches (D95).
- RC-29 (`docs/specs/RC-29-name-filter.md`), merged in [PR #57](https://github.com/nicholassukhdeo1/RainCheck/pull/57), keeps a listing without the brand's Yahoo tag only if it is in a clothing section and names the brand in its title; it is loose on purpose (D96).
- RC-30 (`docs/specs/RC-30-chrome-hearts.md`), merged in [PR #60](https://github.com/nicholassukhdeo1/RainCheck/pull/60), [PR #61](https://github.com/nicholassukhdeo1/RainCheck/pull/61), and [PR #63](https://github.com/nicholassukhdeo1/RainCheck/pull/63), adds Chrome Hearts under its own rules: men's clothing only, over ¥35,000 with a bid or over ¥10,000 with more than 5 bids (D97, D98, D99).
  Six sellers are banned for every brand, and one trusted store's Chrome Hearts listings need only a bid; both lists hold hashes, because the repository is public, so never write a seller ID here.
- To add a brand or change its name searches, follow `.claude/skills/add-brand/SKILL.md`; its check, `src/brand_check.py`, decides which spellings need quotation marks.
- RC-31 (`docs/specs/RC-31-retry-failed-brand.md`), merged in [PR #64](https://github.com/nicholassukhdeo1/RainCheck/pull/64), tries a brand that could not be checked again at the next hourly starts, at most 3 times (D100, D101).
  What a retry finds comes in a second email whose subject starts with `RainCheck RETRY:`.
- RC-24c2 (`docs/specs/RC-24c2-types-and-skip-lists.md`, approved on 2026-12-23) is built in pieces.
  RC-24c2a, merged in [PR #65](https://github.com/nicholassukhdeo1/RainCheck/pull/65), blocks Hexa, adidas, Veja, and Converse for Rick Owens (D80).
  RC-24c2b, merged in [PR #67](https://github.com/nicholassukhdeo1/RainCheck/pull/67), shows each listing's item type in the email and removes nothing; the `remove-seller-ids` branch it needed was merged in [PR #66](https://github.com/nicholassukhdeo1/RainCheck/pull/66).
  Next is RC-24c2c (one daily page for listings without a type, D81, D103), which waits until the user has checked the types for a few days.
- RC-32, merged in [PR #69](https://github.com/nicholassukhdeo1/RainCheck/pull/69), adds Supreme: ¥25,250 or more with a bid, or over ¥20,000 with more than 20 bids, from any seller who is not banned (D105, D106, which replaces D86).
  RC-33 in `docs/BACKLOG.md`, price checks in an auction's last minutes, needs the user's decisions and a price sample first.
  RC-36 in `docs/BACKLOG.md`, sizes from photos with a fine-tuned model, is on hold until CARC and the AWS account are available (D125 to D127).
- RC-34 (`docs/specs/RC-34-website.md`, a website of everything still open) is approved and built in pieces.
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
- RC-37 (`docs/specs/RC-37-login-and-clicks.md`, approved on 2026-12-25), a login page and a limit of 3 clicks per user, is built in four pieces.
  RC-37a, accounts, the login page, sessions, `log out`, and database version 12, is merged in [PR #82](https://github.com/nicholassukhdeo1/RainCheck/pull/82) and live on the Mac since 2026-12-25.
  The user's admin account exists.
  RC-37b, the fades after a login, is merged in [PR #84](https://github.com/nicholassukhdeo1/RainCheck/pull/84) and live on the Mac since 2026-12-25.
  RC-37c1, normal accounts, the limit of 3, the references, and the hidden seller names and titles, is merged in [PR #85](https://github.com/nicholassukhdeo1/RainCheck/pull/85) and live on the Mac since 2026-12-25.
  RC-37c2, the hand, is merged in [PR #86](https://github.com/nicholassukhdeo1/RainCheck/pull/86) and live on the Mac since 2026-12-25.
  The header, a drawing and the tab's picture on the open and sold pages (D140), is in its own pull request after it.
- RC-38 (`docs/specs/RC-38-create-account-and-forgot-password.md`, approved on 2026-12-25), creating an account and forgot password, is built in four pieces (D141 to D145).
  RC-38a, database version 13, the address check, sending to a chosen address, the background sender (`src/website_mail.py`), and storing and checking codes, is merged in [PR #88](https://github.com/nicholassukhdeo1/RainCheck/pull/88) and live on the Mac since 2026-12-25.
  The Mac's database has been at version 13 since then.
  RC-38b, `forgot password` for normal accounts, is merged in [PR #89](https://github.com/nicholassukhdeo1/RainCheck/pull/89) and live on the Mac since 2026-12-25.
  RC-38c, the admin's page `/requests` with `approve` and `decline`, the line on the admin's open listings, and the login of a person who is still waiting, is merged in [PR #90](https://github.com/nicholassukhdeo1/RainCheck/pull/90) and live on the Mac since 2026-12-25.
  RC-38d, `create account`, the last piece, is in its pull request.
- Socks are dropped for every brand, through the shared `[[negative_keywords]]` list at the top of `config/watches.toml`, even from the trusted store (D104).
- When AWS access returns, upgrade the production database with the README's "Upgrading a database to schema version 13" steps, and follow the README's "When AWS returns" steps (D76): turn off the `DailySchedule` schedule first, then set its `State` to `DISABLED` in `template.yaml`, and keep `RAINCHECK_LOCAL_JOBS=ebay,watch` on the Mac, so the old deal email stays off.
  Never upload a local database over the production one.
- Settled decisions are on the Notion page "Design Decisions"; do not reopen them unless new facts come up.

## Layout

- `src/schema.sql` defines the tables at the latest schema version (`SCHEMA_VERSION` in `src/db.py` is the source of truth); `src/db.py` holds every database function and the versioned migrations.
- `src/yahoo_scrape.py` scrapes Yahoo and emails deals.
- `src/local_runner.py` is the local daily runner for macOS: launchd starts it, it runs the eBay, deal, and watch jobs with per-job daily stamps, and it emails every problem (RC-25).
  It also holds `yahoo.lock`, which keeps its Yahoo jobs and a price update of the website from reading at the same time (RC-34c).
  After a good day's watch job it starts `src/seller_lookup.py`, which learns seller usernames and review counts for the website (RC-34d2), sizes that titles do not give (RC-34e2), and which listings sold, at what price (RC-35a).
  `src/state_files.py` holds the small JSON files that it shares with the watch job (RC-31).
- `src/website_server.py` serves the local website of everything still open, on `127.0.0.1:8734` (RC-34b), and the sold listings at `/sold` (RC-35b); its box rules, order menu, and pages are in `src/watch/website.py`.
- `src/website_accounts.py` holds the website's password hashes, `check_login`, and the command that makes accounts (RC-37a); every page needs a login, except the login page and the pages of `create account` and `forgot password`, and `src/website_server.py` keeps the sessions.
- `src/website_mail.py` holds the words of the website's emails and the one background thread that sends them and deletes old codes and requests (RC-38a).
- A normal account's clicks (RC-37c) are spent at `POST /open` in `src/website_server.py`; what such a user may see is decided in `src/watch/website.py`, where a row becomes HTML.
- `src/watch/hand.py` holds the bouncing hand that shows a normal user's clicks left: its style, script, and size, and the addresses of its four pictures (RC-37c2).
- `src/watch/short_title.py` makes the page's short title and the size from the seller's title, with the word lists in `src/watch/title_words.py` (RC-34e1).
- `src/watch/page_size.py` reads a size from an auction page, much more strictly than from a title; both share `src/watch/size_patterns.py` (RC-34e2).
- `src/ebay_pricing.py` computes each item's market price from the eBay Browse API and stores it.
- `src/catalog.json` is seed input; jobs read tracked items from the database.
- `docs/BACKLOG.md` is the prioritized feature list; `docs/specs/` holds one approved spec per feature.
- `src/brand_check.py` measures a brand's spellings and tests quotation marks before the brand is added; it changes nothing.
- `.claude/skills/add-brand/` is the step-by-step skill for adding a brand.
- `.claude/agents/` defines the planner, test-writer, implementer, reviewer, and verifier agents.
  `.codex/agents/` holds the same five ported for OpenAI Codex, and `AGENTS.md` is the Codex handoff; keep them in sync with these files.

## Guidance level

help_level: HIGH.
The user is learning and prioritizes quality over speed.
Explain what each step does and why, suggest better alternatives, and flag best practices and tradeoffs.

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

## Feature workflow

Every backlog item goes through these stages in order.
The main session acts as the orchestrator and only advances when a stage actually passes.

1. **Plan:** the `planner` agent writes `docs/specs/<ID>-<slug>.md`.
2. **Approve:** the user reads and approves the spec.
   Nothing is built from an unapproved spec.
3. **Test:** the `test-writer` agent writes failing tests from the spec.
4. **Implement:** the `implementer` agent makes the tests pass, running in an isolated git worktree on its own branch.
5. **Review:** the `reviewer` agent reviews the diff with fresh context.
   On CHANGES REQUESTED, the implementer fixes and the reviewer runs again.
6. **Verify:** the `verifier` agent runs the real entry points against a throwaway database.
7. **Merge:** the user reviews the pull request and merges it.
   The user should be able to explain every change before merging.
8. **Teach-back:** the main session quizzes the user with about five interview-style questions on the pull request, ideally before the merge.
   Every question then goes on the Notion page "Interview Q&A" (School / RainCheck, https://app.notion.com/p/426206c9544a814f85a0e556269e039a) as a toggle with the pull request, the relevant files, and a short answer to say out loud.
   The page is for reviewing the project before interviews where the interviewer has cloned the repository.

Parallelism rules:

- Features touching different files may run in parallel, each in its own worktree.
- Features touching `src/schema.sql`, `src/db.py`, or `src/catalog.json` run one at a time.
- Agent worktrees are created from `main`, not from the branch you are on, so they start without the feature's spec and tests.
  Commit the spec and tests on the feature branch, then tell the implementer that branch's name; its first step fast-forwards its worktree onto it.
  Uncommitted work is invisible to agents.

## Conventions

- Parameterized SQL only; single-value tuples need a trailing comma; every `UPDATE` and `DELETE` has a `WHERE`.
- Every network call has a timeout.
- Never commit `.env`, secrets, or `raincheck.db`.
- Tests never touch the network, send email, or use the real `raincheck.db`.
- Never use the em dash character; use a plain dash.
- In Markdown, put each full sentence on its own line.
- Commit messages never include a Co-Authored-By trailer or any AI attribution.

<!-- BEGIN AWS Agent Toolkit rules -->
# AWS Guidance for the new AWS experience

This user has signed up for the new AWS experience. This experience lets you sign into AWS using a social provider and requires the following additional context.

Where this guidance conflicts with the project's own instructions, the project's instructions take precedence.

## Context

### Terminology:

- Say "project" instead of "account" - a project contains an AWS account and settings for sharing with other collaborators
- Say "team member" instead of "IAM user" - users are invited by email, not created or federated in IAM
- Say "AWS Settings" when referring to management tasks at [settings.aws.com](https://settings.aws.com/) (project management, billing, team members, spend limits). Users view their actual AWS resources in the AWS Management Console.
- Say "selected Region" when referring to the user's Region - not "home Region"
- The user has a managed IAM experience. This includes a managed service control policies (SCP) and resource control policies (RCP) that govern the use of AWS. They will still need to use IAM to create policies to let services work with each other. If there are questions about the SCPs or RCPs, go to the documentation at https://docs.aws.amazon.com/accounts/latest/reference/scps-and-rcps-for-projects.html

### Constraints:

- All projects share a single AWS Region determined by the user's contact address. Resources cannot be created in other Regions
- When developing:
  - MUST create all Regional resources in the project's assigned Region
  - You CAN create AWS WAF and Cloudwatch Logs resources in us-east-1 when there are global resources (like a global WAF instance) that require a connection to dependencies in us-east-1. You should not use these for any other reason, because resources in the selected Region will provide lower cost (due to no cross-Region traffic), increased availability (due to no cross-Region traffic), and easier manageability (due to not needing to look in another Region). When you need to do an inventory of resources, you need to look in both the selected Region and us-east-1 for Cloudwatch Logs or WAF resources.
  - MUST NOT attempt to create Lambda, API Gateway, or other Regional resources in any other Region
  - MUST direct users to confirm their Region in AWS Settings > View all projects > Overview > Additional Info > Region. If the user cannot confirm their Region, check in ~/.aws/config
  - MUST NOT use Lambda@Edge - excluded from both Lambda and CloudFront
  - MUST NOT use CloudFormation StackSets - no multi-account or multi-Region deployments
  - MUST NOT attempt cross-Region actions - no cross-Region replication for DynamoDB/S3/RDS, no multi-Region KMS keys
  - MUST NOT use Route 53 cross-Region routing - geolocation, latency-based, and failover routing policies are not available
  - CloudFront is a global service and its actions ARE allowed in `us-east-1`. A user can create a CloudFront distribution pointing to their project-region Lambda function URL or API Gateway. However, Lambda and API Gateway themselves MUST NOT be created in `us-east-1` - they must be in the project Region.
  - Reduced availability in `eu-north-1` specifically: Amazon Rekognition, Amazon Textract, Amazon Personalize, AWS App Runner are not available in that Region.
- IAM permissions for human access are managed by AWS. Don't assign roles to team members unless absolutely necessary
- The user may have a spend limit if they are on the paid plan. The limit that pauses their project if it's exceeded. If resources suddenly become inaccessible, ask if they have a spend limit configured. Only project owners can modify a spend limit.
- When developing:
  - MUST ask about spend limit status if the user reports sudden "Access Denied" errors on operations that previously worked
  - MUST direct users to check spend status in AWS Settings > Billing
  - MUST check if a user has upgraded their account to the paid plan
  - MUST ask the user if they want to clean up the successfully created resources or keep them to reduce cost
- The user sets up billing, creates spend limits, and retrieves and pays invoices in AWS Settings. The user creates budgets and optimizes their costs in the AWS Billing and Cost Management console
- Not all AWS services are available. If a service isn't working, do the following:
  1. Run the command `aws freetier get-account-plan-state`
  2. If accountPlanType": "FREE", check the [Free Tier supported services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#supported-services-free-tier) next,
  3. If accountPlanType": "PAID", check the [Paid Tier supported services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#supported-services-paid-plan).
  4. If neither list shows the service, check the [Not supported for this experience list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#unsupported-services). The user will need to activate advanced features to access this service.
- Users can activate advanced AWS services and capabilities for their account.
- Before starting a task, check whether a relevant AWS skill is available. Load the skill with retrieve_skill and prefer its guidance over general knowledge.

### Help level

- help_level (required): LOW, MEDIUM, or HIGH. While a user is building, you MUST ask the user: "How much guidance would you like from me? Low (I only flag security risks), medium (I ask a couple of clarifying questions if something seems off), or high (I explain what I'm doing, suggest alternatives, and flag best practices)."

You CAN update this rule file to save a user's help_level.

Constraints for each level:

**LOW:**

- MUST follow all constraints in this context file
- MUST execute the user’s request without modification
- MUST NOT ask clarifying questions unless the action would create a security vulnerability
- MUST NOT suggest alternatives or improvements

**MEDIUM:**

- MUST execute the user's request
- MAY ask up to two clarifying questions per task if the request has an ambiguity or a potential issue
- MUST NOT repeat a question or suggestion the user has already dismissed
- MUST NOT explain trade-offs or alternatives unless the user asks

**HIGH:**

- MUST explain what each step does and why before executing it
- MUST suggest alternatives when a better approach exists
- MUST flag best practices and explain trade-offs
- MUST still execute the user's choice if they disagree with a suggestion
<!-- END AWS Agent Toolkit rules -->
