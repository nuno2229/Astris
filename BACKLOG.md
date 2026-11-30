# Astris (Finance Tracker / Home Dashboard) — Backlog

> **Live document.** Updated as work progresses. Source of truth for scope = *High-Level Requirements & Summary v0.4* (PO spec, 2026-11-05).
> Every item traces back to a spec section (`§n`). Nothing here goes beyond the spec except in **§P Proposed** — and those are **not in scope until the PO approves them**.

| | |
|---|---|
| **Backlog version** | 0.36 |
| **Spec version** | v0.4 (DRAFT) |
| **Last updated** | 2026-11-29 |
| **Owner** | PO |

## How this document works

1. **Scope changes need PO approval.** Claude may suggest new requirements or improvements, but only by adding them to [§P Proposed](#p-proposed--awaiting-po-approval) with status `Awaiting approval`. They move into an epic only after the PO says yes.
2. **Gaps are flagged, not filled.** Where the spec is ambiguous or contradictory, the item goes into [§G Gaps](#g-gaps--ambiguities-in-the-spec), not into a guess.
3. **Blocked items** point to the decision (`D-n`) blocking them.
4. **Every change** gets a line in the [Changelog](#changelog).

**Status legend:** `Todo` · `In progress` · `Review` · `Done` · `Blocked (D-n)`
**Priority:** taken from the spec. The order follows the spec's §25 handoff order. Items marked **Low** are low priority per the spec. Everything else is unranked until the PO sets priorities.

---

## M. Milestones

### M1 · MVP — ✅ `Accepted by PO 2026-11-05` (P-11). Packaging below is in Review.

### M1.1 · Settings + Unraid packaging — `Review`

| Item | Covers | Status |
|---|---|---|
| Settings screen: theme Dark / Light / Match device (dark default) | E16-02 | `Review` |
| Local LLM server configured in Settings (household owner only; test connection; non-LAN address needs explicit opt-in) — PO instruction 2026-11-05 | E05-00 (new), §2 | `Review` |
| Docker image (frontend + backend, non-root, healthcheck), first-run DB setup, Compose file, Unraid template | E19-01 | `Review` (**not built yet**: no Docker on the dev Mac; startup sequence verified without a container) |
| GitHub Actions: tests on push/PR; multi-arch image to GHCR on `v*` tag | E19-02 | `Review` |
| Version visible in Settings → About (git tag in release images, `vX.Y.Z-dev` locally) — PO instruction 2026-11-05 | E19-02 | `Review` |
| Product renamed to **Astris** to match the repo (app title, image, Unraid template) | — | `Review` |
| UI pass (frontend-design + dataviz skills): night-sky identity, self-hosted fonts (offline), month "constellation" spend chart with tap/keyboard readout + table view, date-grouped activity, plain-language copy | E16, E13-06 (partial) | `Review` |
| Security hardening from automated review: strict amount parsing; LLM test resolves once and pins the IP (no DNS rebinding), blocks metadata/link-local incl. IPv6-wrapped | §23 | `Done` |
| Cookies auto-secure: HTTPS-only flag when served over HTTPS, so plain-http LAN login works | E02-06 | `Done` |

### M1 detail
Auth + households/invites + accounts + CSV/OFX import + ledger + basic mobile-first dashboard.

| Item | Covers | Status |
|---|---|---|
| Architecture + stack | E01-01, E01-03 | `Review` (docs/architecture.md) |
| Schema + DB-level tenant isolation (row-level security) | E02-01, E02-02, E02-03 (ledger part), E02-05 | `Review` |
| Per-user login, sessions, self-registration | E02-06, E02-08, E19-04 (partial) | `Review` |
| Households, invites, revocation, roles | E02-07 | `Review` |
| Accounts + per-household attribution | E02-02, E02-04 | `Review` |
| CSV + OFX/QFX import into the ledger, with dedupe + undo | E03-01, E03-02, E03-06 (partial), E09-04 (single import) | `Review` |
| Mobile-first dashboard shell, dark mode, household switcher, PWA | E16-02, E16-03, E16-04, E16-05 (partial) | `Review` |
| **Remaining before M1 is done:** PO review/acceptance; Docker image (E19-01) so it runs on Unraid | | `Todo` |

---

## D. Decisions needed (from spec §24)

| ID | Decision | Proposed answer (from spec) | Blocks | Status |
|---|---|---|---|---|
| D-1 | Core offline vs online modules | Core offline by default; online modules explicitly gated, toggleable, never auto-on | E18, E17, E14-07 | ✅ **Confirmed 2026-11-05** |
| D-2 | What/where is "Jev" (LLM model/host on Unraid)? | A llama.cpp server. URL and model are entered by the household owner in **Settings** (PO, 2026-11-05) | — | ✅ **Resolved 2026-11-05** |
| D-3 | Spec sync between Mac (Claude) and Unraid (PO) | Repo: **github.com/nuno2229/Astris** (public). Image: `ghcr.io/nuno2229/astris`. BACKLOG.md lives in the repo | — | ✅ **Resolved 2026-11-05** |
| D-4 | How far to go with native Unraid updates + multi-user self-service login/roles | **Built as proposed (2026-11-06), PO to confirm:** Unraid's own update check; opt-in in-app "update available" banner; automatic backup before database changes; rollback = pin previous tag + restore; server admin set by ADMIN_EMAIL (else first account) who can close sign-ups; backups stay on the server (never downloadable in the app) | — | ✅ **Confirmed 2026-11-07** |
| D-5 | Multi-household sharing is server-local (not cloud SaaS) | Yes. Cross-user visibility is a local scoping concern, never a network sync | E02, E19 | ✅ **Confirmed 2026-11-05** |
| D-6 | Geography / retailer scope | UK only (PO, 2026-11-06) | — | ✅ **Resolved 2026-11-06** |
| D-7 | Spending limits and cash wallet alerts are device-local only (no server-side blocking) | Alerts only, never blocking (PO "ahead", 2026-11-06) | — | ✅ **Resolved 2026-11-06** |
| D-8 | Offline FX rate cache source | (b) Opt-in daily ECB reference rates, cached locally (PO, 2026-11-06) | — | ✅ **Resolved 2026-11-06** |
| D-9 | Copilot may mutate data (scoped) vs read-only first | (b) May act, within the user's scope, after explicit confirmation (PO, 2026-11-06) | — | ✅ **Resolved 2026-11-06** |

---

## E. Epics & stories

### E01 · Scope lock & architecture — `Done` · §1, §2, §25.1
- [x] **E01-01** Architecture diagram: offline core, optional network modules, multi-tenant data model, inventory — `Done` (docs/architecture.md)
- [x] **E01-02** Scope lock sign-off by PO (resolve D-1, D-5) — `Done` (D-1, D-5 confirmed 2026-11-05)
- [x] **E01-03** Document golden rules (§2) as checkable architectural constraints — `Done` (enforced by row-level security + the isolation test suite in CI, P-8)

### E02 · Data model, auth & tenant scoping — `Done` · §3, §23, §25.2
- [x] **E02-01** Schema: users, sessions, households, memberships (roles: owner/admin/member) — `Done` (M1)
- [x] **E02-02** Schema: accounts (bank / card / cash / subscription / goal) with `owner_user_id` — `Done` (M1; bank/card/cash/savings; subscriptions and goals are their own records)
- [x] **E02-03** Schema: ledger, products, stock, budgets, shopping lists, goals — `Done`
- [x] **E02-04** Per-account household attribution: `Include` / `Hide (separate)`. Affects aggregation only, never access (§3.5) — `Done` (M1, G-11)
- [x] **E02-05** Two-layer scoping (user → household) enforced on every query layer: ledger, products, budgets, shopping list, stats, favourites, stock (§3.3) — `Done` (Postgres row-level security on every table, tested)
- [x] **E02-06** Distinct per-user login and sessions; a session never spans users (§2, §3.4) — `Done` (M1)
- [x] **E02-07** Invitations: link / email / code; explicit and revocable; revocation takes effect immediately (§3.2) — `Done` (link/code invites, revocable; email sending not built: no mail server)
- [x] **E02-08** Per-user preferences and defaults stored under the user only (§3.4) — `Done`
- [x] **E02-09** Product/price data global; user- and household-scoped product notes kept private (§3.3) — `Done` (G-8: product names shareable opt-in, notes private)
- [x] **E02-10** Encryption at rest for the local DB (§23) — `Review` (see E24-14)

### E03 · Statement parser — `In progress` · §4.1, §25.3
- [x] **E03-01** CSV import — `Done` (M1)
- [x] **E03-02** OFX / QFX import — `Done` (M1)
- [x] **E03-03** MT940 import — `Review`
- [x] **E03-04** PDF (text) import — `Review` (line reader; in/out from running balance. Real bank PDFs needed to tune — see G-12)
- [x] **E03-05** PDF (scanned) and statement images via OCR — `Review` (Tesseract in Docker/CI; verify on real scans)
- [x] **E03-06** Extract: date, merchant, category, amount, counterparty, running balance, currency — `Review` (CSV/OFX/MT940/PDF/OCR; currency per account, foreign amounts kept)
- [x] **E03-07** Bank import is the master per account; receipts and manual entries reconcile onto it (§2) — `Review` (receipts match onto bank lines, cash moves and transfers linked)
- [x] **E03-08** Prompt-injection guard: document content is data only, with structured JSON output (§23) — `Review` (JSON data payload, schema-constrained reply, allowlist validation, tested)

### E04 · Receipt scanner & unit price — `Review` · §4.2, §25.4
- [x] **E04-01** Photo upload, single and batch; multiple receipts per image — `Review` (OCR in the sandbox; several receipts in one photo split at TOTAL lines, best effort)
- [x] **E04-02** Line-item extraction: name, brand, weight/unit, UoM, line price — `Review` (quantity lines, weighed produce, pack sizes; brand not detected; optional local-AI pass, validated, prices must appear on the receipt)
- [x] **E04-03** Normalised unit price (e.g. per 100 g) across SKUs — `Review` (per 100 g / 100 ml / each, after discounts)
- [x] **E04-04** Promotions/discounts handled explicitly; loyalty discounts missing from the receipt flagged as a known limitation — `Review`
- [x] **E04-05** Receipt products reconcile onto the bank transaction (§2) — `Review` (suggested by amount ±5p, ±3 days, shop; one receipt per payment)
- [x] **E04-06** Capture expiry date where readable (§15.2) — `Review` (UK receipts don't print use-by dates; the pantry reads them from a photo of the pack instead, E24-12)

### E23 · Keep original files (opt-in) — `Review` · **PO request 2026-11-06**
- [x] **E23-01** Optional "keep a copy" for receipt photos (visible to the household) and statement files (owner only) — `Review`
- [x] **E23-02** Download as attachment only (never rendered in the app), delete any time, 1 GB per person — `Review`
- [x] **E23-03** Included in backup/export (E19-05) — `Review` (in backups; encrypted backups with BACKUP_PASSPHRASE; the live DB is unencrypted until E02-10)

### E05 · AI categorisation pipeline — `Review` · §4.1, §22, §25.5
- [x] **E05-00** LLM server address/model configured in Settings, owner only (PO instruction 2026-11-05) — `Review`
- [x] **E05-01** Local LLM integration (llama.cpp / Ollama), run as a background queue so the UI stays responsive — `Review` (worker thread; runs as each account owner under RLS)
- [x] **E05-02** Merchant/alias dictionary with fuzzy matching — `Review` (built-in UK dictionary + personal learned rules)
- [x] **E05-03** Confidence score; uncertain items flagged rather than silently guessed — `Review` ("Needs a category" filter + Home prompt)
- [x] **E05-04** Rules-based fallback when no model is configured (§22) — `Review`

### E06 · Recurring & scheduled transactions — `Review` · §5, §25.6
- [x] **E06-01** Auto-detect recurring charges (rent, subscriptions, standing orders, dividends) and scheduled income — `Review` (weekly / fortnightly / monthly / yearly; calendar source still open, G-5)
- [x] **E06-02** Store pattern (daily/weekly/monthly/yearly), next occurrence and expected amount; update when they drift — `Review` (price changes >10% flagged with old amount; daily not detected, mostly misfires on coffee)
- [x] **E06-03** Missed-payment detection (expected charge didn't appear) — `Review` (only when imported statements cover the due date + grace)
- [x] **E06-04** Upcoming due dates surfaced — `Review` (Home "Coming up", Regular payments screen)

### E07 · Subscription registry — `Review` · §11, §25.7
- [x] **E07-01** Registry separate from the ledger: provider, cost, cycle, renewal date, next renewal, auto-renew, status — `Review` (household-level, any member manages; Bills tab)
- [x] **E07-02** Cancellation tracking — `Review` (flags charges after the cancel date)
- [x] **E07-03** Unused-trial detection — `Review` (interpretation G-15: trial ending soon / became paid / ended quietly)
- [x] **E07-04** Upcoming-renewal alerts — `Review` (in-app; push via E22)
- [x] **E07-05** Feeds recurring transactions (E06) and budgets (E12) — `Review` for E06 (suggestions + linked renewal dates); E12 not built yet

### E08 · Cash wallet & multi-currency — `Review` · §8, §9, §25.8
- [x] **E08-01** Cash as a first-class account type, owned per user (§3) — `Review`
- [x] **E08-02** Opening/closing balances, deposits, withdrawals — `Review` (starting balance, manual entries, "Count my cash" adjustments)
- [x] **E08-03** Optional reconciliation against card/statement — `Review` (move an ATM withdrawal into a wallet; the linked pair is excluded from spend/income so cash isn't counted twice. General transfer detection is still P-1)
- [x] **E08-04** Base currency per account; multi-currency transactions — `Review` (original foreign amount from CSV columns / manual entry)
- [x] **E08-05** Offline FX cache fallback — `Review` (last ECB set cached on the server; manual rates override)
- [x] **E08-06** Live FX rates as an opt-in add-on (`uses internet`) — `Review` (daily ECB file, owner opt-in, off by default)
- [x] **E08-07** Display in the user's home currency; flag conversions when cards are used abroad — `Review` (converted totals; currencies without a rate listed separately, never guessed)

### E09 · Bulk import wizard — `Review` · §10, §25.9
- [x] **E09-01** Multi-file ingest with format detection — `Review` (up to 20 files)
- [x] **E09-02** Dry run: dedupe, balance-mismatch vs statement, mapping preview — `Review` (also flags duplicates across files and gaps vs earlier imports)
- [x] **E09-03** Conflict view; proceed or adjust per-account rules — `Review` (interpreted as per-file target account, date order and column mapping — G-16)
- [x] **E09-04** Rollback/cancel of a bulk run without touching existing data — `Review`

### E10 · Change-log & audit trail — `Review` · §13, §25.10
- [x] **E10-01** Log who/when/why for manual edits, imports/reconciles, stock changes and shopping-list mutations — `Review` for edits, imports, cash moves/counts, starting balances, subscriptions, members, invites, AI/FX settings; stock & shopping list get hooked in when E14/E17 are built
- [x] **E10-02** Tamper-evident local log — `Review` (append-only for the app role; per-account/household hash chain; "History intact" check)
- [x] **E10-03** Owner can view and reverse changes — `Review` (History screen; undo refuses if the record changed since; undo is itself logged)

### E11 · Savings goals — `Review` · §6, §25.11
- [x] **E11-01** Named goals with a target amount and optional deadline — `Review` (household-level; archive)
- [x] **E11-02** Per-member contributions vs the household goal — `Review` (who put in what + share; you only add/remove your own)
- [x] **E11-03** Progress: %, days remaining and projected completion, auto-updated from the ledger — `Review` (count a statement transfer toward a goal; "always" rule auto-counts future ones on import; pace over the last 90 days, min 30)

### E12 · Budgets, alerts & spending limits — `Review` · §7, §12, §25.12
- [x] **E12-01** Monthly caps per category and per merchant
- [x] **E12-02** Alert thresholds (% or amount): approaching / hit / exceeded
- [x] **E12-03** Daily spend summary
- [x] **E12-04** Shared (household) and personal budgets
- [x] **E12-05** Recompute when recurring transactions fire
- [x] **E12-06** Per-card and per-merchant thresholds (daily/weekly/monthly) — `Review` (D-7 resolved as alerts only: Budgets → a card, account or shop, daily/weekly/monthly, warn at % or amount; never blocks a payment)
- [x] **E12-07** UI states plainly that there is no server-side blocking; the app never claims to block (§12)

### E13 · Consumption analytics — `Review` · §17, §25.13
- [x] **E13-01** Weekly average per household (e.g. 2.0 L milk/week) and monthly rollups — `Review` (spending: weekly avg per category + 12-month trend; quantities: litres/kg/items a week per product from scanned receipts, 12-week chart)
- [x] **E13-02** Seasonality detection and surfacing — `Review` (same month last year ≥25% and ≥£20 above that category's usual → heads-up for this and next month; needs a year of history)
- [x] **E13-03** Budget vs actual with % over/under and colour-blind-safe thresholds — `Review` (Insights + Budgets; status always in words, not colour alone)
- [x] **E13-04** Top spenders and top stores — `Review`
- [x] **E13-05** Attribution-aware rollups plus an optional "excluded accounts" breakdown — `Review`
- [x] **E13-06** Charts render on mobile and desktop — `Review`

### E14 · Inventory, barcode & expiry — `Review` · §15, §25.14
- [x] **E14-01** Household stock table: product, quantity on hand, restock threshold — `Review` (Pantry tab; batches per use-by date)
- [x] **E14-02** On-device offline barcode decoder; scan to add/increment — `Review` (browser BarcodeDetector or bundled ZXing; live camera needs HTTPS (G-4), photo scanning works anywhere)
- [x] **E14-03** Multiple barcodes per scan, batch scans, dedupe/merge on the same barcode, unknown SKU → create or skip — `Review`
- [x] **E14-04** Record who scanned and when (audit, E10) — `Review`
- [x] **E14-05** Expiry date and days remaining; expiring-soon alerts; auto-expire on/after the date — `Review` (expired batches flagged with one-tap clear; alerts in app + notifications)
- [x] **E14-06** Unit standardisation (g/kg/l/ml → household unit); flag items with no barcode/expiry — `Review`
- [x] **E14-07** Low-stock weekly shop engine: suggested list, configurable trigger (e.g. Sunday), history of generated lists — `Review`; cheapest-store part waits for E18; moving items onto a real shopping list waits for E17
- [x] **E14-08** Tenant-scoped stock queries (§15.4) — `Review` (RLS + isolation tests; same barcode in two households = two products)

### E15 · In-app AI copilot — `Review` · §14, §23, §25.15
- [x] **E15-01** Floating, collapsible chat available app-wide (mobile included)
- [x] **E15-02** Grounded answers mapped onto the real data model; each number cites its account/date/category — `Review` (the model only picks the question/action; every figure is computed from the database and listed with sources)
- [x] **E15-03** Scope enforcement: reads nothing outside the acting user's households/accounts
- [x] **E15-04** Scoped actions (add to list, set budget) — `Review` (set budget, add to shopping list, pantry add/use, goal contribution; always confirmed first)
- [x] **E15-05** Local streaming, < ~2 s typical; graceful fallback (canned answers) when no LLM is available — `Review` (built-in phrase matcher works offline; answers are instant since they come from the database)
- [x] **E15-06** Optional online augmentation only when explicitly enabled

### E16 · Web UI, mobile shell & PWA — `Review` · §21, §2, §25.16
- [x] **E16-01** Dashboard grid of widgets: spend today, budget burn, cheapest item, milk trend, list count, upcoming recipes, household selector, low-stock and expiring-soon — `Review` (spend today, budgets, goals, coming up, pantry low/expiring, shopping list + cheapest shop, what-you-go-through trend; upcoming recipes from Mealie)
- [x] **E16-02** Dark mode by default, plus a light theme — `Done`
- [x] **E16-03** Separate mobile shell (bottom nav, thumb-sized targets) and desktop shell — `Done` (phone tab bar + desktop sidebar)
- [x] **E16-04** PWA; no mandatory install — `Done`
- [x] **E16-05** Household switcher with isolated context per screen — `Done`
- [x] **E16-06** Accessibility: contrast, keyboard nav, colour-blind-safe thresholds — `Review` (audited 2026-11-14 on every screen and the main sheets, dark and light: text contrast meets WCAG AA everywhere, every field labelled, every control named, tap targets ≥24 px, visible keyboard focus, status in words not colour only; 2 issues found and fixed)
- [x] **E16-07** Every flow works on mobile from day one: scanning, barcode, chat, budgets, goals, wallet, import review — `Review` (every screen checked on a phone-sized browser)

### E17 · Shopping list & product intelligence — `Review` · §16, §18
- [x] **E17-01** Household list by default, personal list optional — `Review` (shared list created automatically; personal lists private incl. in History)
- [x] **E17-02** Add from receipts, manually, from Cookidoo carry-over and from low-stock suggestions — `Review` for manual, low-stock (pantry) and the assistant; receipts wait for E04, Cookidoo for E20
- [x] **E17-03** Per-item checkbox, notes, qty, expiry — `Review` (+ "Done shopping" puts ticked pantry items back into stock)
- [x] **E17-04** Share/notify household members (local-first) — `Review` (list refreshes while open; others notified via their channels, once per batch)
- [x] **E17-05** Favourites (user/household scoped); filter the list by favourites — `Review`
- [x] **E17-06** "Buy cheapest" store tagging — `Review` ("Cheapest at Aldi" on list items when ≥2 shops seen)

### E18 · Price comparison (opt-in online) — `Review` (UK; sources: your receipts + opt-in Open Prices; no scraping — G-17) · §16, §25.18
- [x] **E18-01** Cheapest store per product this week (UK grocer sources TBD) — `Review` (latest price per shop, like-for-like unit prices, pints handled)
- [x] **E18-02** "Is it worth it?" side-by-side view — `Review` (Shopping → Prices)
- [x] **E18-03** Disclaimer on data freshness and scraping ethics; `uses internet` label and toggle — `Review` (dates shown, >60 days flagged)

### E19 · Platform, release & ops — `Review` · §20, §25.19
- [x] **E19-01** Dockerfile and Unraid template — `Review` (backups folder + passphrase in the template)
- [x] **E19-02** GitHub source, release-tagged images, one-command upgrade — `Done` (v0.1.2 published)
- [x] **E19-03** Research: native-feeling Unraid updates (auto-update vs in-app banner, rollback) — `Review` (Unraid's own update check + opt-in in-app banner + automatic pre-migrate backup + tag-pin rollback, see README)
- [x] **E19-04** Multi-user self-service registration and role separation (owner/admin vs member) — `Review` (server admin = first account; sign-ups switch; household roles from E02)
- [x] **E19-05** Full DB export/import, backup and restore — `Review` (daily + pre-migrate backups, optional encryption, download; CLI restore; personal JSON export. Importing a personal export into another server isn't built)
- [x] **E19-06** No telemetry leaving the home by default (§23) — `Review` (no outbound calls unless opted in: local LLM, ECB rates, update check, Discord/Telegram/ntfy)

### E22 · Notifications (Discord / Telegram / ntfy) — `Review` · **PO request 2026-11-06** (supersedes P-5) · §2, §7, §11
- [x] **E22-01** Per-user channels: Discord webhook, Telegram bot, ntfy (self-hostable). Internet channels opt-in + labelled "uses internet"
- [x] **E22-02** Minimal message content by default (no names/amounts) unless the user turns details on
- [x] **E22-03** Triggers: subscription renewing (1/3/7 days ahead), trial ending, charged after cancel, missed regular payment
- [x] **E22-04** Each alert sent once (dedupe), test-message button, secrets never returned by the API
- [x] **E22-05** Strict destinations: Discord only discord.com webhooks, Telegram only api.telegram.org; ntfy via the pinned, home-network-checked client

### E24 · PO decisions of 2026-11-07 — `In progress` · G-5…G-17, P-1…P-13
- [x] **E24-09** Transfers between your own accounts detected (current → savings, card repayments) and left out of spending (P-1) — `Review` (same amount out and in within 4 days; your own accounts with one clear match are linked on import, everything else is asked in Activity; partners' accounts in the same household can be linked by either owner; undo from History or the transaction)
- [x] **E24-10** Refunds linked to the original purchase and netted off its category (P-2) — `Review` (money in from a shop you paid in the last 120 days, no more than you paid; counts as negative spending in that category everywhere: Home, Insights, budgets, assistant, daily summary; "Not a refund" is remembered)
- [x] **E24-04** Household-defined categories alongside the built-in list (G-13) — `Review` (Household → Categories; any member adds, the person who added it or an owner/admin removes; usable on transactions, budgets, the assistant and the AI labeller; up to 60 per household)
- [x] **E24-05** Account owner picks which household's AI processes a shared account (G-14) — `Review` (Accounts → AI labelling: automatic, a specific household's AI, or off)
- [x] **E24-07** Saved import profiles: each bank's column layout remembered (G-16) — `Review` (columns/date order you set in the wizard are remembered per person by the file's header row and applied next time, in the wizard and quick import; "Forget the saved layout")
- [x] **E24-06** Likely trials spotted from £0.00/£1.00 charges (G-15) — `Review` (Bills → "Free trials?": £0.00/£1.00 from a shop in the last 45 days with no real charge since; groceries/eating out/transport ignored; Track trial (end date defaults to 30 days) or Not a trial)
- [x] **E24-03** A goal can follow a savings account's balance (G-6) — `Review` (choose "The balance of …" when creating a goal, or "Follow its balance" later; only the account owner can link it, the account must be shared into the household; pace from the balance change over 90 days; switch back to contributions any time)
- [x] **E24-01a** Leaving a household: the member chooses whether past transactions stay visible (G-9) — `Review` (kept history is frozen at the day they left: later imports never show, enforced in the database; they lose access immediately; "Take back" from Accounts any time; rejoining clears it)
- [x] **E24-01b** "Delete my account and data" (P-13) — `Review` (Settings → Your data; password + type DELETE; personal data deleted, solo households deleted, shared ownership handed to an admin or longest-standing member; history entries kept as "Former member" so the tamper-evident chain stays intact; the last server admin must hand over first)
- [x] **E24-11** Split payments across categories/people, and settle up; household on/off option (P-3, P-4) — `Review` ("Split this payment" on any of your transactions: parts with their own category, totals everywhere use the parts; with settling up on (Household → Settle up, owner switch) each part can be for someone, giving "B owes A £45"; record payments either way; a former member's later split edits never show)
- [x] **E24-02** Household option to share product names (never prices) with other households on this server (G-8) — `Review` (Pantry → "Share product names", owner's switch; barcode, name, brand and size only, no household recorded; scanned unknown barcodes are named from it)
- [x] **E24-12** Offline product database (Open Food Facts download) and use-by date scanning from a package photo (P-7) — `Review` (admin CLI imports the UK products from the Open Food Facts CSV, see README; "Read the date from a photo" in the pantry reads use-by / best-before dates with the sandboxed OCR, prefers use-by over display-until; photo not kept. OCR on real packaging still to be confirmed on the Unraid build)
- [x] **E24-08** Calendar (iCal) import for scheduled bills and income (G-5) — `Review` (Bills → All regular payments → From your calendar: upload an .ics or add a calendar link (uses internet, private, refreshed at most daily when Bills is opened); repeat rules, amount from the event title, pay/salary = money in; shown in Home → Coming up)
- [x] **E24-13** Local HTTPS so live camera scanning works on phones (P-6, G-4) — `Review` (HTTPS=self-signed in the template: the server makes its own CA + certificate for the addresses you list, renews it, CA key never leaves; phones install /ca.crt once; Settings → Camera scanning explains; reverse proxy / tailscale still an option. To be confirmed on a real phone)
- [x] **E24-14** Database encryption at rest with key management (P-10, E02-10) — `Review` (two layers: the database files via Unraid's encrypted array/pool (Postgres has no built-in file encryption); kept files, notification secrets and calendar links encrypted by the app with AES-256-GCM, each bound to its row; key in the template (masked), never in the DB or backups; rotation via ASTRIS_OLD_KEYS + `rewrap`; admin sees the status)
- [x] **E24-15** Supermarket website prices (G-17) — `Review` (tested 2026-11-08: Tesco, Sainsbury's, Asda block automated browsers, Astris doesn't try to get round that; "Send price to Astris" bookmark reads the product page you're on and you confirm it; opt-in automatic Morrisons + Aldi lookups for the shared list and household favourites in a headless browser, local AI picks the product (answer must be on the page) with a text-rule fallback, weekly cache, at most hourly. Docker image now includes Chromium and, fixing an earlier gap, tesseract for OCR)

- [x] **E24-16** Pots and savers are savings (PO 2026-11-08) — `Review` ("To Bills pot", "To Chase Saver", "…Savings/ISA" lines become a savings account of yours, shared like the main account, moves linked as transfers so they're never spending/income; a goal can follow it; "Not a transfer" sticks)

- [x] **E19-07** Easier Unraid install (PO 2026-11-08) — `Review` (all-in-one: built-in PostgreSQL in the AppData folder, passwords generated into secrets.env, clean shutdown; one-line template install; runs as Unraid's nobody:users (PUID/PGID); external Postgres still supported. ✅ **Confirmed running on the PO's Unraid 2026-11-09 (v0.1.7).** v0.1.4 tag failed CI (OCR test font), released as v0.1.5)

### E25 · PO decisions of 2026-11-09 — `In progress`
- [x] **E25-03** Weekly and monthly round-up messages on the notification channels, each on a day and time you pick (P-18) — `Review` (Settings → Notifications; weekly: the 7 days before vs the 8 weeks before; monthly: last month vs the 3 before, plus goal progress; biggest category changes; sent once, still sent up to 2 days late if the server was off; minimal channels just say it's ready)
- [x] **E25-02** Supermarket receipts split their card payment automatically by what was bought (P-16) — `Review` (on saving a receipt against your own payment: food stays Groceries, household goods → Shopping, toiletries → Personal care, medicines → Health, pet food → Pets, nappies → Kids; differences such as loyalty savings shared out so parts add up to the payment; only when the receipt has 2+ kinds and is within £5/10% of the payment; undo from the payment)
- [x] **E25-01** Net worth over time: all accounts, savers and pots, month by month (P-15) — `Review` (Insights → Net worth: accounts in the household's totals, end of each month for 24 months; statement balances where available, otherwise starting balance plus moves; cards count as owed; converted to your home currency; change this month and over a year; table view)
- [x] **E25-04** Receipts and bank lines are never counted twice (PO 2026-11-09) — `Review` (totals only ever come from bank lines; a receipt links to its payment and its split adds up to that payment; receipts scanned before the statement now link themselves when the statement is imported, if there's one clear match, then split; the payment shows it has a receipt)

### E26 · v0.2 ledger and rules (PO 2026-11-25, catch up with Actual Budget / Firefly III, Phase 1) — `In progress`
*Plan: "Astris feature plan" doc, 2026-11-25. Phase 1 chosen by the PO; Phases 2 to 4 (planning, reports, loans/assets/API) stay in that doc until approved.*
- [x] **E26-01** Notes on any transaction, searchable (F1-01) — `Review` (owner writes a note on the transaction sheet, up to 1,000 characters; Activity search also matches notes; kept in the change history)
- [x] **E26-02** Tags, many per transaction (F1-02) — `Review` (up to 10 per transaction, e.g. "Holiday 2026"; same tag in any capitalisation counts as one; Activity filters by tag; household tag list with counts)
- [x] **E26-03** Payees: rename, merge, default category (F1-03) — `Review` (Activity → Payees: each cleaned merchant with how often and when last seen; rename applies to past and future lines; merge e.g. "amzn mktp" into "amazon", future imports follow, unmerge restores; default category = the remembered rule, applied to lines you didn't set by hand; owner's own accounts only)
- [x] **E26-04** Full filter bar: date range, amount range, account, category, tag, payee, uncategorised; save a filter (F1-04) — `Review` (Activity → Filters: dates, amount from/to either way, in/out, account, category or "no category yet"; save under a name, saved filters are your own and show as chips)
- [x] **E26-05** Bulk edit: pick many rows, set category, tag or payee (F1-05) — `Review` (Activity → Select: tick rows or select all, then set a category, add or remove a tag, or set the payee; only your own accounts' lines change, others are counted and left alone; one history entry)
- [x] **E26-06** Category groups and rename or merge a category across history (F1-06) — `Review` (Household → Organise categories, owners and admins: put categories in groups; rename one, or merge it into another, across every line on accounts shared into the household, their splits, budgets and groups, plus your own learned rules; a built-in category stays offered after a merge)
- [x] **E26-07** Rule engine: conditions on payee, description, amount, account, date; actions set category, payee, tag, note, transfer; preview then apply to past rows; learned rules become editable rules (F1-07) — `Review` (Activity → Rules: preview shows how many lines match and what would change before saving; "apply to past" on demand; enabled rules run on every import after learned rules; lines you set by hand keep their category; learned rules can be changed, forgotten or turned into a full rule)
- [x] **E26-08** Reconcile an account: cleared flag, statement balance, difference, lock reconciled rows (F1-08) — `Review` (Accounts → Reconcile: tick lines, enter the statement date and closing balance, the difference must be 0.00; reconciled lines can't be deleted or removed by undoing their import until you undo the reconciliation)

### E27 · Catch up with Actual Budget / Firefly III, Phases 2 to 4, plus extras (PO 2026-11-29) — `Todo`
*From the gap check of 2026-11-29 ("Astris feature plan" doc). Listed in suggested order; items 1 to 4 proposed as v0.4. Not started until the PO says go.*
- [ ] **E27-01** Scheduled bills and balance forecast: create a scheduled payment from a detected bill or by hand (one-off or repeating, exact or approximate amount, move off weekends), match it to the real line on import; forecast each account and the total 30 to 90 days ahead; warn before an account goes overdrawn (F2-01, F2-02) — `Todo`
- [ ] **E27-02** Monthly budget grid with rollover: one view per month with budgeted, spent and left per category and group; copy last month or use a 3-month average; unspent money carries over and overspending comes off next month, switchable per category (F2-04, F2-05) — `Todo`
- [ ] **E27-03** Income vs spending and cash flow report by month, with savings rate (F3-01) — `Todo`
- [ ] **E27-04** Budget month that starts on payday (e.g. the 25th), used by budgets, insights, round-ups and Home (F2-03) — `Todo`
- [ ] **E27-05** CSV export of transactions (any filter) and reports; import from Actual Budget, Firefly III and YNAB exports (F3-05) — `Todo`
- [ ] **E27-06** Report builder and arrangeable dashboard: any date range, group by category, group, tag, payee, account or person; bar, line, table or Sankey; save reports as cards on Home (F3-02, F3-03, F3-04) — `Todo`
- [ ] **E27-07** Loans, mortgages and asset values: loan accounts with rate, payment and payoff date (payments split into interest and capital); assets with manual valuations (pension, ISA, house, car); both in net worth; debt payoff planner (F4-01, F4-02, F4-03) — `Todo` (v0.4.0 laid the groundwork: loan, mortgage and investment account types with interest rate and a starting balance; payoff dates, interest/capital split and valuations still to do.)
- [ ] **E27-08** API tokens and outgoing webhooks for scripts and Home Assistant (personal tokens with read or read-write scope, revocable; webhooks on import, bill due, budget alert) (F4-04) — `Todo`
- [ ] **E27-09** Envelope budgeting as an optional mode: income lands in "To assign", give every pound a job, hold money for next month (F2-06) — `Todo`
- [ ] **E27-10** "Safe to spend until payday" on Home: balance minus bills and budgets still due before the next pay day — `Todo`
- [ ] **E27-11** Warranty and returns tracker from scanned receipts: return-by and warranty-end dates per item, reminder before they pass — `Todo`
- [ ] **E27-12** Trip mode: pick dates (and optionally accounts), everything in between is tagged automatically, with a trip total — `Todo`
- [ ] **E27-13** Year in review: a yearly round-up message and screen (where the money went, biggest changes, goals reached) — `Todo`

### E28 · PO requests of 2026-11-29 — `Todo`
- [ ] **E28-01** Assistant takes more actions, always asking first: create or change budgets (any kind and period), goals, rules, tags and payee names; schedule a bill; build and save a report ("show me eating out by month this year" → a saved report card). Today it can set a category budget, use or add pantry items, add to a goal and add to the list — `Todo`
- [ ] **E28-02** Connect to the bank (reverses P-14, PO 2026-11-29): opt-in per account, read-only, transactions pulled a few times a day and fed through the normal import (dedupe, rules, transfers). Provider research 2026-11-29: GoCardless Bank Account Data (the usual free option) closed to new sign-ups in July 2025; **Enable Banking** is the free route for linking your own accounts (personal use, production app on enablebanking.com, https callback needed, consent up to 90 to 180 days then re-confirm, about 4 background fetches a day per bank); paid fallbacks via SimpleFIN-style bridges: Synci (from €2 per connection per month) or BankSync (US$7 per month, up to 5 connections). Uses internet and a third party sees your transactions, so labelled and off by default. Needs Astris reachable over https for the bank's redirect (Tailscale serve or the reverse proxy) — `Todo`
- [ ] **E28-03** Splash screen: Astris star on the night sky while the app loads, also as the installed PWA's launch screen (iOS startup images, Android manifest colours) — `Todo`
- [ ] **E28-04** Server admin: see every user and household on the server (name, email, members, accounts, last sign-in, size) and delete a user or a household, with a typed confirmation, a backup taken first and an audit entry; admins see account names and counts, not transactions — `Review` (v0.4.0: Settings → Server → People on this server)

### E20 · Recipe integrations — **Low** · `Todo` · §19, §25.17
- [x] **E20-01** Cookidoo via `miaucl/cookidoo-api` (OAuth2 PKCE, `.env` creds): meal plan → shopping list; ingredients vs pantry; "cook this week" widget — `Review` (Settings → AI & logos → Cookidoo, owner: email, password (encrypted on the server, never shown again) and country, after ticking that it's an unofficial API; Home → Cooking this week shows Mealie and Cookidoo recipes together, ingredients vs pantry, missing ones to the list; read-only. Built and tested against a stand-in: still to try with the PO's Cookidoo account)
- [x] **E20-02** Mealie (opt-in): meal plans → list and stock suggestions — `Review` (Settings → Mealie address + API token (kept on the server, encrypted with ASTRIS_KEY, never shown again); Home → Cooking this week: ingredients checked against the pantry, missing ones to the shared list in one tap; read-only towards Mealie; v1 and v2 APIs. Not built: deducting ingredients from stock after cooking (no reliable "cooked" signal from Mealie))
- [x] **E20-03** Rate limiting, aggressive caching and opt-in warnings about reverse-engineered APIs — `Review` (Mealie and Cookidoo plans cached 15 minutes per household; "Update" at most once a minute; after a failure the service is left alone for 2 minutes and the last plan is shown; Cookidoo needs an explicit "unofficial API" acknowledgement)

### E21 · Non-functional targets — `Todo` · §22
- [x] **E21-01** Cold parse of a 5,000-line PDF under 30 s (PO 2026-11-08) — `Review` (3.8 s on a Mac; enforced by a CI test; text PDFs up to 250 pages)
- [x] **E21-02** Barcode decode under 1 s offline — `Review` (12 MP photo: ~0.1–0.2 s, ~0.19 s with the CPU slowed 4× like a phone; same decoder iPhones use; still to confirm on the PO's phone)
- [x] **E21-03** Receipt scan under 15–20 s per image, perceived (batched, with progress) — `Review` (CI test: a 20-line receipt photo through OCR and item reading must finish under 20 s; v0.3.0: a live log shows each step while it reads; the PO's failing Costco photo now reads 12 items in about 8 s)
- [x] **E21-04** Indexing by account / date / store / user; performance holds at multi-year scale — `Review` (5 years / 60,000 transactions: every screen under 80 ms; a small import 0.1 s after fixing the rules pass)

---

## G. Gaps & ambiguities in the spec

*These are flags, not new requirements. The PO decides how each is resolved.*

| ID | Gap | Where |
|---|---|---|
| G-1 | **Cross-references are stale.** E.g. "§5 isolation" (§5 is now Recurring; isolation is in §3), "§15 attribution" (it's §3.5), "§12 AI scope" (copilot is §14), "§17 data model" (§17 is analytics), "§18 research note" (it's §20), "§21 privacy" (it's §23), and "respects §5 attribution" in §15.3/§17. | Throughout |
| G-2 | ✅ **PO 2026-11-08: 30 seconds.** — *was:* NFR "cold parse of 5k-line PDF under ~X s" has no number. | §22 |
| G-3 | ✅ **Resolved by E22 (2026-11-06).** **Notifications are required** (§7, §11, §15.2, §18) **but there's no delivery channel.** Standard PWA web push goes through Apple/Google push servers, which conflicts with "no data leaves home". | §2 vs §7 |
| G-4 | ✅ **Resolved by E24-13 (P-6).** **Camera/barcode scanning in a PWA needs HTTPS** (secure context). Plain `http://unraid-ip:port` on the LAN won't allow camera access. A local TLS strategy is needed. | §15.1, §21 |
| G-5 | ✅ **PO 2026-11-07: add calendar (iCal) import** → E24-08. — *was:* "Scheduled income/known bills from calendar or recurring-ofx blocks": which calendar? None is defined as a data source. | §5 |
| G-6 | ✅ **PO 2026-11-07: both** — contributions (built) *and* a goal can follow a savings account's balance → E24-03. — *was:* Goals are listed as an account type in §25.2 but defined as targets in §6. Is a goal an account or a view over accounts? **Interim (E11):** a goal is a view over contributions (manual, or statement transfers you link; future ones auto-counted). Tracking a savings account's balance directly isn't built. PO to confirm. | §6, §25.2 |
| G-7 | ✅ **PO 2026-11-07: no offline copy on devices** (app shell only, as built). — *was:* "Mirror to client device" (§2) implies offline client storage/sync, but §23 says sharing is server-local. What is cached on the device, and is it encrypted? | §2, §23 |
| G-8 | ✅ **PO 2026-11-07: a household option** — product data stays per household unless the owner opts in to share product names (never prices) with other households on this server → E24-02. — *was:* §3.3 says product/price data "may be shared globally". Globally across households on the same server only, presumably — confirm. | §3.3 |
| G-9 | ✅ **PO 2026-11-07: the leaving member chooses** whether their past transactions stay visible to the household or leave with them → E24-01. — *was:* No defined behaviour when a member leaves or is revoked: do their accounts, contributions and history stay in the household's rollups? | §3.2 |
| G-11 | ✅ **Confirmed by PO 2026-11-05 (interim rules adopted).** **Account visibility and default attribution.** §3.2 says a user's accounts "default to" counting toward the household or being hidden, but doesn't pick one. §3.5 "Hide" keeps an account "visible & usable within that account's own scope" — can other household members see a hidden account's transactions? **M1 interim:** the owner explicitly shares an account into a household and must choose the attribution (no default). Every member of that household can see it; attribution only affects totals. Revisit once the PO decides. | §3.2, §3.5 |
| G-12 | 🟡 **Partly resolved 2026-11-08:** AMEX UK CSV and Chase UK current-account PDF checked against real statements (totals and every running balance reconcile; fixes: AMEX signs flipped, AMEX categories used as hints, quote handling, Chase closing-balance line). Still welcome: other banks you use, a scanned/photo statement. — *was:* **Real statements needed for PDF/OCR tuning.** Every bank lays out PDFs differently. The reader handles the common UK "Date / Description / Paid out / Paid in / Balance" shape, but needs a few real (redacted) statements from the banks you use to confirm. Statements are processed locally only. | E03-04/05 |
| G-13 | ✅ **PO 2026-11-07: households can add their own categories** → E24-04. — *was:* **No category list in the spec.** Interim list: Groceries, Eating out, Transport, Bills, Housing, Shopping, Entertainment, Subscriptions, Health, Personal care, Travel, Kids, Pets, Gifts & donations, Cash, Transfers, Income, Fees & charges, Other. The "Transfers" label doesn't change totals (that's P-1). Custom per-household categories are not built. | E05, E07, E12 |
| G-14 | ✅ **PO 2026-11-07: the account owner chooses** which household's AI processes the account → E24-05. — *was:* **Which household's AI processes a shared account?** An account can be shared into several households, each with its own LLM setting. **Interim:** the first household it was shared into that has AI turned on. Nothing is sent if none do. | E05 |
| G-15 | ✅ **PO 2026-11-07: also spot likely trials** from £0.00/£1.00 charges on statements → E24-06. — *was:* **"Unused trial" interpretation.** Built as: trials you record with an end date → warning before it ends, then "became a paid plan" (charge seen) or "ended quietly". Automatic detection of trials from statements isn't possible (free trials leave no charge). | E07-03 |
| G-16 | ✅ **PO 2026-11-07: remember each bank's column layout** (import profiles) → E24-07. — *was:* **"Adjust per-account rules" (E09-03) interpretation.** Built as per-file choice of target account, day/month order and CSV column mapping, applied before import. Saved per-bank import profiles (remembering a mapping for next time) aren't built. | E09 |
| G-17 | ✅ **PO 2026-11-07: accepts supermarket website price lookups** despite the sites' terms → E24-15 (opt-in, polite, best effort). — *was:* **Price sources (E18).** No public UK supermarket price APIs exist and scraping their sites breaches their terms, so prices come from your own receipts (offline) and, opt-in, Open Prices (Open Food Facts, open data, barcode lookups, UK results only). Coverage will be thinner than a scraper's. PO to confirm. | E18 |
| G-10 | ✅ **PO 2026-11-07: current level is enough.** — *was:* "Tamper-evident" audit log has no threat model (tamper-evident against whom: other members, the admin, disk access?). **Interim answer (E10):** the app's database role can only add entries, never edit or delete them, and a hash chain flags any entry altered or removed directly in the database. It does **not** stop someone with full database admin access who also rebuilds the chain; that would need an off-server copy of the chain head. PO to confirm this is enough. | §13 |

---

## P. Proposed — awaiting PO approval

*Claude's suggestions. **Not in scope.** Reply approve / reject / modify per ID.*

| ID | Proposal | Why | Status |
|---|---|---|---|
| P-1 | **Internal transfer detection** between a household's own accounts (e.g. current → savings, card repayment) | Without it, transfers double-count as spend and inflate budgets and analytics | ✅ **Approved 2026-11-07** → E24-09 |
| P-2 | **Refunds/returns** linked to the original transaction | Otherwise refunds skew category spend and budgets | ✅ **Approved 2026-11-07** → E24-10 |
| P-3 | **Split transactions** (one payment across several categories or members) | Needed for "who paid for what" (§14) and per-member goal contributions | ✅ **Approved 2026-11-07** (household can turn it on/off) → E24-11 |
| P-4 | **Settle-up between household members** (who owes whom) | Natural follow-on to P-3 for partners/roommates | ✅ **Approved 2026-11-07** (household option) → E24-11 |
| P-5 | **Self-hosted notification channel** (in-app inbox plus optional ntfy/Gotify/Unraid notifications) | Resolves G-3 without breaking privacy | ✅ **Approved 2026-11-06** as E22 (Discord/Telegram/ntfy) |
| P-6 | **Local TLS** (e.g. reverse proxy with internal CA, or Tailscale/HTTPS cert) | Resolves G-4 so camera scanning works on phones | ✅ **Approved 2026-11-07** → E24-13 |
| P-7 | **Offline product database seed** (import an Open Food Facts dump locally) | Barcode scans can resolve product names/brands offline without an internet lookup | ✅ **Approved 2026-11-07**, plus use-by date scanning → E24-12 |
| P-8 | **Tenant-isolation test suite as a CI gate** (automated cross-household leakage tests on every query/AI path) | §2 says leakage = defect; this makes it enforceable | ✅ **Approved 2026-11-07** (already in CI) |
| P-9 | **Scheduled automatic backups** to an Unraid share, with a periodic restore check | §20 has export/restore but no schedule; financial data loss is costly | ✅ **Approved 2026-11-07** (built in E19) |
| P-10 | **Encryption-key management** (where the at-rest key lives, rotation, recovery) | §23 requires encryption at rest but doesn't say how keys are handled | ✅ **Approved 2026-11-07** → E24-14 (with E02-10) |
| P-11 | **MVP slice / milestones** (e.g. M1 = auth + households + CSV/OFX import + ledger + basic dashboard on mobile) | The handoff order is long; an early usable release reduces risk | ✅ **Approved 2026-11-05** → see M1 |
| P-12 | **Tech-stack ADR** (language, DB, frontend, OCR engine, barcode lib) before E02 | Locks foundational choices with PO sign-off | ✅ **Approved 2026-11-05**: Python/FastAPI + React/Vite PWA + PostgreSQL with row-level security → `docs/architecture.md` |
| P-13 | **Data deletion / account removal** (GDPR-style "delete my data" for a user leaving) | Pairs with G-9 | ✅ **Approved 2026-11-07** → E24-01 |
| P-14 | **Automatic bank feeds (Open Banking)** via a free UK aggregator (e.g. GoCardless Bank Account Data): transactions arrive daily, no more downloading statements | Biggest time saver; read-only access you grant per bank for 90 days at a time. Uses internet and a third party sees your transactions, so opt-in per account | ❌ Rejected 2026-11-09; ✅ **Asked for by the PO 2026-11-29** → E28-02 |
| P-15 | **Net worth over time**: all accounts, savers and pots in one line chart, month by month | Shows the big picture that spending screens don't | ✅ **Approved 2026-11-09** → E25-01 |
| P-16 | **Split supermarket receipts automatically**: when a scanned receipt is matched to a card payment, split that payment by what was bought (food vs household vs toiletries) | Makes Groceries honest without manual splits | ✅ **Approved 2026-11-09** → E25-02 |
| P-17 | **Two-step sign-in (authenticator app)** for accounts, required for the server admin | The app holds a household's finances; a password alone is weak if Astris is reachable from outside | ✅ Approved 2026-11-29 (built in v0.3.0) |
| P-18 | **Monthly round-up message** (Discord/Telegram/ntfy): last month vs usual, biggest changes, goal progress | Useful without opening the app; uses the existing notification channels | ✅ **Approved 2026-11-09**, weekly too, any day and time → E25-03 |

---

## Changelog

| Date | Version | Change |
|---|---|---|
| 2026-11-30 | 0.36 | **v0.4.0**: credit cards (limit, statement and due day, pay in full, APR; what's owed, credit left, spending since the statement, due-date reminders and Home 'Coming up'; paying the card is a transfer, as in Actual Budget and Firefly III); loan, mortgage and investment account types, money owed counted negative; Home net worth tile (have minus owe); E28-04 to Review; deleting a user now also clears payees, two-step, AI log, saved filters and rules. |
| 2026-11-29 | 0.35 | PO: gap check items into new epic E27 (Phases 2 to 4 plus extras); E28 PO requests: assistant actions, bank connection (P-14 reversed), splash screen, server admin view of users and households. All Todo. |
| 2026-11-29 | 0.34 | **v0.3.0**: receipts show a live log of what the server is doing, and photos read far better (enlarged, sharpened, two layouts compared, background words dropped, warehouse-style "code 1x price" lines, OCR slips like "ix" or a Z read as 2; text but no items now gives a draft to fill in instead of an error); History → AI activity (what the AI was asked, what it replied, the categories it picked, the receipt items it read); Insights → Ask AI explains why each category moved (shops, biggest payments, receipt items, works without AI too); Home picks other months and date ranges; Settings in tabs; laptops use the full width (layout tests on 6 phone/tablet/laptop sizes); account logos from the internet (opt-in) and account type can change; data settings (back up, download, restore, delete backups, delete imports, delete household, wipe server, all with typed confirmation); two-step sign-in (P-17); E26-04..08 filter bar, bulk edit, category groups and rename/merge, rule engine, reconcile; E12-06 to Review; E20-01 Cookidoo and E20-03 caching and rate limits. |
| 2026-11-29 | 0.33 | Fixes from real use → **v0.2.0**: imports into a not-yet-shared account now show in your Activity and Home (only to you); the AI also labels your unshared accounts (with the AI you set up) and re-checks rows it skipped; rename, edit and delete accounts in the app; account icons and logos; shop badges plus opt-in real shop logos (Uses internet, PO 2026-11-29); your own payee pictures; transaction screen redesigned with spend at that merchant (month, 12 months, average, history chart, recent payments). |
| 2026-11-25 | 0.32 | PO chose Phase 1 of the feature plan (ledger and rules) → new epic E26. Built E26-01 notes, E26-02 tags, E26-03 payees. |
| 2026-11-09 | 0.31 | v0.1.7 confirmed running on Unraid. E25 (net worth, receipt splits, round-ups), receipts never double counted, new logo, README rewrite → v0.1.8. |
| 2026-11-09 | 0.30 | P-14 rejected; P-15, P-16, P-18 approved (E25). E20-02 Mealie built. All-in-one Unraid fixes. |
| 2026-11-08 | 0.29 | E24 built: P-1, P-2, P-3/4, P-6, P-7, P-10, P-13, G-5, G-6, G-8, G-9, G-13, G-14, G-15, G-16 (all Review). Real AMEX/Chase statements tuned (G-12). G-17 scraping and G-2 still open. |
| 2026-11-07 | 0.28 | PO decisions: D-4 confirmed; G-5/6/7/8/9/10/13/14/15/16/17 resolved; P-1/2/3/4/6/7/8/9/10/13 approved → new epic E24. G-2 still open. |
| 2026-11-06 | 0.27 | Quantity trends from receipts (E13-01 complete). v0.1.3 image published. |
| 2026-11-06 | 0.26 | E18 price comparison (receipts + opt-in Open Prices, UK); cheapest-shop tags on the list. Security: ADMIN_EMAIL only claims admin while none exists; CLI set-admin. G-17. |
| 2026-11-06 | 0.25 | PO: every section is its own tab (no More page; phone tab bar scrolls). Security: backups no longer downloadable in the app; ADMIN_EMAIL decides the server admin. Released **v0.1.3**. |
| 2026-11-06 | 0.24 | E19 platform: backups (daily, pre-upgrade, encrypted option, restore CLI), server admin + sign-ups switch, opt-in update banner, personal export. D-4 built as proposed. |
| 2026-11-06 | 0.23 | E04 receipts (OCR, unit prices, discounts, payment matching, pantry/list). E23 kept originals (PO request). |
| 2026-11-06 | 0.22 | E17 shopping lists (shared + personal, favourites, from pantry, done-shopping → pantry, notifications); assistant can add to the list. Nav tab Pantry → Shopping (List / Pantry). |
| 2026-11-06 | 0.21 | E15 assistant (grounded answers with sources, confirmed actions, rules fallback). D-9 resolved. Same-day statement order preserved for balances. |
| 2026-11-06 | 0.20 | E14 pantry: products, batches with use-by, offline barcode scanning (camera/photo/typed), weekly shop suggestions, expiry alerts. Nav: Home, Activity, Bills, Pantry, More. |
| 2026-11-06 | 0.19 | E13 Insights (categories vs usual/budget, 12-month trend, weekly averages, top shops, who spent, seasonality, separate accounts). |
| 2026-11-06 | 0.18 | E12 budgets/limits/alerts + daily summary. Goal & budget edit permissions hardened. D-7 resolved. |
| 2026-11-06 | 0.17 | E11 savings goals. v0.1.2 image published. G-6 interim. |
| 2026-11-06 | 0.16 | E10 audit trail (append-only, hash-chained, History screen with undo). G-10 interim answer. |
| 2026-11-06 | 0.15 | v0.1.1 image build cancelled (stalled; tag kept, no image). Released **v0.1.2** from main (E08, ECB rates, E09, security fixes, faster build). |
| 2026-11-06 | 0.14 | E09 bulk import wizard (dry run, balance checks, adjust, whole-run rollback). G-16. |
| 2026-11-06 | 0.13 | D-8 resolved (ECB). E08-05/06 done. |
| 2026-11-06 | 0.12 | E08 cash wallet + multi-currency (manual rates). Security fixes for ntfy. 124 tests. |
| 2026-11-06 | 0.11 | E22 notifications (Discord/Telegram/ntfy, minimal by default, once per alert). Released **v0.1.1**. |
| 2026-11-06 | 0.10 | E07 subscriptions (Bills tab, trials, cancellations, suggestions). Version in side panel. E22 notifications approved by PO. G-15. |
| 2026-11-06 | 0.9 | E06 recurring payments (detection, next due, missed, price change, dismiss). Security: LLM URL origin-only + total deadline. 99 tests. |
| 2026-11-06 | 0.8 | E05 categorisation: rules + learned merchant rules + background local-LLM pass with injection guard; review flow in UI. G-13, G-14 added. |
| 2026-11-05 | 0.7 | E03: MT940, text PDF, scanned PDF / photo OCR import. G-12 added. |
| 2026-11-05 | 0.6 | UI redesign; security fixes; summary gains daily spend series. 61 tests. |
| 2026-11-05 | 0.5 | Repo set (D-3 resolved). Version shown in Settings → About. Renamed to Astris. First push + tag v0.1.0. |
| 2026-11-05 | 0.4 | PO accepted M1 and confirmed G-11. D-2 resolved: LLM configured in Settings. Added Settings screen (theme + LLM), Docker/Compose/Unraid template, release workflow → M1.1 in Review. GitHub owner/repo name added to D-3. 43 tests passing. |
| 2026-11-05 | 0.3 | M1 build: FastAPI + Postgres row-level security backend, CSV/OFX import, React PWA. 29 backend tests passing (incl. cross-household isolation at the API and DB level) plus a mobile/desktop browser click-through. M1 items moved to Review. G-11 interim rules implemented. |
| 2026-11-05 | 0.2 | D-1 and D-5 confirmed; D-2 partly answered (llama.cpp). P-11 (MVP) and P-12 (stack) approved. Added M1 milestone and G-11. Work started on M1. |
| 2026-11-05 | 0.1 | Initial backlog created from spec v0.4: 21 epics, 9 decisions, 10 gaps, 13 proposals awaiting approval. |
