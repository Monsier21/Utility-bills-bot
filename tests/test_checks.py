from decimal import Decimal as D

import pytest

from test_bot import Chat, chat  # noqa: F401
from utilities.checks import check, previous_month
from utilities.setup import prepare
from utilities.sheets import DEFAULTS, NOTES, READINGS, SETTINGS


def row(name="Свет", unit="кВт·ч", **values):
    base = dict.fromkeys(["start", "end", "volume", "tariff", "recalc", "penalty"], "")
    return {**base, "name": name, "unit": unit, **{k: str(v) for k, v in values.items()}}


def run(current, history=None, key="2026-11"):
    return check([current], history or {}, key, D(30), D(50))


def test_previous_month_crosses_year():
    assert previous_month("2027-01") == "2026-12"
    assert previous_month("2026-11") == "2026-10"


def test_no_history_no_comparison():
    assert run(row(volume=500, tariff="4.32")) == []


def test_tariff_change_and_same_value_written_differently():
    old = {("2026-10", "Свет"): row(tariff="4.32")}
    assert "4,32 → 4,8" in run(row(tariff="4.80"), old)[0]
    assert run(row(tariff="4.320"), old) == []


def test_tariff_compared_across_gap():
    assert run(row(tariff="5"), {("2026-07", "Свет"): row(tariff="4")})


@pytest.mark.parametrize("before,now,tariff,warns", [
    (100, 130, "4.32", True),      # +30% и 129,6 грн
    (100, 129, "4.32", False),     # меньше 30%
    (3, 6, "4.32", False),         # +100%, но 13 грн
    (0, 20, "4.32", True),         # было 0
    (200, 100, "4.32", False),     # снижение
])
def test_growth_thresholds(before, now, tariff, warns):
    found = run(row(volume=now, tariff=tariff),
                {("2026-10", "Свет"): row(volume=before, tariff=tariff)})
    assert bool(found) == warns


def test_compares_with_year_ago():
    found = run(row(volume=200, tariff="4.32"),
                {("2025-11", "Свет"): row(volume=100, tariff="4.32")})
    assert len(found) == 1 and "год назад" in found[0]


def test_readings_gap_and_volume_mismatch():
    history = {("2026-10", "Свет"): row(end=100)}
    assert "разрыв" in run(row(start=105, end=110, volume=5), history)[0]
    assert run(row(start=100, end=110, volume=10), history) == []
    assert "объём 12" in run(row(start=100, end=110, volume=12), history)[0]
    assert "меньше начальных" in run(row(start=100, end=90), history)[0]


def test_extra_charge_over_meter_and_penalty():
    found = run(row(start=53669, end=53713, volume=44, tariff="4.320", recalc="565.92"))
    assert "565,92" in found[0] and "131 кВт·ч" in found[0]
    assert "пеня 1,5" in run(row(penalty="1.50"))[0]
    assert run(row(penalty="0.00")) == []


def test_october_draft_shows_check_and_saves_it(chat):
    chat.files()
    assert "🔎 Проверки" in chat.last and "131 кВт·ч" in chat.last
    chat.press("📚")
    assert any(r[1] == "Проверка" for r in chat.book.sheets[NOTES][1:])
    # повторная отправка не сравнивает месяц сам с собой и не создаёт дублей
    count = len(chat.book.sheets[NOTES])
    chat.files()
    chat.press("📚")
    assert len(chat.book.sheets[NOTES]) == count


def test_uses_history_from_sheet(chat):
    chat.book.sheets[READINGS].append(
        ["09.2026", "Свет", 53000, 53600, 10, "кВт·ч", 4, "", "", ""])
    chat.files()
    assert "тариф изменился 4 → 4,32" in chat.last
    assert "разрыв в показаниях" in chat.last and "расход вырос" in chat.last


def test_bad_history_cell_does_not_block_draft(chat):
    chat.book.sheets[READINGS].append(["09.2026", "Свет", "abc"] + [""] * 7)
    chat.files()
    assert "ЧЕРНОВИК" in chat.last
    assert any("не выполнены" in m[1] for m in chat.api.sent)


def test_setup_adds_new_settings_without_touching_old(chat):
    sheet = chat.book.sheets[SETTINGS]
    del sheet[3:]
    sheet[1][1] = 9500
    prepare(chat.book)
    assert [r[1] for r in sheet[1:]] == [9500, *[row[1] for row in DEFAULTS[1:]]]
    prepare(chat.book)
    assert len(sheet) == len(DEFAULTS) + 1


def test_threshold_from_settings(chat):
    chat.book.sheets[SETTINGS][3][1] = 500
    assert chat.bot.ledger.thresholds() == (D(500), D(50))
