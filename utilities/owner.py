"""Учёт только для владельца: оплаты поставщикам и расходы. Деньги бот никуда не переводит."""
import uuid
from datetime import datetime
from decimal import Decimal

from . import texts

CATEGORIES = ["Ремонт", "Техника и мебель", "Счётчики и поверка", "Налоги", "Прочее"]
CANCEL = ("Отмена", "ask:cancel")
BUTTONS = {"bfull": "b_choose", "bother": "b_choose", "btoday": "b_when", "bdate": "b_when",
           "xcat": "x_category", "xskip": "x_comment", "xtoday": "x_when", "xdate": "x_when"}


def keyboard(*rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def bill_title(key):
    return f"{texts.month_name(int(key[5:]))} {key[:4]}"


def service_key(name):
    return next((k for k, title in texts.NAMES.items() if title == name), None)


def due_left(item) -> Decimal:
    return item["due"] - sum((p["amount"] for p in item["payments"]), Decimal(0))


class OwnerFlows:
    """Часть бота. Нужны say, data, new_id, ledger, today, parse_amount."""

    # ---------- поставщики ----------

    def unpaid_dues(self, bill_key=None):
        """{месяц квитанции: [(услуга, остаток)]} в порядке услуг в платёжке."""
        order = list(texts.NAMES.values())
        result = {}
        for (key, name), item in sorted(
                self.ledger.dues().items(),
                key=lambda x: (x[0][0], order.index(x[0][1]) if x[0][1] in order else 99)):
            if due_left(item) > 0 and bill_key in (None, key):
                result.setdefault(key, []).append((name, due_left(item)))
        return result

    def list_bills(self):
        self.data["ask"] = None
        unpaid = self.unpaid_dues()
        if not unpaid:
            if not self.ledger.dues():
                return self.say("Сумм к оплате поставщикам пока нет. Они появляются после "
                                "«✅ Записать» или «📚 Только историю».")
            return self.say("🎉 Поставщикам всё оплачено.")
        names = [name for items in unpaid.values() for name, _ in items]
        if len(names) != len(set(names)):
            self.say("⚠️ Одна услуга не оплачена за несколько месяцев. Новая квитанция может уже "
                     "включать старый долг. Сверься с ней, чтобы не заплатить дважды.")
        for key, items in unpaid.items():
            rows = [[(f"{name}: {texts.num(left)}", f"bpay:{key}:{service_key(name)}")]
                    for name, left in items if service_key(name)]
            total = sum((left for _, left in items), Decimal(0))
            rows.append([(f"✅ Оплатил всё: {texts.num(total)}", f"ball:{key}")])
            lines = [f"Поставщикам по квитанциям за {bill_title(key)}:",
                     *[f"• {name}: {texts.num(left)}" for name, left in items],
                     f"Всего: {texts.num(total)}", "", "Нажми, что уже оплатил."]
            self.say("\n".join(lines), keyboard(*rows))

    def start_due(self, key, service):
        name = texts.NAMES.get(service)
        left = dict(self.unpaid_dues(key).get(key, [])).get(name)
        if left is None:
            return self.say("Это уже оплачено или не найдено. Список: /bills")
        i = self.new_id()
        self.data["ask"] = {"type": "b_choose", "bill": key, "name": name, "id": i}
        self.say(f"{name} за {bill_title(key)}: сколько оплатил?", keyboard(
            [(f"Вся сумма: {texts.num(left)}", f"bfull:{i}")],
            [("Другая сумма", f"bother:{i}")], [CANCEL]))

    def start_all(self, key):
        items = self.unpaid_dues(key).get(key)
        if not items:
            return self.say("За этот месяц всё уже оплачено. Список: /bills")
        self.ask_paid_date({"bill": key, "items": [[n, str(left)] for n, left in items]})

    def ask_paid_date(self, ask):
        ask.update(type="b_when", id=self.new_id(), batch=uuid.uuid4().hex[:12])
        self.data["ask"] = ask
        lines = [f"• {name}: {texts.num(value)}" for name, value in ask["items"]]
        self.say("\n".join([f"Оплата за {bill_title(ask['bill'])}:", *lines, "", "Когда оплатил?"]),
                 keyboard([("Сегодня", f"btoday:{ask['id']}"),
                           ("Другая дата", f"bdate:{ask['id']}")], [CANCEL]))

    def save_due_payment(self, ask, day):
        shown = day.strftime("%d.%m.%Y")
        done = self.ledger.due_payment_date(ask["batch"])
        if done:  # строки уже в таблице, хотя ответ тогда потерялся
            shown = done
        else:
            current = dict(self.unpaid_dues(ask["bill"]).get(ask["bill"], []))
            if any(name not in current for name, _ in ask["items"]):
                self.data["ask"] = None
                return self.say("Список изменился, ничего не записано. Начни заново: /bills")
            self.ledger.add_due_payments(ask["bill"], shown, ask["items"], ask["batch"])
        self.data["ask"] = None
        total = sum((Decimal(v) for _, v in ask["items"]), Decimal(0))
        left = sum((v for _, v in self.unpaid_dues(ask["bill"]).get(ask["bill"], [])), Decimal(0))
        tail = f"Осталось оплатить: {texts.num(left)} (/bills)" if left else \
            f"За {bill_title(ask['bill'])} поставщикам всё оплачено."
        self.say(f"✅ Записал оплату поставщикам {texts.num(total)} от {shown}.\n{tail}")

    # ---------- расходы ----------

    def start_expense(self):
        self.data["ask"] = {"type": "x_amount", "id": self.new_id()}
        self.say("Новый расход. Какая сумма, грн? Например 1250", keyboard([CANCEL]))

    def ask_comment(self, ask):
        ask.update(type="x_comment", id=self.new_id())
        self.say("Комментарий: что именно? Напиши или нажми «Пропустить».",
                 keyboard([("Пропустить", f"xskip:{ask['id']}")], [CANCEL]))

    def ask_expense_date(self, ask, comment):
        ask.update(type="x_when", comment=comment[:500], id=self.new_id(),
                   expense_id=uuid.uuid4().hex[:12])
        self.say("Когда был расход?", keyboard(
            [("Сегодня", f"xtoday:{ask['id']}"), ("Другая дата", f"xdate:{ask['id']}")], [CANCEL]))

    def save_expense(self, ask, day):
        shown = self.ledger.add_expense(day.strftime("%d.%m.%Y"), ask["amount"],
                                        ask["category"], ask["comment"], ask["expense_id"])
        self.data["ask"] = None
        comment = f"\n{ask['comment']}" if ask["comment"] else ""
        self.say(f"🧾 Записал расход: {texts.num(ask['amount'])} грн, {ask['category']}, "
                 f"{shown}{comment}")

    # ---------- общий ввод ----------

    def owner_button(self, action, args):
        """True, если это кнопка учёта владельца."""
        if action == "bpay" and len(args) == 2:
            self.start_due(*args)
            return True
        if action == "ball" and len(args) == 1:
            self.start_all(args[0])
            return True
        if action not in BUTTONS:
            return False
        ask = self.data["ask"]
        if not ask or not args or str(ask.get("id")) != args[0] or ask["type"] != BUTTONS[action]:
            self.say("Эта кнопка уже неактуальна, ничего не изменено.")
        elif action == "bfull":
            left = dict(self.unpaid_dues(ask["bill"]).get(ask["bill"], [])).get(ask["name"])
            if left is None:
                self.data["ask"] = None
                self.say("Это уже оплачено. Список: /bills")
            else:
                self.ask_paid_date({"bill": ask["bill"], "items": [[ask["name"], str(left)]]})
        elif action == "bother":
            ask["type"] = "b_amount"
            self.say("Введи оплаченную сумму, например 5,80", keyboard([CANCEL]))
        elif action == "btoday":
            self.save_due_payment(ask, self.today())
        elif action == "bdate":
            ask["type"] = "b_date"
            self.say("Введи дату оплаты в виде ДД.ММ.ГГГГ", keyboard([CANCEL]))
        elif action == "xcat" and len(args) == 2 and args[1] in map(str, range(len(CATEGORIES))):
            ask["category"] = CATEGORIES[int(args[1])]
            self.ask_comment(ask)
        elif action == "xskip":
            self.ask_expense_date(ask, "")
        elif action == "xtoday":
            self.save_expense(ask, self.today())
        elif action == "xdate":
            ask["type"] = "x_date"
            self.say("Введи дату расхода в виде ДД.ММ.ГГГГ", keyboard([CANCEL]))
        return True

    def owner_text(self, ask, text):
        """True, если бот ждал ввода для учёта владельца."""
        kind = ask["type"]
        if kind in ("b_amount", "x_amount"):
            value = self.parse_amount(text)
            if value is None or value <= 0:
                self.say("Не понял сумму. Пример: 1250 или 5,80", keyboard([CANCEL]))
            elif kind == "b_amount":  # переплата поставщику допустима
                self.ask_paid_date({"bill": ask["bill"], "items": [[ask["name"], str(value)]]})
            else:
                ask.update(type="x_category", amount=str(value), id=self.new_id())
                self.say("Категория?", keyboard(
                    *[[(name, f"xcat:{ask['id']}:{n}")] for n, name in enumerate(CATEGORIES)],
                    [CANCEL]))
        elif kind == "x_comment":
            if not text:
                self.say("Напиши комментарий текстом или нажми «Пропустить».")
            else:
                self.ask_expense_date(ask, text)
        elif kind in ("b_date", "x_date"):
            try:
                day = datetime.strptime(text, "%d.%m.%Y").date()
            except ValueError:
                self.say("Не понял дату. Пример: 13.11.2026", keyboard([CANCEL]))
                return True
            if day > self.today():
                self.say("Эта дата ещё не наступила. Введи другую.", keyboard([CANCEL]))
            else:
                (self.save_due_payment if kind == "b_date" else self.save_expense)(ask, day)
        else:
            return False
        return True
