from datetime import datetime

import pytest

from test_bot import Chat, chat, recorded  # noqa: F401
from utilities import analytics as a
from utilities.setup import prepare
from utilities.sheets import EXPENSES, READINGS, LedgerError


def block(chat, section):
    grid = chat.book.sheets[a.ANALYTICS]
    return {r[section.first]: r[section.first + 1:section.first + len(section.head)]
            for r in grid[section.row + 1:section.row + 1 + section.rows] if r[section.first]}


def test_month_window_crosses_year():
    months = a.last_months("2027-02")
    assert months[0] == "2026-03" and months[-1] == "2027-02" and len(months) == 12


def test_grid_is_always_the_same_size(chat):
    grid = chat.book.sheets[a.ANALYTICS]
    assert len(grid) == a.HEIGHT and all(len(r) == a.WIDTH for r in grid)
    assert grid[0][0] == a.MARKER


def test_october_values(chat):
    chat.files()
    chat.press("📚")
    costs = block(chat, a.UTIL)["10.2026"]
    named = dict(zip(a.SERVICES, costs))
    assert named["Свет"] == 756.0 and named["Вода"] == pytest.approx(252.23)
    assert named["Домофон"] == 65.0 and named["Жилсервис"] == pytest.approx(311.17)
    assert named["Тепло"] == 0.0 and named["Обслуж. тепло"] == pytest.approx(46.28)
    assert [block(chat, x)["10.2026"] for x in (a.WATER, a.POWER, a.GAS)] == [[3.0], [44.0], [0.27]]
    assert block(chat, a.TARIFF)["10.2026"][0] == 4.32
    assert block(chat, a.GAS)["09.2026"] == [""]


def test_year_totals_use_payment_dates(recorded):
    recorded.press("💵")
    recorded.press("Вся сумма")
    recorded.press("Сегодня")
    recorded.text("/bills")
    recorded.press("✅ Оплатил всё")
    recorded.press("Сегодня")
    recorded.book.sheets[EXPENSES] += [["05.01.2027", 100, "Прочее", "", "a"]]
    recorded.text("🔗 Таблица")
    years = block(recorded, a.YEAR)
    assert years["2026"][:6] == pytest.approx(
        [9000, 1432.82, 10432.82, 1432.82, 0, 9000])
    assert years["2027"][:6] == [0, 0, 0, 0, 100, -100]


def test_bad_cell_keeps_old_table_and_action_works(chat):
    before = [list(r) for r in chat.book.sheets[a.ANALYTICS]]
    chat.book.sheets[READINGS].append(["09.2026", "Свет", "abc"] + [""] * 7)
    chat.files()
    chat.press("✅ Записать")
    assert "Итого | 10432,82" in chat.last
    assert chat.book.sheets[a.ANALYTICS] == before and chat.bot.ledger.changed


def test_daily_refresh_picks_up_manual_edits(chat):
    chat.bot.now = lambda: datetime(2026, 12, 1, 9)
    chat.book.sheets[EXPENSES].append(["01.11.2026", 77, "Прочее", "", "a"])
    chat.bot.tick()
    assert block(chat, a.YEAR)["2026"][4] == 77


def test_charts_are_valid_and_not_duplicated():
    requests = a.chart_requests(5, {})
    titles = [a.data_rows(r["addChart"]["chart"]["spec"]) for r in requests]
    assert not any("title" in r["addChart"]["chart"]["spec"] for r in requests)
    assert len(titles) == len(set(titles)) == 6
    existing = {x.key: n for n, x in enumerate(a.SECTIONS)}  # id 0 тоже настоящий
    updates = a.chart_requests(5, existing)
    assert [next(iter(r)) for r in updates] == [
        "updateChartSpec", "updateEmbeddedObjectPosition"] * 6
    assert updates[0]["updateChartSpec"]["spec"] == requests[0]["addChart"]["chart"]["spec"]
    del existing[a.YEAR.key]
    assert sum("addChart" in r for r in a.chart_requests(5, existing)) == 1
    grid = a.build_grid({}, {}, {}, [], datetime(2026, 11, 30))
    for request in requests:  # каждый ряд начинается со своей шапки внутри таблицы
        basic = request["addChart"]["chart"]["spec"]["basicChart"]
        for item in [basic["domains"][0]["domain"]] + [s["series"] for s in basic["series"]]:
            source = item["sourceRange"]["sources"][0]
            assert source["endRowIndex"] <= a.HEIGHT and source["endColumnIndex"] <= a.WIDTH
            assert grid[source["startRowIndex"]][source["startColumnIndex"]] != ""


def test_foreign_analytics_sheet_is_not_touched(chat):
    chat.book.sheets[a.ANALYTICS] = [["мои расчёты"]]
    with pytest.raises(LedgerError):
        prepare(chat.book)
    assert chat.book.sheets[a.ANALYTICS] == [["мои расчёты"]]


def test_setup_twice(chat):
    prepare(chat.book)
    assert chat.book.analytics_designed == a.ANALYTICS


def test_charts_and_tables_form_two_straight_columns():
    heights, widths = [21] * 200, [100] * 26
    for request in a.format_requests(5):
        change = request.get("updateDimensionProperties")
        if change:
            target = heights if change["range"]["dimension"] == "ROWS" else widths
            for i in range(change["range"]["startIndex"], change["range"]["endIndex"]):
                target[i] = change["properties"]["pixelSize"]
    bottom = 0
    for section, request in zip(a.SECTIONS, a.chart_requests(5, {})):
        position = request["addChart"]["chart"]["position"]["overlayPosition"]
        top = position["anchorCell"]["rowIndex"]
        assert top == section.row and section.row - 1 >= bottom  # блоки не пересекаются
        bottom = section.row + 1 + section.rows
        # высота как у шапки и строк таблицы плюс поправка на отрисовку (до 6 px)
        assert position["heightPixels"] - sum(heights[top:bottom]) == (section.rows + 1) // 2
        column = position["anchorCell"]["columnIndex"]
        # все графики в одной колонке нужной ширины, все таблицы начинаются в другой
        assert column == 0 and sum(widths[:a.TABLE_COLUMN]) == position["widthPixels"]
        assert section.first == a.TABLE_COLUMN
        assert section.first + len(section.head) <= a.WIDTH
        assert a.data_rows(request["addChart"]["chart"]["spec"])[0] == section.row
    assert bottom <= a.LAYOUT_ROWS


def test_banner_ends_where_its_table_ends():
    painted = {}
    for request in a.format_requests(5):
        cells = request.get("repeatCell", {})
        place = cells.get("range", {})
        if "backgroundColor" in cells.get("fields", "") and "startRowIndex" in place:
            painted[place["startRowIndex"]] = (place["startColumnIndex"], place["endColumnIndex"])
    for section in a.SECTIONS:
        end = section.first + len(section.head)
        assert painted[section.row - 1] == (0, end)
        assert painted[section.row] == (section.first, end)


def test_old_charts_are_moved_never_deleted():
    charts = [(1, "Расход воды"), (2, "мой график"), (3, "Тарифы"), (4, "2. Вода, м³")]
    moves = a.old_chart_moves(charts, 99)
    assert [m["updateEmbeddedObjectPosition"]["objectId"] for m in moves] == [1, 3]
    assert not any("delete" in key.lower() for m in moves for key in m)
    assert not a.OLD_TITLES & {x.title for x in a.SECTIONS}


def fake_google(fail_move=False):
    from test_design import Sheet, Spreadsheet
    from utilities.google_book import GoogleBook

    class Fake(Spreadsheet):
        added = []

        def fetch_sheet_metadata(self, params=None):
            return {"sheets": [{"properties": {"title": a.ANALYTICS, "sheetId": 5},
                                "charts": [{"chartId": 1, "spec": {"title": "Тарифы"}}]}]}

        def add_worksheet(self, title, rows, cols):
            self.added.append(title)
            return Sheet(99)

    book = GoogleBook.__new__(GoogleBook)
    book.spreadsheet, book._sheets, book._dirty = Fake(), {}, set()
    book.spreadsheet.fail, book.spreadsheet.added = fail_move, []
    return book


def test_year_rule_is_added_then_replaced_in_place():
    added = a.year_rule(5)["addConditionalFormatRule"]
    assert added["rule"]["booleanRule"]["condition"]["values"][0][
        "userEnteredValue"] == '=$C6<>""'
    old = {"booleanRule": {"condition": {"values": [{"userEnteredValue": '=$C86<>""'}]}}}
    foreign = {"gradientRule": {}}
    assert a.year_rule(5, [foreign, old])["updateConditionalFormatRule"]["index"] == 1
    assert "addConditionalFormatRule" in a.year_rule(5, [foreign])


def test_previous_layout_charts_are_reused_not_duplicated():
    previous = ["1. Коммуналка по услугам, грн (начислено + перерасчёт)", "2. Вода, м³",
                "3. Свет, кВт·ч", "4. Газ, м³", "5. Тарифы, грн за единицу",
                "6. Доходы и расходы по годам, грн (по датам оплат)"]
    found = a.own_charts([(n, {"title": t}) for n, t in enumerate(previous)])
    assert found == {"utilities": 0, "water": 1, "power": 2, "gas": 3,
                     "tariffs": 4, "year": 5}
    assert not any("addChart" in r for r in a.chart_requests(5, found))
    # следующий запуск: названий уже нет, а Google отдаёт только сами диапазоны
    # (порядок рядов, лишние поля и отсутствие меток не должны мешать)
    untitled = [(n, {"basicChart": {**a.chart(5, x)["spec"]["basicChart"], "series": []},
                     "hiddenDimensionStrategy": "SKIP_HIDDEN_ROWS_AND_COLUMNS"})
                for n, x in enumerate(a.SECTIONS)]
    assert a.own_charts(untitled) == {x.key: n for n, x in enumerate(a.SECTIONS)}
    assert a.own_charts([(1, {}), (2, {"basicChart": {"domains": []}})]) == {}


def test_second_setup_updates_the_same_six_charts():
    book = fake_google()
    charts = [{"chartId": n, "spec": a.chart(5, x)["spec"]} for n, x in enumerate(a.SECTIONS)]
    book.spreadsheet.fetch_sheet_metadata = lambda params=None: {"sheets": [
        {"properties": {"title": a.ANALYTICS, "sheetId": 5}, "charts": charts}]}
    book.design_analytics(a.ANALYTICS)
    (requests,) = book.spreadsheet.batches
    assert sum("updateChartSpec" in r for r in requests) == 6
    assert not any("addChart" in r for r in requests) and book.spreadsheet.added == []


def test_colors_match_and_legend_follows_table():
    def colors(section):
        return [s["colorStyle"]["rgbColor"]
                for s in a.chart(5, section)["spec"]["basicChart"]["series"]]

    by_service = dict(zip(a.SERVICES, reversed(colors(a.UTIL))))
    for name, section in (("Вода", a.WATER), ("Свет", a.POWER), ("Газ", a.GAS)):
        assert colors(section) == [by_service[name]]
    tariffs = colors(a.TARIFF)
    assert [tariffs[0], tariffs[1], tariffs[3]] == [by_service[x] for x in ("Свет", "Вода", "Газ")]
    columns = [s["series"]["sourceRange"]["sources"][0]["startColumnIndex"]
               for s in a.chart(5, a.UTIL)["spec"]["basicChart"]["series"]]
    assert columns == sorted(columns, reverse=True)


def test_unknown_untitled_chart_stops_without_changes():
    book = fake_google()
    book.spreadsheet.fetch_sheet_metadata = lambda params=None: {"sheets": [
        {"properties": {"title": a.ANALYTICS, "sheetId": 5},
         "charts": [{"chartId": 7, "spec": {}}]}]}
    with pytest.raises(LedgerError):
        book.design_analytics(a.ANALYTICS)
    assert book.spreadsheet.batches == [] and book.spreadsheet.added == []


def test_move_happens_first():
    book = fake_google()
    book.design_analytics(a.ANALYTICS)
    first, second = book.spreadsheet.batches
    assert book.spreadsheet.added == [a.TRASH]
    assert [list(r) for r in first] == [["updateEmbeddedObjectPosition"]]
    assert sum("addChart" in r for r in second) == 6


def test_failed_move_creates_nothing():
    book = fake_google(fail_move=True)
    with pytest.raises(LedgerError):
        book.design_analytics(a.ANALYTICS)
    assert book.spreadsheet.batches == []
