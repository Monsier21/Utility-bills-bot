import pytest

from test_bot import Chat, chat  # noqa: F401
from utilities import design
from utilities.google_book import GoogleBook
from utilities.sheets import DATA, DUE_PAYS, DUES, HEADS, NOTES, PAYMENTS, LedgerError


class Sheet:
    def __init__(self, number):
        self.id, self.row_count, self.written = number, 500, []

    def update(self, rows, start, value_input_option=None):
        self.written.append((start, rows))


class Spreadsheet:
    def __init__(self):
        self.sheets = {t: Sheet(n) for n, t in enumerate(HEADS)}
        self.batches, self.rules, self.fail = [], {}, False

    def worksheet(self, title):
        return self.sheets[title]

    def fetch_sheet_metadata(self, params=None):
        if params:  # ширины после автоподгонки
            titles = [r.strip("'") for r in params["ranges"]]
            return {"sheets": [{"properties": {"title": t, "sheetId": self.sheets[t].id},
                                "data": [{"columnMetadata": [{"pixelSize": 100}] * len(HEADS[t])}]}
                               for t in titles]}
        return {"sheets": [{"properties": {"title": t, "sheetId": s.id},
                            "conditionalFormats": self.rules.get(t, [])}
                           for t, s in self.sheets.items()]}

    def batch_update(self, body):
        if self.fail:
            raise RuntimeError("сеть")
        self.batches.append(body["requests"])


@pytest.fixture
def book():
    result = GoogleBook.__new__(GoogleBook)
    result.spreadsheet, result._sheets, result._dirty = Spreadsheet(), {}, set()
    return result


def kinds(requests, kind):
    return [r[kind] for r in requests if kind in r]


def test_design_is_one_batch_with_font_and_no_value_changes(book):
    book.design(list(HEADS))
    requests = book.spreadsheet.batches[0]
    assert len(book.spreadsheet.batches) == 2  # оформление и запас по ширине
    assert {k for r in requests for k in r} == {
        "repeatCell", "updateSheetProperties", "updateDimensionProperties",
        "addConditionalFormatRule", "autoResizeDimensions"}
    for cell in kinds(requests, "repeatCell"):  # только оформление
        assert list(cell["cell"]) == ["userEnteredFormat"]
        assert all(f.startswith("userEnteredFormat.") for f in cell["fields"].split(","))
    assert all(c["cell"]["userEnteredFormat"].get("textFormat", {}).get("fontSize", 14) == 14
               for c in kinds(requests, "repeatCell"))


def test_long_text_columns_are_fixed_not_autofit():
    requests = design.design_requests(NOTES, 7, set())
    fitted = [r["dimensions"]["startIndex"] for r in kinds(requests, "autoResizeDimensions")]
    assert fitted == [0, 1]
    assert kinds(requests, "updateDimensionProperties")[0]["properties"]["pixelSize"] == 720


def test_rules_not_duplicated_on_second_run(book):
    book.design([DUES])
    added = kinds(book.spreadsheet.batches[0], "addConditionalFormatRule")
    book.spreadsheet.rules[DUES] = [a["rule"] for a in added]
    book.design([DUES])
    assert len(added) == 3
    assert not kinds(book.spreadsheet.batches[2], "addConditionalFormatRule")


def test_tidy_includes_formula_sheets_once(book):
    book.write(PAYMENTS, 2, "A", ["x"])
    book.write(DUE_PAYS, 2, "A", ["x"])
    book.tidy()
    book.tidy()
    ids = {r["autoResizeDimensions"]["dimensions"]["sheetId"]
           for r in book.spreadsheet.batches[0]}
    assert len(book.spreadsheet.batches) == 2
    assert ids == {book.spreadsheet.sheets[t].id for t in (PAYMENTS, DATA, DUE_PAYS, DUES)}


def test_failed_tidy_retries_next_time(book):
    book.write(DATA, 2, "A", ["x"])
    book.spreadsheet.fail = True
    with pytest.raises(LedgerError):
        book.tidy()
    book.spreadsheet.fail = False
    book._sheets.clear()
    book.tidy()
    assert len(book.spreadsheet.batches) == 2


def test_padding_skips_fixed_columns_and_does_not_accumulate(book):
    book.design([NOTES])
    book.write(NOTES, 2, "A", ["x"])
    book.tidy()
    for batch in book.spreadsheet.batches[1::2]:
        pads = kinds(batch, "updateDimensionProperties")
        assert [p["range"]["startIndex"] for p in pads] == [0, 1]
        assert {p["properties"]["pixelSize"] for p in pads} == {124}


def test_tidy_failure_does_not_break_bot(chat):
    def broken():
        raise LedgerError("нет связи")
    chat.book.tidy = broken
    chat.files()
    chat.press("✅ Записать")
    assert "Итого | 10432,82" in chat.last


def test_setup_applies_design(chat):
    assert chat.book.designed == list(HEADS)


def test_tab_order_moves_only_and_keeps_foreign_sheets():
    from utilities.setup import TAB_ORDER
    assert set(TAB_ORDER) == {*HEADS, "Аналитика"} and TAB_ORDER[0] == DATA
    tabs = ["Аркуш1", *HEADS, "На удаление", "Аналитика"]
    order = list(tabs)
    for request in design.tab_order_requests(list(enumerate(tabs)), TAB_ORDER, "На удаление"):
        change = request["updateSheetProperties"]
        assert change["fields"] == "index" and set(change["properties"]) == {"sheetId", "index"}
        # как делает Google: новый index считается по положению до перемещения
        name, index = tabs[change["properties"]["sheetId"]], change["properties"]["index"]
        current = order.index(name)
        order.insert(index, name)
        del order[current if index > current else current + 1]
    assert order == [*TAB_ORDER, "Аркуш1", "На удаление"]
