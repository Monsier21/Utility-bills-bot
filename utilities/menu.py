"""Меню бота: постоянные кнопки, список команд, сводка и справка."""
from decimal import Decimal

from . import texts
from .owner import bill_title, due_left, keyboard
from .sheets import LedgerError
from .telegram import TelegramError

MENU_VERSION = 2  # увеличить, если меняются кнопки: бот пришлёт новое меню один раз
BUTTONS = [
    [("💵 Оплата аренды", "/pay"), ("🏦 Оплата поставщикам", "/bills")],
    [("🧾 Записать расход", "/expense"), ("🔔 Напоминания", "/reminders")],
    [("📊 Сводка", "/summary"), ("📋 Сообщение", "/message")],
    [("🔗 Таблица", "/table"), ("❓ Помощь", "/help")],
]
BY_LABEL = {label: command for row in BUTTONS for label, command in row}
# в списке команд места больше, чем на кнопке
DESCRIPTIONS = {"/pay": "Оплата от арендаторов", "/message": "Сообщение арендаторам"}
COMMANDS = [(command.lstrip("/"), DESCRIPTIONS.get(command, label.split(" ", 1)[1]))
            for label, command in BY_LABEL.items()]
COMMANDS += [("cancel", "Отменить черновик или ввод"), ("menu", "Показать кнопки меню")]
KEYBOARD = {"keyboard": [[{"text": label} for label, _ in row] for row in BUTTONS],
            "resize_keyboard": True, "is_persistent": True}

HELP = """Что делать каждый месяц (напоминания придут сами):
1. Передать показания газа и света, позже воды.
2. Когда придут квитанции: отправь сюда три файла (ЕРЦ, свет, газ) → проверь черновик → «✅ Записать» → перешли сообщение арендаторам.
   «📚 Только историю» сохраняет показания и суммы поставщикам без расчёта арендаторам.
3. Пришли деньги: «💵 Оплата аренды».
4. Оплатил услуги: «🏦 Оплата поставщикам».

Ещё:
🧾 расход по квартире
📊 что не оплачено и что дальше
📋 повторить сообщение арендаторам
🔔 ближайшие напоминания
🔗 открыть таблицу
/cancel отменяет черновик или ввод.

Напоминания приходят, пока включён ПК. Даты меняются в листе «Настройки»."""


class Menu:
    """Часть бота. Нужны say, data, store, ledger, today."""

    def install_menu(self):
        """При запуске: список команд и, после обновления, кнопки внизу чата."""
        if self.owner is None:
            return
        try:
            self.api.set_commands(COMMANDS)
        except TelegramError as error:  # без списка команд бот всё равно работает
            print(f"Список команд не обновлён: {error}")
        if self.data.get("menu_version") != MENU_VERSION:
            self.show_menu("Обновил меню: кнопки внизу чата. Квитанции, как и раньше, "
                           "просто отправляй файлами.")
            self.data["menu_version"] = MENU_VERSION
            self.store.save()

    def show_menu(self, text="Меню внизу чата. Квитанции отправляй файлами."):
        self.say(text, KEYBOARD)

    def show_summary(self):
        today = self.today()
        key = f"{today.year}-{today.month:02d}"
        months = self.ledger.months()
        lines = [f"📊 Сводка на {today:%d.%m.%Y}", "",
                 f"Расчёт за {texts.month_name(today.month)}: "
                 + ("записан" if key in months else "ещё не записан"), "", "💵 Арендаторы:"]
        owed = [f"• {texts.month_name(r['pay_month'])} {r['pay_year']}: "
                f"{texts.num(texts.left_of(r))}"
                for _, r in sorted(months.items()) if texts.left_of(r) > 0]
        lines += owed or ["• долгов по записанным месяцам нет"]
        dues = self.ledger.dues()
        unpaid = {}
        for (bill, _), item in dues.items():
            if due_left(item) > 0:
                unpaid[bill] = unpaid.get(bill, Decimal(0)) + due_left(item)
        lines += ["", "🏦 Не оплачено поставщикам:" if unpaid else "🏦 Поставщики:"]
        lines += [f"• за {bill_title(k)}: {texts.num(v)}" for k, v in sorted(unpaid.items())] \
            or ["• всё оплачено" if dues else "• сумм к оплате пока нет"]
        spent = [value for day, value in self.ledger.expenses()
                 if (day.year, day.month) == (today.year, today.month)]
        lines += ["", f"🧾 Расходы за {texts.month_name(today.month)}: "
                  f"{texts.num(sum(spent, Decimal(0)))} (записей: {len(spent)})", ""]
        try:  # ошибка в датах напоминаний не должна прятать деньги
            upcoming = self.upcoming_reminders()[1]
            lines.append(f"🔔 Дальше: {upcoming[0][0]:%d.%m.%Y}, {upcoming[0][1]}"
                         if upcoming else "🔔 Ближайших напоминаний нет")
        except LedgerError as error:
            lines.append(f"🔔 Напоминания не прочитаны: {error}")
        self.say("\n".join(lines))

    def repeat_message(self):
        months = self.ledger.months()
        if not months:
            return self.say("Записанных месяцев пока нет.")
        key = max(months)
        record = months[key]
        self.say("Сообщение за последний записанный месяц, по данным таблицы "
                 "(долгое нажатие → «Копировать»):")
        markup = keyboard([("💵 Оплата получена", f"pay:{key}")]) \
            if texts.left_of(record) > 0 else None
        self.say(texts.tenant_message(record), markup)

    def show_table(self):
        self.ledger.changed = True  # перед открытием обновим «Аналитику»
        self.say(f"🔗 Таблица:\n{self.ledger.url()}")
