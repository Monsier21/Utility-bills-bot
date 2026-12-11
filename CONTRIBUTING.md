# Contributing

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check .
pytest
```

- Tests run fully offline on fictional bills in `tests/fixtures`. **Never** add real bills,
  names, addresses, account numbers or screenshots with personal data to the repository.
- Regenerate the fictional PDFs with `python tools/make_fixtures.py`.
- A new bill format needs: a parser in `utilities/parsers.py`, a fixture and tests that also
  cover a changed layout (the parser must stop with `BillError`, not guess).
- Keep the rule: money logic stops on doubt. A wrong silent number is worse than an error.
