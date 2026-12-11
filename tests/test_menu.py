import re

from test_bot import OWNER, Chat, chat, recorded  # noqa: F401
from utilities.menu import BY_LABEL, COMMANDS, KEYBOARD
from utilities.sheets import DATA, EXPENSES, SETTINGS


def test_commands_are_valid_for_telegram():
    assert len(COMMANDS) == 10 and len({c for c, _ in COMMANDS}) == 10
    assert all(re.fullmatch(r"[a-z]{1,32}", c) and 1 <= len(t) <= 256 for c, t in COMMANDS)
    assert ("pay", "Оплата от арендаторов") in COMMANDS


def test_every_button_works(recorded):
    for label in BY_LABEL:
        before = len(recorded.api.sent)
        recorded.text(label)
        new = [m[1] for m in recorded.api.sent[before:]]
        assert new and not any("Внутренняя" in m or "Пришли три файла: квитанцию" in m
                               for m in new), label


def test_menu_installed_once(chat):
    for _ in range(2):
        chat.bot.install_menu()
        chat.bot.flush()
    assert chat.api.commands == COMMANDS
    assert [m[2] for m in chat.api.sent] == [KEYBOARD]


def test_menu_survives_telegram_failure(chat):
    chat.api.offline = True
    chat.bot.install_menu()
    chat.api.offline = False
    chat.bot.flush()
    assert chat.api.sent[-1][2] == KEYBOARD


def test_no_menu_before_owner_known(chat):
    chat.start(owner=None)
    chat.bot.install_menu()
    assert not chat.bot.data.get("outbox")


def test_start_and_unknown_text_show_keyboard(chat):
    for word in ("/start", "/menu", "привет"):
        chat.text(word)
        assert chat.api.sent[-1][2] == KEYBOARD


def test_stranger_gets_nothing(chat):
    chat.text("📊 Сводка", sender=OWNER + 1)
    assert not chat.api.sent


def test_summary(recorded):
    recorded.book.sheets[EXPENSES] += [["05.11.2026", 500, "Ремонт", "", "a"],
                                       ["05.10.2026", 900, "Ремонт", "", "b"]]
    recorded.text("📊 Сводка")
    for part in ("за Листопад (Ноябрь): записан", "• Листопад (Ноябрь) 2026: 10432,82",
                 "за Жовтень (Октябрь) 2026: 1432,82", "500 (записей: 1)",
                 "🔔 Дальше: 01.12.2026"):
        assert part in recorded.last, part


def test_summary_empty_and_bad_reminder_setting(chat):
    next(r for r in chat.book.sheets[SETTINGS] if r[0].startswith("Напоминания: час"))[1] = "x"
    chat.text("/summary")
    assert "ещё не записан" in chat.last and "сумм к оплате пока нет" in chat.last
    assert "Напоминания не прочитаны" in chat.last


def test_repeat_message_does_not_write(recorded):
    original = next(m[1] for m in reversed(recorded.api.sent) if m[1].startswith("‼️"))
    before = [list(r) for r in recorded.book.sheets[DATA]]
    recorded.text("📋 Сообщение")
    assert recorded.last == original and recorded.book.sheets[DATA] == before
    assert "💵 Оплата получена" in recorded.buttons()


def test_repeat_message_without_months(chat):
    chat.text("/message")
    assert "пока нет" in chat.last


def test_table_link(chat):
    chat.text("🔗 Таблица")
    assert chat.book.url in chat.last


def test_menu_button_interrupts_input(chat):
    chat.text("🧾 Записать расход")
    chat.text("100")
    chat.press("Прочее")
    chat.text("📊 Сводка")  # не должно стать комментарием
    assert any("Незаконченный ввод отменил" in m[1] for m in chat.api.sent)
    chat.text("просто текст")
    assert not chat.book.sheets[EXPENSES][1:]


def test_menu_during_fix_keeps_draft_usable(chat):
    chat.files()
    chat.press("✏️")
    chat.press("Газ")
    chat.text("5,80")
    chat.text("🔗 Таблица")
    assert "ЧЕРНОВИК" in chat.last and "Газ: 5,8" in chat.last
    chat.press("✅ Записать")
    assert chat.month["amounts"]["gas"] == "5.80"
