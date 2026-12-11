# Security

## What the bot protects

- **Owner only.** The bot answers one Telegram user (`OWNER_ID`) and only in a private chat.
  Everyone else gets no reply at all.
- **Secrets stay local.** `BOT_TOKEN`, `SHEET_ID` and the Google key live in `.env` and
  `service_account.json`, both git-ignored. Nothing is logged with them, and error messages
  from Google are reduced to a short text without credentials.
- **Least privilege.** The Google service account only gets the spreadsheet you share with it
  (the `spreadsheets` scope, no Drive-wide access).
- **Bills are never executed.** HTML bills are read as text, scripts are skipped. Unknown or
  changed layouts stop the calculation instead of guessing.
- **Data is not deleted.** The bot appends and repairs; old charts and unneeded sheets are
  moved to a trash sheet, never removed.

## Before you publish a fork

Run `git log -p | grep -iE "token|private_key|service_account"` and make sure `.env`,
`service_account.json`, `data/` and real bills were never committed. If a secret was ever
committed, **rotate it** (revoke the bot token in @BotFather, delete the Google key) rather
than only removing the file: git history keeps it.

## Reporting a vulnerability

Please open a private security advisory on GitHub (Security tab, "Report a vulnerability")
instead of a public issue. Do not include real tokens or bills in the report.
