"""Разбор квитанций. Любое отклонение от знакомого бланка -> BillError, без догадок."""
import io
import re
from decimal import Decimal
from html.parser import HTMLParser

import pdfplumber

from .models import Bill, BillError, Charge

MONTHS_UK = ["січень", "лютий", "березень", "квітень", "травень", "червень", "липень",
             "серпень", "вересень", "жовтень", "листопад", "грудень"]
ZERO = Decimal("0")


def money(value, what):
    text = re.sub(r"\s", "", value or "").replace(",", ".").replace("−", "-")
    if not re.fullmatch(r"-?\d+(\.\d{1,2})?", text):
        raise BillError(f"{what}: ожидалась сумма, а в квитанции «{value}»")
    return Decimal(text).quantize(Decimal("0.01"))


def flat(value):
    return " ".join((value or "").split())


def one(items, what):
    if len(items) != 1:
        raise BillError(f"{what}: найдено {len(items)}, а должно быть ровно 1. Бланк изменился?")
    return items[0]


def quantity(value):
    """Показание, объём или тариф: первое число в ячейке, знаков после запятой любое число."""
    match = re.match(r"\s*(\d+(?:[.,]\d+)?)", value or "")
    if not match:
        raise BillError(f"не число: «{value}»")
    return str(Decimal(match[1].replace(",", ".")))


def detail(bill, charge, what, read):
    """Данные для истории не должны останавливать расчёт денег: пропуск показываем явно."""
    try:
        for key, value in read().items():
            setattr(charge, key, value)
    except (BillError, IndexError, ValueError) as error:
        bill.problems.append(f"{charge.name}: не прочитал {what} для истории ({error})")


def month_number(name):
    if name.lower() not in MONTHS_UK:
        raise BillError(f"Незнакомое название месяца: «{name}»")
    return MONTHS_UK.index(name.lower()) + 1


def parse_file(data: bytes) -> Bill:
    """Тип определяется по содержимому, а не по имени файла."""
    if data.lstrip()[:5] == b"%PDF-":
        try:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                text = "\n".join(page.extract_text() or "" for page in pdf.pages)
                tables = [[[flat(c) for c in row] for row in table]
                          for page in pdf.pages for table in page.extract_tables()]
        except Exception as error:
            raise BillError(f"Не удалось прочитать PDF: {error}") from error
        if "Рахунок-повідомлення за комунальні послуги" in text:
            return parse_erc(text, tables)
        if "Рахунок за електроенергію" in text:
            return parse_power(text, tables)
        raise BillError("Незнакомый PDF: это не квитанция ЕРЦ и не счёт за свет")
    html = data.decode("utf-8", errors="replace")
    if "Рахунок за спожитий газ" in html:
        return parse_gas(html)
    raise BillError("Незнакомый файл: это не одна из трёх квитанций")


# ---------- ЕРЦ: вода, тепло, Жилсервис (мусор не учитываем) ----------

def parse_erc(text, tables):
    title = one(re.findall(r"за комунальні послуги за (\S+) (\d{4})р", text), "Месяц ЕРЦ")
    month, year = month_number(title[0]), int(title[1])
    start = f"01.{month:02d}.{year}"
    rows = [row for table in tables for row in table]
    bill = Bill("erc", year, month)

    # Вода: 4 строки по 9 колонок, сверяем с двумя «Разом»
    one([r for r in rows if len(r) == 9 and r[0] == "Послуги"
         and r[2].startswith(f"Борг на {start}") and r[3].startswith("Нараховано")
         and r[4].startswith("Перерахунок") and r[5].startswith("Сплачено")
         and r[8].startswith("До сплати")], "Шапка таблицы воды")
    totals = [money(r[8], "Вода, Разом") for r in rows if len(r) == 9 and r[7] == "Разом"]
    if len(totals) != 2:
        raise BillError("Вода: должно быть два итога «Разом»")
    labels = [
        ("Послуга з централізованого водопостачання", "Водоснабжение"),
        ("Послуга з централізованого водовідведення", "Водоотведение"),
        ("Плата за абонентське обслуговування водопостачання", "Абонплата водоснабжения"),
        ("Плата за абонентське обслуговування водовідведення", "Абонплата водоотведения"),
    ]
    water = []
    for label, name in labels:
        r = one([r for r in rows if len(r) == 9 and r[0] == label], name)
        water.append(Charge("water", name, money(r[2], name), money(r[3], name),
                            money(r[4], name), money(r[5], name), money(r[8], name)))
    for part, total in zip((water[:2], water[2:]), totals):
        if sum(c.due for c in part) != total:
            raise BillError(f"Вода: строки не сходятся с «Разом» {total}")
    bill.charges += water

    def meter():
        r = one([r for r in rows if len(r) == 6 and r[0].startswith("Розподільний")],
                "квартирный счётчик воды")
        return {"start": quantity(r[2]), "end": quantity(r[3])}

    for charge, (label, _), phrase in zip(
            water, labels, ["Обсяг спожитої питної води", "Обсяг водовідведення холодної води"]):
        def usage(label=label, phrase=phrase):
            r = one([r for r in rows if len(r) == 9 and r[0] == label], label)
            volume = one(re.findall(phrase + r"\s*-\s*([\d.,]+)\s*м3", text), "объём воды")
            return {"tariff": quantity(r[1]), "volume": quantity(volume), "unit": "м³"}
        detail(bill, charge, "объём и тариф", usage)
    detail(bill, water[0], "показания", meter)

    # Тепло: 11 колонок
    one([r for r in rows if len(r) == 11 and r[0] == "Послуги"
         and start in r[4] and r[5].startswith("Нараховано") and r[6].startswith("Перерахунок")
         and r[7].startswith("Сплачено")], "Шапка таблицы тепла")
    dues = [money(r[10], "Тепло, До сплати") for r in rows if len(r) == 11 and r[9] == "До сплати"]
    if len(dues) != 2:
        raise BillError("Тепло: должно быть два поля «До сплати»")
    for (prefix, service, name), due in zip(
            [("Плата за послугу з постачання теплової енергії", "heat", "Тепло"),
             ("Плата за абонентське обслуговування", "heat_fee", "Обслуж. тепло")], dues):
        r = one([r for r in rows if len(r) == 11 and r[0].startswith(prefix)], name)
        if money(r[10], name) != due:
            raise BillError(f"{name}: строка и «До сплати» различаются")
        charge = Charge(service, name, money(r[4], name), money(r[5], name),
                        money(r[6], name), money(r[7], name), due)
        if service == "heat":
            detail(bill, charge, "объём и тариф", lambda r=r: {
                "volume": quantity(r[3]), "unit": "Гкал", "tariff": quantity(r[1])})
        else:
            detail(bill, charge, "тариф", lambda r=r: {
                "tariff": quantity(r[1]), "unit": "месяц"})
        bill.charges.append(charge)

    # Жилсервис: таблица с тарифом за м2 (у мусора тариф за человека)
    table = one([t for t in tables if t and len(t[0]) == 6 and "грн/м2" in t[0][1]], "Жилсервис")
    head = table[0]
    if not (head[0].startswith(f"Борг на {start}") and head[2].startswith("Нараховано")
            and head[3].startswith("Перерахунок") and head[4].startswith("Сплачено")
            and len(table) == 3):
        raise BillError("Жилсервис: бланк изменился")
    values, due = table[1], money(table[2][5], "Жилсервис, До сплати")
    if money(values[5], "Жилсервис") != due:
        raise BillError("Жилсервис: остаток и «До сплати» различаются")
    bill.charges.append(Charge("house", "Жилсервис", money(values[0], "Жилсервис"),
                               money(values[2], "Жилсервис"), money(values[3], "Жилсервис"),
                               money(values[4], "Жилсервис"), due))
    detail(bill, bill.charges[-1], "тариф", lambda: {"tariff": quantity(values[1]), "unit": "м²"})
    return bill


# ---------- Свет ----------

def parse_power(text, tables):
    title = one(re.findall(r"Розрахунковий період - (\S+) (\d{4})", text), "Месяц (свет)")
    month, year = month_number(title[0]), int(title[1])
    rows = [row for table in tables for row in table]

    def row(prefix):
        return one([r for r in rows if r and r[0].startswith(prefix)], f"Свет, «{prefix}»")

    def last(cells):  # в объединённых ячейках справа бывают пустые колонки
        return next((c for c in reversed(cells) if c), "")

    opening = money(last(row("Стан розрахунку")), "Свет, долг")
    payments = money(last(row("Отримані платежі")), "Свет, оплаты")
    accrued = money(last(row("Усього нараховано")), "Свет, начислено")
    total_row = row("Підсумок розрахунку")
    due = money(last(total_row), "Свет, итог")  # НЕ «Рекомендовано» и не «Очікуване»
    formula = one(re.findall(r"\(([\d\s.,+\-−]+)\)\s*грн", total_row[0]), "Свет, формула итога")
    terms = [money(sign + number, "Свет, формула") for sign, number in
             ((s.replace("+", ""), n) for s, n in
              re.findall(r"([+\-−]?)\s*(\d[\d ]*(?:[.,]\d+)?)", formula))]
    if len(terms) != 4 or terms[:3] != [opening, accrued, payments] or sum(terms) != due:
        raise BillError(f"Свет: формула итога не сходится ({formula} = {due})")
    charge = Charge("power", "Свет", opening, accrued, terms[3], -payments, due)
    bill = Bill("power", year, month, [charge])
    until = re.findall(r"Сплатити за спожиту е/е необхідно до (\d{2})\.(\d{2})\.(\d{4})", text)
    if len(until) == 1:  # нет срока: напомним в обычный день из настроек
        bill.pay_until = "-".join(reversed(until[0]))

    def meter():
        values = [c for c in row("Розрахунок фактичного споживання")[1:] if c]
        return {"start": quantity(values[0]), "end": quantity(values[1])}

    def usage():
        line = one([r for r in rows if r and not r[0] and len([c for c in r if c]) == 3
                    and last(r) == last(row("Усього нараховано"))], "строка тарифа")
        volume, price, _ = [c for c in line if c]
        return {"volume": quantity(volume), "unit": "кВт·ч", "tariff": quantity(price)}

    detail(bill, charge, "показания", meter)
    detail(bill, charge, "объём и тариф", usage)
    return bill


# ---------- Газ (HTML читается только как текст, скрипты не выполняются) ----------

class Cells(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.row, self.cell, self.skip = [], None, None, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "tr":
            self.row = []
        elif tag == "td" and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1
        elif tag == "td" and self.cell is not None:
            self.row.append(flat(" ".join(self.cell)))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if not self.skip and self.cell is not None:
            self.cell.append(data)


def parse_gas(html):
    reader = Cells()
    reader.feed(html)
    rows = reader.rows
    titles = [m for r in rows for c in r
              for m in [re.fullmatch(r"(\S+) (\d{4})", c)] if m and m[1].lower() in MONTHS_UK]
    title = one(titles, "Месяц (газ)")

    def value(label):
        r = one([r for r in rows if len(r) == 2 and r[0].replace(" ,", ",") == label],
                f"Газ, «{label}»")
        return money(r[1], f"Газ, «{label}»")

    balance = one([r for r in rows if len(r) == 2 and r[0].replace(" ,", ",").lower()
                   in ("борг, грн", "переплата, грн")], "Газ, долг/переплата")
    opening = money(balance[1], "Газ, долг")
    if balance[0].lower().startswith("переплата"):
        opening = -abs(opening)
    charge = Charge("gas", "Газ", opening, value("Нараховано, грн"), ZERO,
                    value("Сплачено, грн"), value("До сплати, грн"))
    bill = Bill("gas", int(title[2]), month_number(title[1]), [charge])

    def text_of(label):
        return one([r for r in rows if len(r) == 2 and r[0] == label], label)[1]

    detail(bill, charge, "объём", lambda: {"volume": quantity(text_of("Спожито, м 3")),
                                           "unit": "м³"})
    detail(bill, charge, "тариф", lambda: {"tariff": quantity(text_of("Тариф, грн/м 3"))})
    detail(bill, charge, "пеню", lambda: {"penalty": quantity(text_of("Пеня, грн"))})
    return bill
