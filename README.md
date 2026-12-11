# Utility Bills Bot

[![CI](https://github.com/Monsier21/Utility-bills-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/Monsier21/Utility-bills-bot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License](https://img.shields.io/badge/license-MIT-green)

🇷🇺 [Русская версия](README.ru.md)

A personal Telegram bot for a landlord. Send it the monthly utility bills (two PDFs and one
HTML file), and it parses them, calculates what the tenant owes, writes everything into a
Google Sheet, and hands back a ready-to-send message for the tenant. It also tracks payments,
expenses, reminders and analytics.

> The bot's interface and the supported bills are **Ukrainian** (water/heat, electricity and
> gas providers of one city). The code is organised so that adding another provider means
> adding one parser. See [Limitations](#limitations).

## Why this project

Utility bills are a small domain with unforgiving rules: wrong money, silently, is worse than
no answer. The project is built around that:

- **The parser refuses to guess.** Every table, header, total and cross-check is verified;
  if a bill layout changes, calculation stops with a clear message instead of producing a
  plausible wrong number.
- **Money logic is isolated and tested** (`Decimal` only, no floats): debt carried inside a
  bill is hidden from the tenant, waste is never charged, December rolls into January, a
  tenant's unpaid remainder is visible only to the owner.
- **Reliability by design**: a persistent outbox with message IDs (no duplicates after a
  crash or a lost reply), atomic state writes, drafts with ids that invalidate stale
  buttons, Google quota awareness (measured reads/writes per action), Google outages shown to the owner as a clear message, retry on startup and hourly for reminders.
- **Fully offline test suite** (140+ tests) running on fictional bills, on Linux and Windows,
  Python 3.11-3.13, in CI.

## Features

| Area | What it does |
|---|---|
| Bills | Reads 3 files, recognises them by content (not file name), calculates per-service amounts, shows a draft with warnings, then writes on confirmation |
| Smart checks | Tariff change, usage growth, gaps or mismatches in meter readings, charge above the meter, penalties |
| Ledger (Google Sheets) | Monthly calculations, tenant payments, provider payments per service, expenses, reading and tariff history, lease sheet, notes |
| Reminders | Daily at a chosen hour from dates in the sheet; catch-up after the PC was off; buttons "Done" and "Remind tomorrow" |
| Analytics | One sheet with tables and matching charts: income/expenses by year, costs by service, water/electricity/gas usage, tariffs |
| UX | Persistent keyboard menu, command list, summary, help |
| Ops | Windows autostart through Task Scheduler, single-instance lock, rotating log |

## Architecture

```mermaid
flowchart LR
    T[Telegram owner chat] -->|long polling| B[bot.py: dispatch, drafts, outbox]
    B --> P[parsers.py: PDF / HTML -> Bill]
    P --> C[calc.py: rules -> Result]
    C --> K[checks.py: warnings]
    B --> L[sheets.py: Ledger domain model]
    L --> G[google_book.py: gspread wrapper]
    G --> S[(Google Sheet)]
    B --> R[reminders.py] --> L
    L --> A[analytics.py + design.py] --> G
    B --> ST[store.py: state.json, atomic writes]
```

The Google Sheet is the single source of truth. The bot keeps only a small local state file
(outbox, drafts, dedupe ids). Data is never deleted: unneeded charts and sheets are moved to
a trash sheet.

```
utilities/
  parsers.py   bill formats -> Bill/Charge        calc.py      money rules (Decimal)
  checks.py    anomaly warnings                    sheets.py    ledger on top of a book
  bot.py       dispatcher, drafts, outbox          owner.py     payments and expenses flows
  reminders.py schedule + catch-up                 analytics.py charts and tables layout
  menu.py      keyboard, summary, help             design.py    formatting requests
  google_book.py  the only module that touches gspread
  telegram.py  minimal Bot API client (stdlib)    runtime.py   lock and log
```

## Setup

You need Python 3.11+, a Telegram bot token, and a Google service account.

1. **Bot.** Create a bot in [@BotFather](https://t.me/BotFather) and copy the token.
2. **Google.** In Google Cloud create a project, enable the *Google Sheets API*, create a
   service account and download its JSON key into the project folder as
   `service_account.json`.
3. **Sheet.** Create an empty Google Sheet and share it with the service account's email
   as *Editor*. Copy the sheet ID (or the whole link).
4. **Install.**
   ```bash
   python -m venv .venv
   .venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
   pip install -r requirements.txt
   ```
5. **Configure.** Copy `.env.example` to `.env`, fill `BOT_TOKEN`, `SHEET_ID`. Run
   `python main.py`, write anything to the bot: it replies with your Telegram ID. Put it
   into `OWNER_ID`, stop and start again.
6. **Prepare the sheet** (safe to repeat):
   ```bash
   python setup_sheet.py
   ```
7. **Run** `python main.py`, or on Windows use autostart:
   ```bash
   python autostart.py install      # also: start, stop, status
   ```

Try the parser without Telegram on the fictional bills:

```bash
python tools/check_bills.py tests/fixtures/erc.pdf tests/fixtures/power.pdf tests/fixtures/gas.html --rent 9000 --intercom 65
```

## Security

Owner-only bot, secrets in git-ignored `.env`, no credentials in errors or logs, least
privilege Google scope. Details and a pre-publish checklist: [SECURITY.md](SECURITY.md).
**Never commit real bills**: they contain names, addresses and account numbers. The repository
contains only fictional ones (generated by `tools/make_fixtures.py`).

## Development

```bash
pip install -r requirements-dev.txt
ruff check .
pytest
```

Tests use fake Telegram and Sheets objects, so they need neither network nor credentials.
See [CONTRIBUTING.md](CONTRIBUTING.md).

## Limitations

- Bill formats are those of specific Ukrainian providers; another provider needs a new parser
  (the architecture isolates it in `parsers.py`, with tests for changed layouts).
- One apartment and one owner per bot instance.
- Texts are in Russian/Ukrainian; there is no i18n layer yet.
- Autostart uses Windows Task Scheduler; on Linux/macOS run the bot with systemd/launchd/cron.
- It never moves money: it only records and calculates.

## License

[MIT](LICENSE)
