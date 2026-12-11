from datetime import date, datetime

import pytest

from test_bot import Chat, chat  # noqa: F401
from utilities.reminders import read_config
from utilities.sheets import LEASE, REMINDER_SETTINGS, SETTINGS, LedgerError


class Clock:
    def __init__(self, chat):
        self.chat, self.value = chat, datetime(2026, 11, 30, 18, 0)
        self.wire()

    def wire(self):
        self.chat.bot.now = lambda: self.value
        self.chat.bot.today = lambda: self.value.date()

    def at(self, month, day, hour=10, year=2026):
        """Переводит часы и возвращает новые сообщения."""
        self.value = datetime(year, month, day, hour, 5)
        before = len(self.chat.api.sent)
        self.chat.bot.tick()
        self.chat.bot.flush()
        return [m[1] for m in self.chat.api.sent[before:]]


@pytest.fixture
def clock(chat):
    result = Clock(chat)
    result.at(11, 30, 18)
    return result


def has(messages, word):
    return [m for m in messages if word in m]


def setting(chat, key, value):
    name = REMINDER_SETTINGS[key][0]
    next(r for r in chat.book.sheets[SETTINGS] if r[0] == name)[1] = value


def test_first_start_sends_no_backlog(chat):
    assert Clock(chat).at(11, 30, 18) == []


def test_first_of_month_after_ten_only_once(clock):
    assert clock.at(12, 1, 9) == []
    sent = clock.at(12, 1, 10)
    assert len(sent) == 2 and has(sent, "газа") and has(sent, "света")
    assert clock.at(12, 1, 11) == []
    clock.chat.start()
    clock.wire()
    assert clock.at(12, 1, 12) == []


def test_gas_repeats_unless_done(clock):
    clock.at(12, 1)
    assert has(clock.at(12, 4), "газа")


def test_gas_done_cancels_repeat_only_this_month(clock):
    clock.at(12, 1)
    clock.chat.push(button="rdone:gas_2026-12")
    assert not has(clock.at(12, 4), "газа")
    assert has(clock.at(1, 1, year=2027), "газа")


def test_pc_off_gives_one_actual_message(clock):
    sent = clock.at(12, 6, 15)
    assert len(has(sent, "газа")) == 1 and len(has(sent, "света")) == 1


def test_snooze_over_month_end(clock):
    clock.at(12, 26)
    clock.at(12, 31)
    clock.chat.push(button="rlater:water_2026-12")
    assert not has(clock.at(12, 31, 23), "воды")
    assert not has(clock.at(1, 1, 9, 2027), "воды")
    assert len(has(clock.at(1, 1, 10, 2027), "воды")) == 1
    assert not has(clock.at(1, 2, year=2027), "воды")


def test_upload_only_without_calculation(clock):
    assert has(clock.at(12, 13), "Пришли мне квитанции")


def test_upload_silent_when_recorded(chat):
    clock = Clock(chat)
    chat.files()
    chat.press("✅ Записать")
    assert not has(clock.at(11, 13, 12), "Пришли мне квитанции")


def test_tenants_every_three_days_until_paid(chat):
    clock = Clock(chat)
    clock.value = datetime(2026, 11, 10, 12)
    chat.files()
    chat.press("✅ Записать")
    clock.at(11, 13)
    assert has(clock.at(11, 15), "10432,82")
    assert not has(clock.at(11, 16), "арендаторов")
    chat.push(button="rdone:tenants_2026-11")
    assert "не записывает" in chat.last
    assert has(clock.at(11, 18), "арендаторов")
    chat.text("/pay")
    chat.press("Листопад")
    chat.press("Вся сумма")
    chat.press("Сегодня")
    assert not has(clock.at(11, 21), "арендаторов")


def test_providers_power_due_date_from_bill(chat):
    clock = Clock(chat)
    clock.value = datetime(2026, 11, 10, 12)
    chat.files()
    chat.press("📚")
    assert chat.bot.data["due_dates"] == {"2026-10": "2026-11-20"}
    setting(chat, "providers_before", 6)
    sent = has(clock.at(11, 14), "поставщикам")
    assert sent and "до 20.11.2026" in sent[0]
    assert has(clock.at(11, 17), "поставщикам")
    assert not has(clock.at(11, 18), "поставщикам")
    chat.text("/bills")
    chat.press("✅ Оплатил всё")
    chat.press("Сегодня")
    assert chat.bot.events()[1] and not any(
        e.rid.startswith("dues_") for e in chat.bot.events()[1])


def test_lease_and_meter(clock):
    clock.chat.book.sheets[LEASE][2][1] = "31.01.2027"
    assert has(clock.at(1, 1, year=2027), "Договор аренды заканчивается 31.01.2027")
    assert has(clock.at(1, 24, year=2027), "Договор")
    assert has(clock.at(10, 12, year=2028), "поверки счётчика воды: 10.01.2029")


def test_disabled_and_changed_day(clock):
    setting(clock.chat, "gas", 0)
    setting(clock.chat, "power", 2.0)
    assert clock.at(12, 1) == []
    assert has(clock.at(12, 2), "света")


@pytest.mark.parametrize("key,value", [("gas", 32), ("hour", 24), ("water", "abc"),
                                       ("lease_before_list", "30.5"),
                                       ("meter_gas", "2029-01-10")])
def test_bad_setting_reported_once_a_day(clock, key, value):
    setting(clock.chat, key, value)
    assert len(has(clock.at(12, 1, 10), "не проверены")) == 1
    assert clock.at(12, 1, 11) == []
    assert has(clock.at(12, 2, 10), "не проверены")


def test_checks_sheet_once_an_hour(clock):
    calls = []
    original = clock.chat.book.read
    clock.chat.book.read = lambda title: calls.append(title) or original(title)
    clock.at(12, 2, 12)
    count = len(calls)
    clock.chat.bot.tick()
    assert count and len(calls) == count < 20


def test_reminders_list(clock):
    clock.chat.text("/reminders")
    for word in ("01.12.2026: показания газа", "01.12.2026: показания света",
                 "13.12.2026: загрузить", "15.12.2026: оплата от арендаторов",
                 "26.12.2026", "12.10.2028: поверка счётчика воды"):
        assert word in clock.chat.last


def test_empty_values_are_off():
    config = read_config({"gas": ("x", ""), "hour": ("x", ""), "lease_before_list": ("x", ""),
                          "meter_gas": ("x", "")})
    assert config == {"gas": 0, "hour": 10, "lease_before_list": [], "meter_gas": None}
    with pytest.raises(LedgerError):
        read_config({"hour": ("x", "-1")})
    assert date(2028, 10, 12) < date(2029, 1, 10)
