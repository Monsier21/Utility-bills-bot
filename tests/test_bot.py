from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

import main
from utilities.bot import Bot
from utilities.setup import prepare
from utilities.sheets import DATA, HEADS, HISTORY, PAYMENTS, SETTINGS, Ledger, LedgerError
from utilities.store import Store
from utilities.telegram import TelegramError

SAMPLES = Path(__file__).parent / "fixtures"
OWNER = 111


class FakeApi:
    def __init__(self):
        self.sent, self.queue, self.offline, self.n = [], [], False, 0

    def send(self, chat, text, markup=None):
        if self.offline:
            raise TelegramError("нет связи")
        self.sent.append((chat, text, markup))

    def answer(self, query_id):
        pass

    def set_commands(self, commands):
        if self.offline:
            raise TelegramError("нет связи")
        self.commands = commands

    def download(self, file_id):
        return (SAMPLES / file_id).read_bytes()

    def updates(self, offset):
        return [u for u in self.queue if u["update_id"] >= offset]


class FakeBook:
    url = "https://docs.google.com/spreadsheets/d/test"

    def __init__(self):
        self.sheets, self.fail, self.lose_reply = {}, False, False

    def titles(self):
        return list(self.sheets)

    def create(self, title, columns):
        self.sheets[title] = []

    def prepare_locale(self):
        pass

    def style(self, *args):
        pass

    def design(self, titles):
        self.designed = list(titles)

    def tidy(self):
        pass

    def order_tabs(self, order, last):
        self.tab_order = order

    def design_analytics(self, title):
        self.analytics_designed = title

    def write_rows(self, title, row, column, rows, formula=False):
        lose, self.lose_reply = self.lose_reply, False
        for offset, values in enumerate(rows):
            self.write(title, row + offset, column, values, formula)
        if lose:
            raise LedgerError("ответ потерян")

    def read(self, title):
        if self.fail:
            raise LedgerError("нет связи")
        return [list(r) for r in self.sheets[title]]

    def write(self, title, row, column, values, formula=False):
        if self.fail:
            raise LedgerError("нет связи")
        rows = self.sheets[title]
        while len(rows) < row:
            rows.append([])
        start = ord(column) - ord("A")
        target = rows[row - 1]
        target.extend([""] * (start + len(values) - len(target)))
        target[start:start + len(values)] = values
        if self.lose_reply:  # записано, но ответ не дошёл
            self.lose_reply = False
            raise LedgerError("ответ потерян")


class Chat:
    def __init__(self, path, owner=OWNER):
        self.api, self.path = FakeApi(), path
        self.book = FakeBook()
        prepare(self.book)
        self.start(owner)

    def start(self, owner=OWNER):  # также имитирует перезапуск
        self.bot = Bot(self.api, Store(self.path), owner, Ledger(self.book),
                       today=lambda: date(2026, 11, 30),
                       now=lambda: datetime(2026, 11, 30, 12, 0))  # часы тестов не зависят от даты запуска

    def push(self, sender=OWNER, button=None, **content):
        self.api.n += 1
        msg = {"chat": {"type": "private"}, "from": {"id": sender}, **content}
        update = {"update_id": self.api.n}
        if button:
            update["callback_query"] = {"id": "q", "from": {"id": sender},
                                        "message": msg, "data": button}
        else:
            update["message"] = msg
        self.api.queue.append(update)
        main.step(self.bot, self.api)

    def text(self, value, **kw):
        self.push(text=value, **kw)

    def file(self, name, **kw):
        self.push(document={"file_id": name, "file_size": 100}, **kw)

    def files(self):
        for name in ("erc.pdf", "power.pdf", "gas.html"):
            self.file(name)

    @property
    def last(self):
        return self.api.sent[-1][1]

    def buttons(self):
        for _, _, markup in reversed(self.api.sent):
            if markup:
                return {b["text"]: b["callback_data"]
                        for row in markup["inline_keyboard"] for b in row}

    def press(self, label):
        data = next(v for k, v in self.buttons().items() if k.startswith(label))
        self.push(button=data)
        return data

    @property
    def month(self):
        return self.months["2026-11"]

    @property
    def months(self):
        return self.bot.ledger.months()


@pytest.fixture
def chat(tmp_path):
    return Chat(tmp_path / "state.json")


@pytest.fixture
def recorded(chat):
    chat.files()
    chat.press("✅ Записать")
    return chat


def test_full_flow_message_format(recorded):
    assert recorded.last == "\n".join([
        "‼️ Листопад (Ноябрь)", "11.2026", "-" * 30, "Тепло | 0 грн",
        "Обслуж. тепло | 46,28 грн", "Вода | 252,23 грн", "Свет | 756 грн",
        "Жилсервис | 311,17 грн", "Домофон | 65 грн", "Газ | 2,14 грн",
        "Всего коммуналка за Жовтень (Октябрь) | 1432,82 грн",
        "Аренда за Листопад (Ноябрь) | 9000 грн", "Итого | 10432,82 грн"])


def test_pay_full(recorded):
    recorded.press("💵")
    recorded.press("Вся сумма")
    recorded.press("Сегодня")
    assert recorded.last == "\n".join([
        "✅ Получил оплату 10432,82 за Листопад (Ноябрь)",
        "- Коммуналка 1432,82 за Жовтень (Октябрь)",
        "- Аренда 9000 за Листопад (Ноябрь)"])


def test_pay_in_parts_with_bad_input(recorded):
    recorded.press("💵")
    recorded.press("Другая сумма")
    for bad in ("abc", "0", "-5", "999999"):
        recorded.text(bad)
        assert recorded.month["payments"] == []
    recorded.text("5 000")
    recorded.press("Другая дата")
    for bad in ("31.02.2026", "01.12.2026", "вчера"):
        recorded.text(bad)
        assert recorded.month["payments"] == []
    recorded.text("13.11.2026")
    assert "частичную оплату 5000 " in recorded.last and "Остаток 5432,82" in recorded.last
    recorded.press("💵")
    recorded.press("Весь остаток")
    recorded.press("Сегодня")
    assert "Получил оплату 5432,82" in recorded.last
    assert "Оплачено полностью 10432,82" in recorded.last
    assert [p["date"] for p in recorded.month["payments"]] == ["13.11.2026", "30.11.2026"]


def test_double_tap_does_not_pay_twice(recorded):
    recorded.press("💵")
    recorded.press("Другая сумма")
    recorded.text("100")
    data = recorded.press("Сегодня")
    recorded.push(button=data)
    assert len(recorded.month["payments"]) == 1


def test_fix_and_stale_button(chat):
    chat.files()
    old = chat.buttons()["✅ Записать"]
    chat.press("✏️")
    chat.press("Газ")
    chat.text("5,8")
    chat.press("Пропустить")
    chat.push(button=old)
    assert chat.months == {}
    chat.press("✅ Записать")
    assert "Газ | 5,8 грн" in chat.last and "Итого | 10436,48 грн" in chat.last


def test_cancel_writes_nothing(chat):
    chat.files()
    chat.press("❌")
    assert chat.months == {}


def test_overwrite_needs_confirmation_and_keeps_payments(recorded):
    recorded.press("💵")
    recorded.press("Другая сумма")
    recorded.text("100")
    recorded.press("Сегодня")
    recorded.files()
    recorded.press("✅ Записать")
    assert "уже записан" in recorded.last and len(recorded.book.sheets[HISTORY]) == 1
    recorded.press("Перезаписать")
    assert len(recorded.month["payments"]) == 1 and len(recorded.book.sheets[HISTORY]) == 2


def test_reminder_only_in_owner_draft(recorded):
    import base64
    recorded.files()
    draft = recorded.bot.data["draft"]
    draft["pay_month"] = 12
    recorded.bot.show_draft()
    recorded.bot.flush()
    assert "не доплатили" in recorded.last and "10432,82" in recorded.last
    recorded.press("✅ Записать")
    assert "не доплатили" not in recorded.last and "Остаток" not in recorded.last


def test_stranger_is_ignored(chat):
    chat.file("erc.pdf", sender=999)
    chat.text("/pay", sender=999)
    assert chat.api.sent == [] and chat.bot.data["pending"] == {}


def test_setup_mode_only_tells_id(tmp_path):
    chat = Chat(tmp_path / "s.json", owner=None)
    chat.file("erc.pdf", sender=555)
    assert chat.api.sent[0][0] == 555 and "555" in chat.last
    assert chat.bot.data["pending"] == {}


def test_files_survive_restart(chat):
    chat.file("erc.pdf")
    chat.file("power.pdf")
    chat.start()
    chat.file("gas.html")
    assert "ЧЕРНОВИК" in chat.last


def test_connection_lost_after_payment(recorded):
    recorded.press("💵")
    recorded.press("Вся сумма")
    data = recorded.buttons()["Сегодня"]
    recorded.api.offline = True
    with pytest.raises(TelegramError):
        recorded.push(button=data)
    recorded.api.offline = False
    recorded.start()
    main.step(recorded.bot, recorded.api)
    assert len(recorded.month["payments"]) == 1
    assert "✅ Получил оплату" in recorded.last


def pay_full_button(chat):
    chat.press("💵")
    chat.press("Вся сумма")
    return chat.buttons()["Сегодня"]


def test_sheet_down_then_retry(recorded):
    button = pay_full_button(recorded)
    recorded.book.fail = True
    recorded.push(button=button)
    assert "Таблица" in recorded.last
    recorded.book.fail = False
    recorded.push(button=button)
    assert len(recorded.month["payments"]) == 1


@pytest.mark.parametrize("amount_typed", [None, "100"])
def test_lost_reply_does_not_duplicate_payment(recorded, amount_typed):
    if amount_typed:
        recorded.press("💵")
        recorded.press("Другая сумма")
        recorded.text(amount_typed)
        button = recorded.buttons()["Сегодня"]
    else:
        button = pay_full_button(recorded)
    recorded.book.lose_reply = True
    recorded.push(button=button)
    recorded.push(button=button)
    assert len(recorded.month["payments"]) == 1
    assert "✅ Получил" in recorded.last


def test_manual_edit_is_respected(recorded):
    recorded.book.sheets[DATA][1][8] = "5,8"  # газ исправлен руками
    recorded.press("💵")
    assert "10436,48" in recorded.buttons().__str__()


def test_manually_cleared_payment_is_respected(recorded):
    recorded.push(button=pay_full_button(recorded))
    recorded.book.sheets[PAYMENTS][1] = ["", "", "", ""]
    recorded.text("/pay")
    assert "10432,82" in str(recorded.buttons())


@pytest.mark.parametrize("sheet,row,col,value", [
    (DATA, 1, 8, "пять"), (DATA, 1, 8, ""), (DATA, 1, 0, 11.202), (DATA, 0, 2, "Отопление")])
def test_bad_cell_stops_with_message(recorded, sheet, row, col, value):
    recorded.book.sheets[sheet][row][col] = value
    recorded.text("/pay")
    assert "⛔ Таблица" in recorded.last


def test_settings_come_from_sheet(chat):
    chat.book.sheets[SETTINGS][1][1] = 9500
    chat.files()
    assert "Аренда: 9500" in chat.last


def test_setup_is_repeatable_and_keeps_data(recorded):
    before = {k: [list(r) for r in v] for k, v in recorded.book.sheets.items()}
    prepare(recorded.book)
    assert recorded.book.sheets == before


def test_setup_refuses_occupied_sheet():
    book = FakeBook()
    book.sheets = {SETTINGS: [["мои данные"]]}
    with pytest.raises(LedgerError):
        prepare(book)
    assert book.sheets == {SETTINGS: [["мои данные"]]}


def test_trial_data_goes_to_backup(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"offset": 7, "counter": 9, "months": {"x": 1}, "pending": {}, '
                    '"draft": null, "ask": null}', encoding="utf-8")
    store = Store(path)
    backup = store.retire_trial()
    assert '"x": 1' in backup.read_text(encoding="utf-8")
    assert "months" not in store.data and (store.data["offset"], store.data["counter"]) == (7, 9)
    assert Store(path).retire_trial() is None
