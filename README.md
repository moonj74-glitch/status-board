# Status Board

One auto-generated page that answers "where is everything" — rendered from
the Notes Rule notes files and the tools' own outputs. Agents never edit the
board; they write notes, and the board is rebuilt. Read-only over its sources.

## Use

```
py -m status_board build --roots C:\...\AI-Drive-mirror --out board.html --json \
    --usage C:\...\.claude-credit-tools\usage.jsonl --rcc C:\...\recordings.db
```

- Scans `--roots` for `NOTES*`/`STATUS*`/`QUEUE*` files (open items highlighted),
  `* - Shot List.json` outputs, and optionally the shared usage log and an RCC
  database.
- `--out` writes a static HTML board (new path only); `--json` prints the board
  as JSON for other agents.

## Tests

```
py -m pytest tests/ -q
```

Synthetic fixtures only; no network, no paid APIs, no real personal data.
