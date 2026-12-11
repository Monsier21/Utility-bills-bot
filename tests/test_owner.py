from decimal import Decimal as D

import pytest

from test_bot import Chat, chat, recorded  # noqa: F401
from utilities.setup import prepare
from utilities.sheets import (DATA, DUE_PAYS, DUES, EXPENSES, LEASE, LEASE_ROWS, PAYMENTS,
                              LedgerError)

KEY = "2026-10"


def rows(chat, sheet):
    return chat.book.sheets[sheet][1:]


@pytest.fixture
def history(chat):
    chat.files()
    chat.press("📚")
    return chat


def test_dues_from_bills_without_zero_and_waste(history):
    assert {r[1]: r[2] for r in rows(history, DUES)} == {
        "Обслуж. тепло": 46.28, "Вода": 252.23, "Свет": 756.0,
        "Жилсервис": 311.17, "Домофон": 65.0, "Газ": 2.14}
    first = rows(history, DUES)[0]
    assert first[3].startswith("=SUMIFS(") and first[4] == "=C2-D2"
    assert not history.book.sheets[DATA][1:] and not history.book.sheets[PAYMENTS][1:]


def test_record_saves_dues_once(recorded):
    count = len(rows(recorded, DUES))
    recorded.files()
    recorded.press("📚")
    assert count == 6 and len(rows(recorded, DUES)) == 6


def test_manual_tenant_fix_does_not_change_dues(chat):
    chat.files()
    chat.press("✏️")
    chat.press("Газ")
    chat.text("5,80")
    chat.press("Пропустить")
    chat.press("📚")
    assert {r[1]: r[2] for r in rows(chat, DUES)}["Газ"] == 2.14


def test_changed_due_is_reported_not_overwritten(history):
    history.book.sheets[DUES][1][2] = 50
    history.files()
    history.press("📚")
    assert rows(history, DUES)[0][2] == 50
    assert any("другие суммы: Обслуж. тепло" in m[1] for m in history.api.sent)


def test_months_before_october_are_not_tracked(chat):
    assert chat.bot.ledger.save_dues("2026-09", {"Свет": "10"}) == []
    assert not rows(chat, DUES)


def test_missing_formulas_are_repaired(history):
    del history.book.sheets[DUES][1][3:]
    history.bot.ledger.save_dues(KEY, {})
    assert history.book.sheets[DUES][1][3].startswith("=SUMIFS(")


def test_pay_all(history):
    history.text("/bills")
    assert "Всего: 1432,82" in history.last
    history.press("✅ Оплатил всё")
    history.press("Сегодня")
    assert "1432,82 от 30.11.2026" in history.last and "всё оплачено" in history.last
    assert len(rows(history, DUE_PAYS)) == 6
    history.text("/bills")
    assert "всё оплачено" in history.last


def test_pay_one_service_part_then_rest_other_date(history):
    history.text("/bills")
    history.press("Свет")
    history.press("Другая сумма")
    history.text("abc")
    history.text("700")
    history.press("Другая дата")
    history.text("01.12.2026")
    assert "не наступила" in history.last
    history.text("10.11.2026")
    assert "700 от 10.11.2026" in history.last and "732,82" in history.last
    history.text("/bills")
    assert "• Свет: 56" in history.last
    history.press("Свет")
    history.press("Вся сумма")
    history.press("Сегодня")
    history.text("/bills")
    assert "Свет" not in history.last


def test_overpay_allowed_and_removed_from_list(history):
    history.text("/bills")
    history.press("Газ")
    history.press("Другая сумма")
    history.text("5,80")
    history.press("Сегодня")
    item = history.bot.ledger.dues()[(KEY, "Газ")]
    assert item["payments"][0]["amount"] == D("5.80")


def test_stale_and_double_press_do_not_duplicate(history):
    history.text("/bills")
    history.press("✅ Оплатил всё")
    data = history.press("Сегодня")
    history.push(button=data)
    assert len(rows(history, DUE_PAYS)) == 6 and "неактуальна" in history.last


def test_retry_after_lost_reply(history):
    history.text("/bills")
    history.press("✅ Оплатил всё")
    history.book.lose_reply = True
    data = history.press("Сегодня")
    history.start()
    history.push(button=data)
    assert len(rows(history, DUE_PAYS)) == 6 and "Записал оплату" in history.last


def test_old_debt_warning(history):
    history.bot.ledger.save_dues("2026-11", {"Свет": "800"})
    history.text("/bills")
    assert any("дважды" in m[1] for m in history.api.sent)


def test_no_dues_yet(chat):
    chat.text("/bills")
    assert "пока нет" in chat.last


def test_expense_full_flow(chat):
    chat.text("/expense")
    chat.text("0")
    chat.text("1 250,50")
    chat.press("Ремонт")
    chat.text("=1+1 замена крана")
    chat.press("Другая дата")
    chat.text("32.11.2026")
    chat.text("05.11.2026")
    assert rows(chat, EXPENSES)[0][:4] == ["05.11.2026", 1250.5, "Ремонт", "=1+1 замена крана"]
    assert "Записал расход" in chat.last


def test_expense_skip_comment_cancel_and_retry(chat):
    chat.text("/expense")
    chat.press("Отмена")
    assert "ничего не записано" in chat.last and not rows(chat, EXPENSES)
    chat.text("/expense")
    chat.text("100")
    chat.press("Прочее")
    chat.press("Пропустить")
    chat.book.lose_reply = True
    data = chat.press("Сегодня")
    chat.start()
    chat.push(button=data)
    chat.push(button=data)
    assert len(rows(chat, EXPENSES)) == 1 and rows(chat, EXPENSES)[0][3] == ""


def test_expense_keeps_unfinished_draft(chat):
    chat.files()
    save = chat.buttons()["✅ Записать"]
    chat.text("/expense")
    chat.text("10")
    chat.press("Прочее")
    chat.press("Пропустить")
    chat.press("Сегодня")
    chat.push(button=save)
    assert len(rows(chat, DATA)) == 1


def test_lease_sheet_created_once_and_user_values_kept(chat):
    assert chat.book.sheets[LEASE][1:] == LEASE_ROWS
    chat.book.sheets[LEASE][1][1] = "01.01.2026"
    prepare(chat.book)
    assert chat.book.sheets[LEASE][1][1] == "01.01.2026"
    assert len(chat.book.sheets[LEASE]) == len(LEASE_ROWS) + 1


def test_foreign_sheet_with_new_name_is_not_touched(chat):
    chat.book.sheets[EXPENSES] = [["моё"], ["данные"]]
    with pytest.raises(LedgerError):
        prepare(chat.book)
    assert chat.book.sheets[EXPENSES] == [["моё"], ["данные"]]


def test_payment_without_due_row_is_error(history):
    history.book.sheets[DUE_PAYS].append(["09.2026", "Свет", "01.10.2026", 1, "x"])
    history.text("/bills")
    assert "⛔ Таблица" in history.last
