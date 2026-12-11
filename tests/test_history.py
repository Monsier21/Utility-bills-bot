from test_bot import Chat, chat, recorded  # noqa: F401  (фикстуры)
from utilities.parsers import parse_file, parse_gas
from utilities.sheets import DATA, NOTES, READINGS

from test_bills import SAMPLES


def readings(chat):
    return {r[1]: r for r in chat.book.sheets[READINGS][1:]}


def test_values_read_from_real_bills():
    got = {}
    for name in ("erc.pdf", "power.pdf", "gas.html"):
        bill = parse_file((SAMPLES / name).read_bytes())
        assert bill.problems == []
        for c in bill.charges:
            got[c.name] = (c.start, c.end, c.volume, c.unit, c.tariff, c.penalty)
    assert got == {
        "Водоснабжение": ("1412", "1415", "3.000", "м³", "47.1", ""),
        "Водоотведение": ("", "", "3.000", "м³", "34.82", ""),
        "Абонплата водоснабжения": ("", "", "", "", "", ""),
        "Абонплата водоотведения": ("", "", "", "", "", ""),
        "Тепло": ("", "", "0.0", "Гкал", "1741.32", ""),
        "Обслуж. тепло": ("", "", "", "месяц", "46.28", ""),
        "Жилсервис": ("", "", "", "м²", "8.84", ""),
        "Свет": ("53669", "53713", "44", "кВт·ч", "4.320", ""),
        "Газ": ("", "", "0.27", "м³", "7.95689", "0.00")}


def test_missing_history_detail_does_not_stop_money():
    html = (SAMPLES / "gas.html").read_text(encoding="utf-8").replace("Тариф, грн", "Ціна, грн")
    bill = parse_gas(html)
    assert str(bill.charges[0].due) == "2.14" and "тариф" in bill.problems[0]


def test_record_writes_history_once(recorded):
    assert len(readings(recorded)) == 9
    assert readings(recorded)["Свет"][:5] == ["10.2026", "Свет", 53669.0, 53713.0, 44.0]
    counts = len(recorded.book.sheets[READINGS]), len(recorded.book.sheets[NOTES])
    recorded.files()
    recorded.press("✅ Записать")
    recorded.press("Перезаписать")
    assert counts == (len(recorded.book.sheets[READINGS]), len(recorded.book.sheets[NOTES]))


def test_history_only_leaves_money_alone(chat):
    chat.files()
    chat.press("📚")
    assert chat.months == {} and len(chat.book.sheets[DATA]) == 1
    assert len(readings(chat)) == 9 and "их оплаты не менял" in chat.last


def test_history_only_after_record_keeps_data(recorded):
    before = [list(r) for r in recorded.book.sheets[DATA]]
    recorded.files()
    recorded.press("📚")
    assert recorded.book.sheets[DATA] == before


def test_hand_edited_history_is_not_overwritten(recorded):
    row = recorded.book.sheets[READINGS][1]
    row[6] = 99
    recorded.files()
    recorded.press("📚")
    assert row[6] == 99
    assert any("уже другие значения" in m[1] for m in recorded.api.sent)


def test_reason_of_manual_fix_is_saved(chat):
    chat.files()
    chat.press("✏️")
    chat.press("Газ")
    chat.text("5,8")
    chat.text("сумма из Приват24")
    chat.press("✅ Записать")
    assert ["10.2026", "Исправлено вручную",
            "Газ: 2,14 → 5,8. Причина: сумма из Приват24"] in chat.book.sheets[NOTES]


def test_archive_keeps_originals_without_duplicates(chat):
    chat.files()
    chat.files()
    stored = sorted((chat.path.parent / "bills" / "2026-10").iterdir())
    assert [p.name.split("_")[0] for p in stored] == ["erc", "gas", "power"]
    assert {p.read_bytes() for p in stored} == {
        (SAMPLES / n).read_bytes() for n in ("erc.pdf", "power.pdf", "gas.html")}


def test_sheet_failure_keeps_draft(chat):
    chat.files()
    button = chat.buttons()["✅ Записать"]
    chat.book.fail = True
    chat.push(button=button)
    chat.book.fail = False
    chat.push(button=button)
    assert "2026-11" in chat.months and len(readings(chat)) == 9
