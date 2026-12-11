"""Лист «Аналитика»: таблицы считает бот, графики Google строит по ним.
Размер таблиц постоянный, поэтому обновление не требует удалять строки."""
import re
from dataclasses import dataclass
from decimal import Decimal

from .design import FONT, WHITE, area, cell_format, rgb

ANALYTICS = "Аналитика"
MARKER = "Аналитика: заполняет бот, ручные правки на этом листе пропадут"
# графики занимают колонки A и B целиком, поэтому стоят впритык к таблицам с колонки C
TABLE_COLUMN, TABLE_COLUMNS = 2, 8
WIDTH, MONTHS, YEARS = TABLE_COLUMN + TABLE_COLUMNS, 12, 10
# услуга на графике: названия строк в «Показания и тарифы»
SERVICES = {"Тепло": ["Тепло"], "Обслуж. тепло": ["Обслуж. тепло"],
            "Вода": ["Водоснабжение", "Водоотведение", "Абонплата водоснабжения",
                     "Абонплата водоотведения"],
            "Свет": ["Свет"], "Жилсервис": ["Жилсервис"], "Домофон": [], "Газ": ["Газ"]}
USAGE = ["Водоснабжение", "Свет", "Газ"]
TARIFFS = {"Свет, грн/кВт·ч": "Свет", "Подача воды, грн/м³": "Водоснабжение",
           "Отвод воды, грн/м³": "Водоотведение", "Газ, грн/м³": "Газ"}
YEAR_HEAD = ["Год", "Начислено: аренда", "Начислено: коммуналка", "Получено от арендаторов",
             "Оплачено поставщикам", "Расходы", "Итого на руках"]

SLATE, BLUE, YELLOW, ORANGE = "34495E", "1A73E8", "F4B400", "D96704"
# у услуги один цвет на всех графиках; порядок как в колонках таблиц
SERVICE_COLORS = ("B3261E", "F28B82", BLUE, YELLOW, "8E44AD", "7F8C8D", ORANGE)
TARIFF_COLORS = (YELLOW, BLUE, "8AB4F8", ORANGE)


@dataclass(frozen=True)
class Section:
    """Один блок: полоса с названием, под ней слева график, справа его таблица."""
    row: int          # строка названия (с 1); ниже шапка и данные
    key: str          # имя раздела внутри бота
    title: str        # на полосе; сам график без названия
    head: tuple
    series: tuple     # номера колонок таблицы, попадающих на график
    unit: str
    rows: int = MONTHS
    kind: str = "COLUMN"
    stacked: bool = False
    color: str = SLATE
    first: int = TABLE_COLUMN
    colors: tuple = ()  # по одному на ряд, если у рядов разные цвета


YEAR = Section(4, "year", "1. Доходы и расходы по годам, грн (по датам оплат)",
               tuple(YEAR_HEAD), (3, 4, 5, 6), "грн", rows=YEARS)
UTIL = Section(18, "utilities", "2. Коммуналка по услугам, грн (начислено + перерасчёт)",
               ("Месяц", *SERVICES), tuple(range(1, 8)), "грн", stacked=True,
               colors=SERVICE_COLORS)
WATER = Section(34, "water", "3. Вода, м³", ("Месяц", "Вода, м³"), (1,), "м³", color=BLUE)
POWER = Section(50, "power", "4. Свет, кВт·ч", ("Месяц", "Свет, кВт·ч"), (1,), "кВт·ч",
                color=YELLOW)
GAS = Section(66, "gas", "5. Газ, м³", ("Месяц", "Газ, м³"), (1,), "м³", color=ORANGE)
TARIFF = Section(82, "tariffs", "6. Тарифы, грн за единицу", ("Месяц", *TARIFFS),
                 (1, 2, 3, 4), "грн", kind="LINE", colors=TARIFF_COLORS)
SECTIONS = [YEAR, UTIL, WATER, POWER, GAS, TARIFF]
HEIGHT = TARIFF.row + 1 + TARIFF.rows
# графики первой версии: не удаляются, а переносятся на отдельный лист
OLD_TITLES = {"Коммуналка по услугам", "Расход воды", "Расход света", "Расход газа",
              "Тарифы", "Доходы и расходы по годам"}
TRASH = "На удаление"
# высоты задаём сами, чтобы график совпадал со своей таблицей: шапка + строки данных
ROW_PX, HEAD_PX, TITLE_PX, COLUMN_PX = 26, 48, 38, 144
CHART_COLUMN, FIRST_PX, SECOND_PX, SPARE_PX = 0, 640, 16, 100
CHART_WIDTH = FIRST_PX + SECOND_PX
LAYOUT_ROWS = HEIGHT + 5


def size(sheet_id, dimension, start, end, pixels):
    return {"updateDimensionProperties": {
        "range": {"sheetId": sheet_id, "dimension": dimension,
                  "startIndex": start, "endIndex": end},
        "properties": {"pixelSize": pixels}, "fields": "pixelSize"}}


def number(value):
    return "" if value is None else float(value)


def last_months(end, count=MONTHS):
    index = int(end[:4]) * 12 + int(end[5:]) - 1
    return [f"{i // 12}-{i % 12 + 1:02d}" for i in range(index - count + 1, index + 1)]


def utility_cost(history, dues, key, service):
    """Стоимость за месяц: начислено + перерасчёт (без переходящего долга)."""
    if service == "Домофон":
        item = dues.get((key, service))
        return item["due"] if item else None
    parts = [Decimal(row[field]) for name in SERVICES[service]
             if (row := history.get((key, name)))
             for field in ("accrued", "recalc") if row[field]]
    return sum(parts, Decimal(0)) if parts else None


def yearly(months, dues, expenses):
    totals = {}

    def add(year, column, value):
        totals.setdefault(year, [Decimal(0)] * 5)[column] += value

    for record in months.values():
        add(record["pay_year"], 0, Decimal(record["rent"]))
        add(record["pay_year"], 1, sum(map(Decimal, record["amounts"].values()), Decimal(0)))
        for payment in record["payments"]:
            add(int(payment["date"][-4:]), 2, Decimal(payment["amount"]))
    for item in dues.values():
        for payment in item["payments"]:
            add(int(payment["date"][-4:]), 3, payment["amount"])
    for day, value in expenses:
        add(day.year, 4, value)
    return [[str(year), *map(number, v), number(v[2] - v[3] - v[4])]
            for year, v in sorted(totals.items())][-YEARS:]


def build_grid(history, dues, months, expenses, now):
    """Прямоугольник HEIGHT x WIDTH, который целиком записывается с ячейки A1."""
    grid = [[""] * WIDTH for _ in range(HEIGHT)]

    def put(row, values):
        grid[row - 1][:len(values)] = values

    put(1, [MARKER])
    put(2, [f"Обновлено: {now:%d.%m.%Y %H:%M}"])
    known = [key for key, _ in history]
    keys = last_months(max(known) if known else f"{now.year}-{now.month:02d}")
    labels = {key: f"{key[5:]}.{key[:4]}" for key in keys}

    def block(section, rows):
        grid[section.row - 1][0] = section.title
        for offset, values in enumerate([list(section.head), *rows]):
            grid[section.row + offset][section.first:section.first + len(values)] = values

    def monthly(section, line):
        block(section, [[labels[k], *line(k)] for k in keys])

    def field(key, name, which):
        text = history.get((key, name), {}).get(which, "")
        return float(text) if text else ""

    monthly(UTIL, lambda k: [number(utility_cost(history, dues, k, x)) for x in SERVICES])
    for section, name in zip((WATER, POWER, GAS), USAGE):
        monthly(section, lambda k, name=name: [field(k, name, "volume")])
    monthly(TARIFF, lambda k: [field(k, name, "tariff") for name in TARIFFS.values()])
    block(YEAR, yearly(months, dues, expenses))
    return grid


def chart_height(section):
    # Google рисует строки примерно на полпикселя выше заданного (видно на экране),
    # без этой поправки нижний край графика не доходит до конца таблицы
    return HEAD_PX + ROW_PX * section.rows + (section.rows + 1) // 2


def chart(sheet_id, section):
    def source(column):  # строка шапки подписывает ряды
        return {"sourceRange": {"sources": [area(
            sheet_id, section.first + column, 1, section.row, section.row + 1 + section.rows)]}}

    series = [{"series": source(c), "targetAxis": "LEFT_AXIS"} for c in section.series]
    for item in series:
        if section.kind == "LINE":  # иначе одиночная точка не видна
            item["pointStyle"] = {"shape": "CIRCLE", "size": 7}
    colors = section.colors or ((section.color,) * len(series) if section.color != SLATE else ())
    for item, color in zip(series, colors):
        item["colorStyle"] = {"rgbColor": rgb(color)}
    if section.stacked:  # Google выводит легенду стопки задом наперёд
        series.reverse()
    basic = {"chartType": section.kind, "headerCount": 1,
             "legendPosition": "BOTTOM_LEGEND" if len(series) > 1 else "NO_LEGEND",
             "axis": [{"position": "BOTTOM_AXIS"},
                      {"position": "LEFT_AXIS", "title": section.unit}],
             "domains": [{"domain": source(0)}], "series": series}
    if section.stacked:
        basic["stackedType"] = "STACKED"
    return {"spec": {"basicChart": basic},
            "position": {"overlayPosition": {
                "anchorCell": {"sheetId": sheet_id, "rowIndex": section.row,
                               "columnIndex": CHART_COLUMN},
                "widthPixels": CHART_WIDTH,
                "heightPixels": chart_height(section)}}}


def plain(title):
    return re.sub(r"^\d+\. ", "", title)


def data_rows(spec):
    """Откуда график берёт подписи месяцев/лет: (строка с, строка по, колонка)."""
    try:
        source = spec["basicChart"]["domains"][0]["domain"]["sourceRange"]["sources"][0]
    except (KeyError, IndexError):
        return None
    return tuple(source.get(k, 0) for k in ("startRowIndex", "endRowIndex", "startColumnIndex"))


def own_charts(charts):
    """charts: [(id, spec)] -> {раздел: id}. Свой график без названия узнаётся по
    диапазону своей таблицы, график прошлого макета — по названию без номера."""
    places = {(x.row, x.row + 1 + x.rows, x.first): x.key for x in SECTIONS}
    names = {plain(x.title): x.key for x in SECTIONS}
    found = {}
    for number_, spec in charts:
        title = spec.get("title")
        key = names.get(plain(title)) if title else places.get(data_rows(spec))
        if key:
            found.setdefault(key, number_)
    return found


def chart_requests(sheet_id, existing):
    """existing: {метка раздела: id}. Свои графики бот обновляет и ставит на место,
    недостающие добавляет. Ничего не удаляется, чужие графики не трогаются."""
    requests = []
    for section in SECTIONS:
        made = chart(sheet_id, section)
        number_ = existing.get(section.key)
        if number_ is None:
            requests.append({"addChart": {"chart": made}})
        else:
            requests += [
                {"updateChartSpec": {"chartId": number_, "spec": made["spec"]}},
                {"updateEmbeddedObjectPosition": {
                    "objectId": number_, "fields": "*", "newPosition": made["position"]}}]
    return requests


def old_chart_moves(charts, trash_id):
    """charts: [(id, название)]. Только перенос, ничего не удаляется."""
    old = [number_ for number_, title in charts if title in OLD_TITLES]
    return [{"updateEmbeddedObjectPosition": {
        "objectId": number_, "fields": "*",
        "newPosition": {"overlayPosition": {
            "anchorCell": {"sheetId": trash_id, "rowIndex": n * 20, "columnIndex": 0},
            "widthPixels": 700, "heightPixels": 360}}}}
        for n, number_ in enumerate(old)]


def format_requests(sheet_id):
    border = {"style": "SOLID", "colorStyle": {"rgbColor": rgb("D0D7DE")}}
    requests = [
        # лист целиком принадлежит боту: сначала снимаем оформление прошлого макета
        {"repeatCell": {"range": area(sheet_id), "cell": {"userEnteredFormat": {}},
                        "fields": "userEnteredFormat"}},
        cell_format(area(sheet_id), {"textFormat": {"fontSize": FONT},
                                     "verticalAlignment": "MIDDLE"},
                    ["textFormat.fontSize", "verticalAlignment"]),
        {"updateSheetProperties": {
            "properties": {"sheetId": sheet_id, "gridProperties": {"hideGridlines": True}},
            "fields": "gridProperties.hideGridlines"}},
        size(sheet_id, "COLUMNS", 0, 1, FIRST_PX),
        size(sheet_id, "COLUMNS", 1, TABLE_COLUMN, SECOND_PX),
        size(sheet_id, "COLUMNS", TABLE_COLUMN, WIDTH, COLUMN_PX),
        size(sheet_id, "COLUMNS", WIDTH, 26, SPARE_PX),  # убираем ширины прошлого макета
        size(sheet_id, "ROWS", 0, LAYOUT_ROWS, ROW_PX)]
    money = {"numberFormat": {"type": "NUMBER", "pattern": "#,##0.00"}}
    for x in SECTIONS:
        text = rgb("202124") if x.color == YELLOW else WHITE
        paint = {"backgroundColor": rgb(x.color),
                 "textFormat": {"fontSize": FONT, "bold": True, "foregroundColor": text}}
        requests += [
            size(sheet_id, "ROWS", x.row - 1, x.row, TITLE_PX),
            size(sheet_id, "ROWS", x.row, x.row + 1, HEAD_PX),
            # полоса заканчивается там же, где таблица этого блока
            cell_format(area(sheet_id, 0, x.first + len(x.head), x.row - 1, x.row),
                        paint, ["backgroundColor", "textFormat"]),
            cell_format(area(sheet_id, x.first, len(x.head), x.row, x.row + 1),
                        {**paint, "wrapStrategy": "WRAP", "horizontalAlignment": "CENTER"},
                        ["backgroundColor", "textFormat", "wrapStrategy",
                         "horizontalAlignment"])]
        if x is not YEAR:  # у годов пустые строки без решётки, см. year_rule
            requests.append({"updateBorders": {
                "range": area(sheet_id, x.first, len(x.head), x.row + 1, x.row + 1 + x.rows),
                **{side: border for side in ("top", "bottom", "left", "right",
                                             "innerHorizontal", "innerVertical")}}})
        if x in (UTIL, YEAR):
            requests.append(cell_format(
                area(sheet_id, x.first + 1, len(x.head) - 1, x.row + 1, x.row + 1 + x.rows),
                money, ["numberFormat"]))
    return requests


def year_rule(sheet_id, rules=()):
    """Подсветка только заполненных строк: новый год подсветится сам.
    Своё прежнее правило заменяется (таблица годов могла переехать)."""
    action, index = "addConditionalFormatRule", 0
    for position, old in enumerate(rules):
        values = old.get("booleanRule", {}).get("condition", {}).get("values", [{}])
        if re.fullmatch(r'=\$C\d+<>""', values[0].get("userEnteredValue", "")):
            action, index = "updateConditionalFormatRule", position
            break
    return {action: {"index": index, "rule": {
        "ranges": [area(sheet_id, YEAR.first, len(YEAR.head),
                        YEAR.row + 1, YEAR.row + 1 + YEAR.rows)],
        "booleanRule": {
            "condition": {"type": "CUSTOM_FORMULA", "values": [
                {"userEnteredValue": f'=${chr(65 + YEAR.first)}{YEAR.row + 2}<>""'}]},
            "format": {"backgroundColor": rgb("EEF2F6")}}}}}
