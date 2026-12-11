"""Логика бота. С Telegram общается через объект api, поэтому тестируется без сети."""
import base64
import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from . import texts
from .archive import archive
from .calc import KINDS, calculate
from .checks import check
from .menu import BY_LABEL, HELP, Menu
from .models import BillError
from .owner import OwnerFlows, keyboard
from .parsers import parse_file
from .reminders import Reminders
from .sheets import LedgerError
from .telegram import TelegramError

MAX_FILE = 10 * 1024 * 1024


def now_kyiv() -> datetime:
    try:
        return datetime.now(ZoneInfo("Europe/Kyiv")).replace(tzinfo=None)
    except Exception:  # на Windows без tzdata берём время ПК
        return datetime.now()


def today_kyiv() -> date:
    return now_kyiv().date()


def parse_amount(text):
    text = re.sub(r"\s", "", text).replace(",", ".")
    if re.fullmatch(r"\d{1,7}(\.\d{1,2})?", text):
        return Decimal(text)
    return None


CANCEL_ASK = ("Отмена", "ask:cancel")


class Bot(OwnerFlows, Reminders, Menu):
    parse_amount = staticmethod(parse_amount)

    def __init__(self, api, store, owner_id, ledger, today=today_kyiv, now=now_kyiv):
        self.api, self.store, self.owner = api, store, owner_id
        self.ledger, self.today, self.now = ledger, today, now

    @property
    def data(self):
        return self.store.data

    # сообщения сначала встают в очередь: данные сохраняются раньше отправки
    def say(self, text, markup=None, chat=None):
        self.data.setdefault("outbox", []).append(
            {"chat": chat or self.owner, "text": text, "markup": markup})

    def flush(self):
        outbox = self.data.setdefault("outbox", [])
        while outbox:
            m = outbox[0]
            try:
                self.api.send(m["chat"], m["text"], m["markup"])
            except TelegramError as error:
                if error.code not in (400, 403):
                    raise  # нет связи: сообщение останется в очереди
                print(f"Telegram отклонил сообщение: {error}")
            outbox.pop(0)
            self.store.save()

    def new_id(self):
        self.data["counter"] += 1
        return self.data["counter"]

    # ---------- входящие ----------

    def handle(self, update):
        query = update.get("callback_query")
        message = query.get("message") if query else update.get("message")
        if not message:
            return
        sender = (query or message).get("from", {}).get("id")
        private = message.get("chat", {}).get("type") == "private"
        if self.owner is None:  # первичная настройка: только сообщаем ID
            if private and not query:
                self.say(f"Твой Telegram ID: {sender}\nВпиши его в OWNER_ID "
                         "в файле .env и перезапусти бота.", chat=sender)
            return
        if sender != self.owner or not private:
            return  # чужим не отвечаем
        if query:
            self.api.answer(query["id"])
        try:
            self.dispatch(query, message)
        except LedgerError as error:
            self.say(f"⛔ Таблица: {error}\nИсправь и повтори последнее действие "
                     "(кнопку, ввод или отправку файла).")
        finally:
            self.ledger.tidy()

    def dispatch(self, query, message):
        if query:
            self.on_button(query.get("data", ""))
        elif "document" in message:
            self.on_document(message["document"])
        elif "photo" in message:
            self.say("Фото не читаю. Пришли квитанцию файлом (PDF или HTML).")
        else:
            self.on_text(message.get("text", "").strip())

    def on_text(self, text):
        text = BY_LABEL.get(text, text)
        if text == "/cancel":
            self.data.update(pending={}, draft=None, ask=None)
            return self.say("Отменил черновик и незаконченный ввод. Записанные месяцы не тронуты.")
        command = {
            "/pay": self.list_unpaid, "/bills": self.list_bills,
            "/expense": self.start_expense, "/reminders": self.list_reminders,
            "/summary": self.show_summary, "/message": self.repeat_message,
            "/table": self.show_table, "/help": lambda: self.show_menu(HELP),
            "/menu": self.show_menu, "/start": lambda: self.show_menu(HELP),
        }.get(text)
        if command:
            return self.run_command(command)
        ask = self.data["ask"]
        if ask and self.owner_text(ask, text):
            return
        if ask and ask["type"] == "fix":
            return self.enter_fix(ask, text)
        if ask and ask["type"] == "why":
            return self.enter_reason(ask, text)
        if ask and ask["type"] == "amount":
            return self.enter_amount(ask, text)
        if ask and ask["type"] == "date":
            return self.enter_date(ask, text)
        self.show_menu("Пришли три файла: квитанцию ЕРЦ, счёт за свет и счёт за газ.\n"
                       "Остальное в кнопках меню, подсказки в «❓ Помощь».")

    def run_command(self, command):
        """Кнопка меню прерывает незаконченный ввод, чтобы он не съел следующий текст."""
        ask = self.data["ask"]
        self.data["ask"] = None
        editing = ask and ask["type"] in ("fix", "why") and self.data["draft"]
        if ask and not editing:
            self.say("Незаконченный ввод отменил, из него ничего не записано.")
        try:
            command()
        finally:
            if editing:  # у черновика после правки новые кнопки: показываем его снова
                self.show_draft()

    def on_document(self, document):
        if document.get("file_size", 0) > MAX_FILE:
            return self.say("Файл слишком большой для квитанции.")
        try:
            raw = self.api.download(document["file_id"])
        except TelegramError as error:
            if error.code != 400:
                raise
            return self.say("Telegram не отдал этот файл. Пришли его ещё раз.")
        try:
            bill = parse_file(raw)
        except BillError as error:
            return self.say(f"⛔ {error}\nЭтот файл не принят.")
        try:
            archive(self.store.path.parent / "bills", bill, raw)
        except OSError as error:
            print(f"Архив: {error}")
            self.say("⚠️ Не смог сохранить копию квитанции в архив. Оставь у себя оригинал.")
        if self.data["draft"]:  # новые файлы начинают новый расчёт
            self.data.update(draft=None, pending={}, ask=None)
            self.say("Прежний незаписанный черновик отменён, начинаю новый.")
        pending = self.data["pending"]
        replaced = bill.kind in pending
        pending[bill.kind] = base64.b64encode(raw).decode()
        accepted = f"{'Заменил' if replaced else 'Принял'}: {KINDS[bill.kind]} за " \
                   f"{bill.month:02d}.{bill.year}"
        missing = [KINDS[k] for k in KINDS if k not in pending]
        if missing:
            return self.say(f"{accepted}\nЖду: {', '.join(missing)}")
        self.say(accepted)
        self.make_draft()

    def make_draft(self):
        try:
            bills = [parse_file(base64.b64decode(x)) for x in self.data["pending"].values()]
            r = calculate(bills, *self.ledger.settings())
        except BillError as error:
            return self.say(f"⛔ {error}\nПришли нужный файл заново или нажми /cancel.")
        self.data["draft"] = {
            "id": self.new_id(), "bill_month": r.bill_month, "bill_year": r.bill_year,
            "pay_month": r.pay_month, "pay_year": r.pay_year,
            "amounts": {k: str(v) for k, v in r.amounts.items()}, "rent": str(r.rent),
            "debt": str(r.debt), "warnings": r.warnings, "notes": r.notes, "edited": [],
            "readings": r.readings, "fixes": {},
            "pay_until": next((x.pay_until for x in bills if x.pay_until), ""),
            "dues": {texts.NAMES[k]: str(v) for k, v in r.dues.items()}}
        self.data.update(pending={}, ask=None)
        self.run_checks(self.data["draft"])
        self.show_draft()

    def run_checks(self, draft):
        try:
            draft["checks"] = check(
                draft["readings"], self.ledger.history(),
                f"{draft['bill_year']}-{draft['bill_month']:02d}", *self.ledger.thresholds())
        except LedgerError as error:  # деньги посчитаны, но честно говорим про пропуск
            draft["checks"] = []
            self.say(f"⚠️ Проверки по истории не выполнены: {error}")

    def show_draft(self):
        draft = self.data["draft"]
        key = f"{draft['pay_year']}-{draft['pay_month']:02d}"
        try:
            months = self.ledger.months()
        except LedgerError as error:  # черновик покажем, но без напоминаний
            months = {}
            self.say(f"⚠️ Не смог проверить прошлые оплаты: {error}")
        reminders = [f"• {texts.month_name(r['pay_month'])} {r['pay_year']}: "
                     f"{texts.num(texts.left_of(r))}"
                     for k, r in sorted(months.items())
                     if k < key and texts.left_of(r) > 0]
        i = draft["id"]
        self.say(texts.draft_message(draft, reminders), keyboard(
            [("✅ Записать", f"save:{i}"), ("✏️ Исправить", f"fix:{i}")],
            [("📚 Только историю", f"hist:{i}"), ("❌ Отмена", f"drop:{i}")]))

    # ---------- кнопки ----------

    def on_button(self, data):
        action, *args = data.split(":")
        if action in ("save", "over", "fix", "pick", "drop", "back", "hist", "skip"):
            draft = self.data["draft"]
            if not draft or not args or str(draft["id"]) != args[0]:
                return self.say("Эта кнопка от старого черновика, ничего не изменено.")
            if action == "drop":
                self.data.update(draft=None, ask=None)
                return self.say("Черновик отменён, ничего не записано.")
            if action == "hist":
                self.save_history(draft)
                self.data.update(draft=None, ask=None)
                return self.say("📚 Записал только историю: показания, тарифы, пояснения и суммы "
                                "поставщикам (/bills). Расчёт арендаторов и их оплаты не менял.")
            if action == "skip":
                if (self.data["ask"] or {}).get("type") != "why":
                    return self.say("Эта кнопка уже неактуальна.")
                self.data["ask"] = None
                return self.show_draft()
            if action == "back":
                self.data["ask"] = None
                return self.show_draft()
            if action == "fix":
                buttons = [[(texts.NAMES[k], f"pick:{draft['id']}:{k}")] for k in texts.NAMES]
                return self.say("Что исправить?", keyboard(
                    *buttons, [("Назад", f"back:{draft['id']}")]))
            if action == "pick" and len(args) == 2 and args[1] in texts.NAMES:
                self.data["ask"] = {"type": "fix", "service": args[1], "draft": draft["id"]}
                return self.say(f"Новая сумма «{texts.NAMES[args[1]]}», например 252,23",
                                keyboard([("Назад", f"back:{draft['id']}")]))
            if action in ("save", "over"):
                return self.record(draft, overwrite=action == "over")
            return
        if data == "ask:cancel":
            self.data["ask"] = None
            return self.say("Отменил, ничего не записано.")
        if action in ("rdone", "rlater") and len(args) == 1:
            return self.reminder_button(action, args[0])
        if self.owner_button(action, args):
            return
        if action == "pay" and len(args) == 1:
            return self.start_payment(args[0])
        ask = self.data["ask"]
        # кнопки шагов оплаты действуют только для текущего ввода
        if not ask or len(args) != 1 or str(ask.get("id")) != args[0]:
            return self.say("Эта кнопка уже неактуальна, ничего не изменено.")
        if action == "full" and ask["type"] == "choose":
            ask["amount"] = str(texts.left_of(self.month(ask["month"])))
            return self.ask_date(ask)
        if action == "other" and ask["type"] == "choose":
            ask["type"] = "amount"
            return self.say("Введи полученную сумму, например 5000", keyboard([CANCEL_ASK]))
        if action == "today" and ask["type"] == "when":
            return self.add_payment(ask, self.today())
        if action == "date" and ask["type"] == "when":
            ask["type"] = "date"
            return self.say("Введи дату в виде ДД.ММ.ГГГГ", keyboard([CANCEL_ASK]))
        self.say("Эта кнопка уже неактуальна, ничего не изменено.")

    def enter_fix(self, ask, text):
        draft = self.data["draft"]
        amount = parse_amount(text)
        if not draft or draft["id"] != ask["draft"]:
            self.data["ask"] = None
            return self.say("Черновика уже нет.")
        if amount is None:
            return self.say("Не понял сумму. Пример: 252,23")
        fix = draft.setdefault("fixes", {}).setdefault(
            ask["service"], {"from": draft["amounts"][ask["service"]], "reason": ""})
        fix.update(to=str(amount), reason="")
        draft["amounts"][ask["service"]] = str(amount)
        if ask["service"] not in draft["edited"]:
            draft["edited"].append(ask["service"])
        draft["id"] = self.new_id()  # старые кнопки «Записать» перестают действовать
        self.data["ask"] = {"type": "why", "service": ask["service"], "draft": draft["id"]}
        self.say("Почему изменил сумму? Напиши коротко или нажми «Пропустить».",
                 keyboard([("Пропустить", f"skip:{draft['id']}")]))

    def enter_reason(self, ask, text):
        draft = self.data["draft"]
        if not draft or draft["id"] != ask["draft"]:
            self.data["ask"] = None
            return self.say("Черновика уже нет.")
        if not text:
            return self.say("Напиши причину текстом или нажми «Пропустить».")
        draft["fixes"][ask["service"]]["reason"] = text[:500]
        self.data["ask"] = None
        self.show_draft()

    def save_history(self, draft):
        notes = [("Проверить", w) for w in draft["warnings"]]
        notes += [("К сведению", n) for n in draft["notes"]]
        notes += [("Проверка", c) for c in draft.get("checks", [])]
        for service, fix in draft.get("fixes", {}).items():
            reason = f". Причина: {fix['reason']}" if fix["reason"] else ""
            notes.append(("Исправлено вручную", f"{texts.NAMES[service]}: "
                          f"{texts.num(fix['from'])} → {texts.num(fix['to'])}{reason}"))
        key = f"{draft['bill_year']}-{draft['bill_month']:02d}"
        different = self.ledger.save_history(key, draft.get("readings", []), notes)
        if different:
            self.say("⚠️ В листе «Показания и тарифы» за этот месяц уже другие значения: "
                     f"{', '.join(different)}. Старые строки не менял, проверь их.")
        if draft.get("pay_until"):
            self.data.setdefault("due_dates", {})[key] = draft["pay_until"]
        changed = self.ledger.save_dues(key, draft.get("dues", {}))
        if changed:
            self.say("⚠️ В листе «Поставщикам» за этот месяц уже другие суммы: "
                     f"{', '.join(changed)}. Старые не менял, проверь их.")

    def month(self, key):
        record = self.ledger.months().get(key)
        if not record:
            raise LedgerError(f"месяца {key} больше нет в таблице. Нажми /cancel")
        return record

    def record(self, draft, overwrite):
        key = f"{draft['pay_year']}-{draft['pay_month']:02d}"
        old = self.ledger.months().get(key)
        if old and not overwrite:
            return self.say(
                f"{texts.month_name(draft['pay_month'])} уже записан: итого "
                f"{texts.num(texts.total_of(old))}. Перезаписать? Платежи сохранятся.",
                keyboard([("Перезаписать", f"over:{draft['id']}")],
                         [("Отмена", f"drop:{draft['id']}")]))
        record = {k: v for k, v in draft.items()
                  if k not in ("id", "readings", "fixes", "checks", "dues", "pay_until")}
        record["payments"] = old["payments"] if old else []
        if texts.left_of(record) < 0:
            return self.say(f"Уже оплачено {texts.num(texts.paid_of(record))}, это больше нового "
                            "итога. Не записал: проверь суммы.")
        self.save_history(draft)  # повтор после сбоя не создаст дублей
        self.ledger.save_month(key, record)
        self.data.update(draft=None, ask=None)
        self.say("Записал в таблицу. Сообщение для арендаторов (долгое нажатие → «Копировать»):")
        markup = keyboard([("💵 Оплата получена", f"pay:{key}")]) \
            if texts.left_of(record) > 0 else None
        self.say(texts.tenant_message(record), markup)

    # ---------- оплаты ----------

    def list_unpaid(self):
        rows = [[(f"{texts.month_name(r['pay_month'])} {r['pay_year']}: "
                  f"{texts.num(texts.left_of(r))}", f"pay:{key}")]
                for key, r in sorted(self.ledger.months().items()) if texts.left_of(r) > 0]
        if not rows:
            return self.say("Неоплаченных месяцев нет.")
        self.say("За какой месяц оплата?", keyboard(*rows))

    def start_payment(self, key):
        record = self.ledger.months().get(key)
        if not record or texts.left_of(record) <= 0:
            return self.say("Этот месяц уже оплачен полностью или не найден.")
        i = self.new_id()
        self.data["ask"] = {"type": "choose", "month": key, "id": i}
        label = "Весь остаток" if record["payments"] else "Вся сумма"
        self.say(f"{texts.month_name(record['pay_month'])}: сколько получено?", keyboard(
            [(f"{label}: {texts.num(texts.left_of(record))}", f"full:{i}")],
            [("Другая сумма", f"other:{i}")], [CANCEL_ASK]))

    def enter_amount(self, ask, text):
        amount = parse_amount(text)
        if amount is None or amount <= 0:
            return self.say("Не понял сумму. Пример: 5000")
        left = texts.left_of(self.month(ask["month"]))
        if amount > left:
            return self.say(f"Это больше остатка {texts.num(left)}. Переплату пока не записываю, "
                            "введи сумму не больше остатка.", keyboard([CANCEL_ASK]))
        ask["amount"] = str(amount)
        self.ask_date(ask)

    def ask_date(self, ask):
        ask["type"], ask["id"] = "when", self.new_id()
        # метка платежа: повтор после сбоя связи не создаст вторую строку
        ask["payment_id"] = uuid.uuid4().hex[:12]
        self.say(f"Сумма {texts.num(ask['amount'])}. Когда получена?", keyboard(
            [("Сегодня", f"today:{ask['id']}"), ("Другая дата", f"date:{ask['id']}")],
            [CANCEL_ASK]))

    def enter_date(self, ask, text):
        try:
            day = datetime.strptime(text, "%d.%m.%Y").date()
        except ValueError:
            return self.say("Не понял дату. Пример: 13.11.2026")
        if day > self.today():
            return self.say("Эта дата ещё не наступила. Введи другую.")
        self.add_payment(ask, day)

    def add_payment(self, ask, day):
        key, amount = ask["month"], Decimal(ask["amount"])
        record = self.month(key)
        done = next((p for p in record["payments"] if p["id"] == ask["payment_id"]), None)
        if done:  # строка уже дошла до таблицы, хотя ответ тогда потерялся
            amount, shown = Decimal(done["amount"]), done["date"]
        else:
            if amount > texts.left_of(record):
                self.data["ask"] = None
                return self.say("Остаток изменился, платёж не записан. Начни заново: /pay")
            shown = day.strftime("%d.%m.%Y")
            payment = {"date": shown, "amount": str(amount), "id": ask["payment_id"]}
            self.ledger.add_payment(key, payment)
            record["payments"].append(payment)
        self.data["ask"] = None
        self.say(f"Записал платёж от {shown}. Сообщение для арендаторов:")
        markup = keyboard([("💵 Оплата получена", f"pay:{key}")]) \
            if texts.left_of(record) > 0 else None
        self.say(texts.payment_message(record, amount), markup)
