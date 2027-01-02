# Status Board

Signed: **Vibe Computer Code**.

One auto-generated page that answers "where is everything" — rendered from
the Notes Rule notes files and the tools' own outputs. Agents never edit the
board; they write notes, and the board is rebuilt. Read-only over its sources.

## Use

```
py -m status_board build --roots C:\...\AI-Drive-mirror --out board.html --json \
    --usage C:\...\.claude-credit-tools\usage.jsonl --rcc C:\...\recordings.db
```

- Scans `--roots` for `NOTES*`/`STATUS*`/`QUEUE*` files (open items highlighted),
  `* - Shot List.json` outputs (and later versions, `* - Shot List v2.json`), and optionally the shared usage log and an RCC
  database.
- `--out` writes a static HTML board (new path only); `--json` prints the board
  as JSON for other agents.

- Private notes are named and their open items counted, but their words are never shown: notes that say PRIVATE or CONFIDENTIAL
  in their first lines, or whose name or folder says manuscript, memoir, chapter, lyrics, diary, journal, transcript, medical
  or health. Markdown comments are never shown either.
- Notes are sorted by the date in their name or first lines, and by the file's own date only when there is none. After
  the first 40, every older note that still has open work is listed in short.
- A task ticked in a later note of the same folder is closed in the earlier ones. An empty status file is shown as DO NOT KNOW.

## Usage accounting

`status_board/usage.py` is also used by `AI-Development-Team/02-VIBE/Development/team_status.py`.
It never coerces null, invalid, or unknown cost to zero:

- The latest row per `(program, intent_id)` supersedes earlier write-ahead rows,
  across the whole log, so an intent plus completion is one accounted call. An unresolved
  prior-month row remains a separate blocking reconciliation/reserve value rather than
  disappearing at rollover or being silently added to the new month's spend.
- `cap_charge_usd` / `total_usd` sum the maximum numeric candidate among reported
  actual cost, `estimated_cost_usd`, `cap_charge_usd`, and `reserved_cost_usd`.
  Actual and estimated totals are separate and never added together.
- Legacy rows without `estimated_cost_usd` receive a numeric estimate only from the exact
  documented `ESTIMATE $… (model price DO NOT KNOW…)` `cost_basis` format. Ambiguous text
  and historical zero/unknown costs remain unresolved; the log is never rewritten and an
  estimate never becomes a verified actual.
- Unknown-cap, unknown-actual, missing-estimate, legacy, and unreadable entries
  are counted. They force `RECONCILIATION_REQUIRED`; numeric totals are labeled
  known subsets, and actual total becomes `null` / DO NOT KNOW when actuals are
  incomplete. Tiny positive values are not rounded to zero.
- Scope is explicitly `SHARED_LOG_ONLY__NOT_SYSTEM_WIDE`. Separate ledgers,
  non-participating reservations, and cross-program locking are not included;
  this is not yet a system-wide $300 compliance view.

## Tests

```
py -m pytest tests/ -q
```

Synthetic fixtures only; no network, no paid APIs, no real personal data.
Regressions cover null actuals, intent supersession, second-run estimated-spend
persistence, maximum-charge selection, tiny values, unreadable rows, HTML warnings,
and parity with `team_status.py`.

— Vibe Computer Code