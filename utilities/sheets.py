"""Google-таблица: главный источник записанных месяцев и платежей.
Бот только добавляет и обновляет строки, ничего не удаляет. Непонятная ячейка -> LedgerError."""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from .texts import NAMES

DATA, PAYMENTS, SETTINGS, HISTORY = "Данные", "Оплаты", "Настройки", "История"
READINGS, NOTES = "Показания и тарифы", "Пояснения"
READ_HEAD = ["Месяц квитанции", "Услуга", "Начальные показания", "Конечные показания",
             "Объём", "Единица", "Тариф", "Начислено", "Перерасчёт", "Пеня"]
# порядок полей соответствует колонкам C..J
READ_FIELDS = ["start", "end", "volume", "unit", "tariff", "accrued", "recalc", "penalty"]
NOTE_HEAD = ["Месяц квитанции", "Тип", "Текст"]
DUES, DUE_PAYS = "Поставщикам", "Платежи поставщикам"
EXPENSES, LEASE = "Расходы", "Договор аренды"
DUE_HEAD = ["Месяц квитанции", "Услуга", "К оплате", "Оплачено", "Остаток", "Даты оплат"]
DUE_PAY_HEAD = ["Месяц квитанции", "Услуга", "Дата", "Сумма", "ID (не менять)"]
EXPENSE_HEAD = ["Дата", "Сумма", "Категория", "Комментарий", "ID (не менять)"]
DUES_FROM = "2026-10"  # оплаты поставщикам ведём с октябрьских квитанций
# заполняет владелец вручную; пустые значения допустимы
LEASE_ROWS = [[name, ""] for name in (
    "Начало договора", "Конец договора", "Залог, грн", "День оплаты аренды (число месяца)",
    "Свет при заселении, кВт·ч", "Вода при заселении, м³", "Газ при заселении, м³",
    "Комментарий")]
DATA_HEAD = ["Месяц", "Квитанции за", *NAMES.values(), "Коммуналка", "Аренда", "Итого",
             "Оплачено", "Остаток", "Даты оплат", "Долг по квитанциям"]
PAY_HEAD = ["Месяц", "Дата", "Сумма", "ID (не менять)"]
SET_HEAD = ["Параметр", "Значение"]
HEADS = {DATA: DATA_HEAD, PAYMENTS: PAY_HEAD, SETTINGS: SET_HEAD,
         HISTORY: ["Заменено", *DATA_HEAD], READINGS: READ_HEAD, NOTES: NOTE_HEAD,
         DUES: DUE_HEAD, DUE_PAYS: DUE_PAY_HEAD, EXPENSES: EXPENSE_HEAD, LEASE: SET_HEAD}
GROWTH, MIN_EXTRA = "Предупреждать о росте расхода от, %", "и если доплата от, грн"
# ключ: (название строки в «Настройки», значение по умолчанию); пусто или 0 = выключено
REMINDER_SETTINGS = {
    "hour": ("Напоминания: час отправки", 10),
    "gas": ("Напоминание: газ, день месяца", 1),
    "gas_repeat": ("Напоминание: газ, повтор в день", 4),
    "power": ("Напоминание: свет, день месяца", 1),
    "water": ("Напоминание: вода, день месяца", 26),
    "upload": ("Напоминание: загрузить квитанции, день", 13),
    "tenants": ("Напоминание: оплата арендаторов, с дня", 15),
    "tenants_every": ("Оплата арендаторов: повтор каждые, дней", 3),
    "providers": ("Напоминание: оплата поставщикам, день", 17),
    "providers_before": ("Поставщикам: за дней до срока в квитанции", 3),
    "lease_before_list": ("Конец договора: напомнить за дней", "30; 7"),
    "meter_before_list": ("Поверка: напомнить за дней", "90; 30"),
    "meter_water": ("Поверка счётчика воды (дата)", "10.01.2029"),
    "meter_gas": ("Поверка счётчика газа (дата)", ""),
    "meter_power": ("Поверка счётчика света (дата)", ""),
}
DEFAULTS = [["Аренда", 9000], ["Домофон", 65], [GROWTH, 30], [MIN_EXTRA, 50],
            *[list(row) for row in REMINDER_SETTINGS.values()]]
MONEY = {"numberFormat": {"type": "NUMBER", "pattern": "#,##0.00"}}


class LedgerError(Exception):
    pass


def amount(value, where) -> Decimal:
    text = re.sub(r"\s", "", str(value)).replace(",", ".")
    try:
        number = Decimal(text)
        if not number.is_finite() or number < 0:
            raise InvalidOperation
    except InvalidOperation:
        raise LedgerError(f"{where}: нужна сумма, а там «{value}»") from None
    return number.quantize(Decimal("0.01"))


def month_key(value, where) -> str:
    match = re.fullmatch(r"(\d{1,2})\.(\d{4})", str(value).strip())
    if not match or not 1 <= int(match[1]) <= 12:
        raise LedgerError(f"{where}: нужен месяц вида 11.2026, а там «{value}»")
    return f"{match[2]}-{int(match[1]):02d}"


def comparable(value):
    try:
        return Decimal(str(value).strip().replace(",", ".")).normalize()
    except InvalidOperation:
        return str(value).strip()


def month_text(key) -> str:
    year, month = key.split("-")
    return f"{month}.{year}"


def formulas(n):
    pay = f"'{PAYMENTS}'!"
    return {
        "J": f"=C{n}+D{n}+E{n}+F{n}+G{n}+H{n}+I{n}",
        "L": f"=J{n}+K{n}",
        "M": f"=SUMIF({pay}A:A;A{n};{pay}C:C)",
        "N": f"=L{n}-M{n}",
        "O": f'=IFERROR(TEXTJOIN(", ";TRUE;FILTER({pay}B:B;{pay}A:A=A{n}));"")',
    }


def due_formulas(n):
    pay = f"'{DUE_PAYS}'!"
    return [f"=SUMIFS({pay}D:D;{pay}A:A;A{n};{pay}B:B;B{n})",
            f"=C{n}-D{n}",
            f'=IFERROR(TEXTJOIN(", ";TRUE;FILTER({pay}C:C;{pay}A:A=A{n};{pay}B:B=B{n}));"")']


def check_date(value, where):
    try:
        datetime.strptime(str(value).strip(), "%d.%m.%Y")
    except ValueError:
        raise LedgerError(f"{where}: нужна дата вида 13.11.2026") from None
    return str(value).strip()


class Ledger:
    """book: read(лист) -> строки; write(лист, строка, колонка, значения, formula=False)."""

    def __init__(self, book, now=datetime.now):
        self.book, self.now = book, now
        self.changed = False  # после записи пересчитываем «Аналитику»

    def refresh_analytics(self):
        from .analytics import ANALYTICS, build_grid  # он сам использует этот модуль
        grid = build_grid(self.history(), self.dues(), self.months(), self.expenses(), self.now())
        self.book.write_rows(ANALYTICS, 1, "A", grid)
        self.changed = False

    def table(self, title):
        """[(номер строки, ячейки)] без шапки и пустых строк."""
        rows = self.book.read(title)
        head = HEADS[title]
        if not rows or [str(c).strip() for c in rows[0][:len(head)]] != head:
            raise LedgerError(f"Лист «{title}»: шапка изменена. Верни прежние названия колонок")
        result = []
        for number, row in enumerate(rows[1:], start=2):
            cells = (list(row) + [""] * len(head))[:len(head)]
            if any(str(c).strip() for c in cells):
                result.append((number, cells))
        return result

    def tidy(self):
        if self.changed:
            try:
                self.refresh_analytics()
            except LedgerError as error:  # повторим после следующего действия
                print(f"Аналитика не обновлена: {error}")
        try:
            self.book.tidy()
        except LedgerError as error:  # только оформление: данные уже записаны
            print(f"Не удалось подогнать ширину: {error}")

    def next_row(self, title):
        return len(self.book.read(title)) + 1

    def settings(self):
        values = {str(r[0]).strip(): (n, r[1]) for n, r in self.table(SETTINGS)}
        result = []
        for name in ("Аренда", "Домофон"):
            if name not in values:
                raise LedgerError(f"Лист «{SETTINGS}»: нет строки «{name}»")
            result.append(amount(values[name][1], f"{SETTINGS}!B{values[name][0]}"))
        return tuple(result)

    def thresholds(self):
        values = {str(r[0]).strip(): (n, r[1]) for n, r in self.table(SETTINGS)}
        return tuple(amount(values[name][1], f"{SETTINGS}!B{values[name][0]}")
                     if name in values else Decimal(default)
                     for name, default in ((GROWTH, 30), (MIN_EXTRA, 50)))

    def reminder_settings(self):
        """{ключ: (ячейка, значение)}. Нет строки: берём значение по умолчанию."""
        rows = {str(r[0]).strip(): (f"{SETTINGS}!B{n}", r[1]) for n, r in self.table(SETTINGS)}
        return {key: rows.get(name, (name, default))
                for key, (name, default) in REMINDER_SETTINGS.items()}

    def lease_end(self):
        """(ячейка, значение) или None, если дата не заполнена."""
        for n, r in self.table(LEASE):
            if str(r[0]).strip() == "Конец договора" and str(r[1]).strip():
                return f"{LEASE}!B{n}", r[1]
        return None

    def history(self):
        result = {}
        for n, r in self.table(READINGS):
            key = (month_key(r[0], f"{READINGS}!A{n}"), str(r[1]).strip())
            if key in result:
                raise LedgerError(f"{READINGS}!A{n}: услуга за этот месяц записана дважды")
            row = {}
            for index, field in enumerate(READ_FIELDS):
                text = str(r[2 + index]).strip()
                if field != "unit" and text:
                    text = re.sub(r"\s", "", text).replace(",", ".")
                    if not re.fullmatch(r"-?\d+(\.\d+)?([eE]-?\d+)?", text):
                        raise LedgerError(f"{READINGS}!{'CDEFGHIJ'[index]}{n}: нужно число, "
                                          f"а там «{r[2 + index]}»")
                row[field] = text
            result[key] = row
        return result

    def months(self):
        months = {}
        for n, r in self.table(DATA):
            key = month_key(r[0], f"{DATA}!A{n}")
            bill = month_key(r[1], f"{DATA}!B{n}")
            if key in months:
                raise LedgerError(f"Лист «{DATA}»: месяц {r[0]} записан дважды")
            months[key] = {
                "pay_year": int(key[:4]), "pay_month": int(key[5:]),
                "bill_year": int(bill[:4]), "bill_month": int(bill[5:]),
                "amounts": {k: str(amount(r[2 + i], f"{DATA}!{'CDEFGHI'[i]}{n}"))
                            for i, k in enumerate(NAMES)},
                "rent": str(amount(r[10], f"{DATA}!K{n}")),
                "debt": str(amount(r[15] if r[15] != "" else 0, f"{DATA}!P{n}")),
                "payments": []}
        for n, r in self.table(PAYMENTS):
            key = month_key(r[0], f"{PAYMENTS}!A{n}")
            if key not in months:
                raise LedgerError(f"{PAYMENTS}!A{n}: платёж за месяц, которого нет в «{DATA}»")
            try:
                datetime.strptime(str(r[1]).strip(), "%d.%m.%Y")
            except ValueError:
                raise LedgerError(f"{PAYMENTS}!B{n}: нужна дата вида 13.11.2026") from None
            months[key]["payments"].append({
                "date": str(r[1]).strip(), "amount": str(amount(r[2], f"{PAYMENTS}!C{n}")),
                "id": str(r[3]).strip()})
        return months

    def save_month(self, key, record):
        self.changed = True
        rows = {month_key(r[0], f"{DATA}!A{n}"): (n, r) for n, r in self.table(DATA)}
        if key in rows:
            number, old = rows[key]
            stamp = self.now().strftime("%d.%m.%Y %H:%M:%S")
            # сначала копия старой строки, только потом обновление
            self.book.write(HISTORY, self.next_row(HISTORY), "A", [stamp, *old])
        else:
            number = self.next_row(DATA)
        bill = f"{record['bill_month']:02d}.{record['bill_year']}"
        values = [month_text(key), bill,
                  *[float(record["amounts"][k]) for k in NAMES],
                  "", float(record["rent"]), "", "", "", "", float(record["debt"])]
        self.book.write(DATA, number, "A", values)
        cells = formulas(number)
        self.book.write(DATA, number, "J", [cells["J"]], formula=True)
        self.book.write(DATA, number, "L", [cells[c] for c in "LMNO"], formula=True)
        try:  # формула может сбить формат ячейки; это только оформление
            self.book.style(DATA, [f"C{number}:N{number}", f"P{number}"], MONEY)
        except LedgerError as error:
            print(f"Не удалось оформить строку: {error}")

    def add_payment(self, key, payment):
        self.changed = True
        self.book.write(PAYMENTS, self.next_row(PAYMENTS), "A",
                        [month_text(key), payment["date"], float(payment["amount"]),
                         payment["id"]])

    # ---------- история ----------

    def save_history(self, bill_key, readings, notes):
        """Добавляет только отсутствующее. Уже записанные строки не меняет.
        Возвращает услуги, где в таблице другие значения."""
        self.changed = True
        month = month_text(bill_key)
        existing = {}
        for n, r in self.table(READINGS):
            existing[(month_key(r[0], f"{READINGS}!A{n}"), str(r[1]).strip())] = r[2:]
        known = {(month_key(r[0], f"{NOTES}!A{n}"), str(r[1]), str(r[2]))
                 for n, r in self.table(NOTES)}  # шапки обоих листов проверены до записи
        different, new_rows = [], []
        for item in readings:
            values = [item[f] if f == "unit" or item[f] == "" else float(item[f])
                      for f in READ_FIELDS]
            old = existing.get((bill_key, item["name"]))
            if old is None:
                new_rows.append([month, item["name"], *values])
            elif [comparable(v) for v in old] != [comparable(v) for v in values]:
                different.append(item["name"])
        if new_rows:  # одним запросом: у Google есть лимит запросов в минуту
            self.book.write_rows(READINGS, self.next_row(READINGS), "A", new_rows)
        fresh = [[month, kind, text] for kind, text in dict.fromkeys(notes)
                 if (bill_key, kind, text) not in known]
        if fresh:
            self.book.write_rows(NOTES, self.next_row(NOTES), "A", fresh)
        return different

    # ---------- поставщики ----------

    def dues(self):
        """{(месяц квитанции, услуга): {due, payments}}"""
        result = {}
        for n, r in self.table(DUES):
            key = (month_key(r[0], f"{DUES}!A{n}"), str(r[1]).strip())
            if key in result:
                raise LedgerError(f"{DUES}!A{n}: услуга за этот месяц записана дважды")
            result[key] = {"due": amount(r[2], f"{DUES}!C{n}"), "payments": []}
        for n, r in self.table(DUE_PAYS):
            key = (month_key(r[0], f"{DUE_PAYS}!A{n}"), str(r[1]).strip())
            if key not in result:
                raise LedgerError(f"{DUE_PAYS}!A{n}: платёж есть, а строки в «{DUES}» нет")
            result[key]["payments"].append({
                "date": check_date(r[2], f"{DUE_PAYS}!C{n}"),
                "amount": amount(r[3], f"{DUE_PAYS}!D{n}"), "id": str(r[4]).strip()})
        return result

    def save_dues(self, bill_key, dues):
        """dues: {услуга: сумма}. Добавляет только отсутствующее, суммы не переписывает.
        Возвращает услуги, где в таблице другая сумма."""
        if bill_key < DUES_FROM:
            return []
        self.changed = True
        existing, broken = {}, []
        for n, r in self.table(DUES):
            key = (month_key(r[0], f"{DUES}!A{n}"), str(r[1]).strip())
            existing[key] = amount(r[2], f"{DUES}!C{n}")
            if str(r[3]) == "":  # прошлый раз не дошли формулы
                broken.append(n)
        different, rows = [], []
        for name, value in dues.items():
            value = Decimal(value)
            old = existing.get((bill_key, name))
            if old is None:
                if value > 0:
                    rows.append([month_text(bill_key), name, float(value)])
            elif old != value:
                different.append(name)
        if rows:
            first = self.next_row(DUES)
            self.book.write_rows(DUES, first, "A", rows)
            self.book.write_rows(DUES, first, "D",
                                 [due_formulas(first + i) for i in range(len(rows))], formula=True)
        for n in broken:
            self.book.write_rows(DUES, n, "D", [due_formulas(n)], formula=True)
        return different

    def due_payment_date(self, batch):
        return next((str(r[2]).strip() for _, r in self.table(DUE_PAYS)
                     if str(r[4]).startswith(batch + "-")), None)

    def add_due_payments(self, bill_key, date, items, batch):
        """Все строки одним запросом: либо записаны все, либо ни одной."""
        self.changed = True
        self.book.write_rows(DUE_PAYS, self.next_row(DUE_PAYS), "A", [
            [month_text(bill_key), name, date, float(value), f"{batch}-{i}"]
            for i, (name, value) in enumerate(items)])

    # ---------- расходы ----------

    def url(self):
        return self.book.url

    def expenses(self):
        """[(дата, сумма)]"""
        return [(datetime.strptime(check_date(r[0], f"{EXPENSES}!A{n}"), "%d.%m.%Y").date(),
                 amount(r[1], f"{EXPENSES}!B{n}")) for n, r in self.table(EXPENSES)]

    def add_expense(self, date, value, category, comment, expense_id):
        """Возвращает дату записи. Повтор с тем же ID не создаёт вторую строку."""
        self.changed = True
        for _, r in self.table(EXPENSES):
            if str(r[4]).strip() == expense_id:
                return str(r[0])
        self.book.write(EXPENSES, self.next_row(EXPENSES), "A",
                        [date, float(value), category, comment, expense_id])
        return date
