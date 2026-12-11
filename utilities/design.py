"""Оформление таблицы. Только внешний вид: значения и формулы не меняются."""
from .sheets import DATA, DUE_PAYS, DUES, EXPENSES, HEADS, HISTORY, LEASE, NOTES, PAYMENTS, READINGS

FONT = 14
# колонки с длинным текстом: фиксированная ширина и перенос строк (номер колонки: пиксели)
FIXED = {NOTES: {2: 720}, EXPENSES: {3: 420}, LEASE: {1: 280}}
FROZEN_COLUMNS = {DATA: 1, HISTORY: 1, READINGS: 2, DUES: 2, DUE_PAYS: 2, NOTES: 1}
BOLD = {DATA: ["L", "N"], DUES: ["E"]}
REMAINDER = {DATA: "N", DUES: "E"}  # красный: есть остаток, зелёный: закрыто
DEPENDENTS = {PAYMENTS: [DATA], DUE_PAYS: [DUES]}  # где формулы меняются вслед за записью


def tab_order_requests(sheets, order, last):
    """sheets: [(id, название)] в текущем порядке. Чужие листы остаются после наших,
    лист last уходит в самый конец. Меняется только порядок вкладок."""
    ids = {title: number for number, title in sheets}

    def move(title, index):
        return {"updateSheetProperties": {
            "properties": {"sheetId": ids[title], "index": index}, "fields": "index"}}

    requests = [move(title, i) for i, title in enumerate(t for t in order if t in ids)]
    if last in ids:
        requests.append(move(last, len(sheets)))
    return requests


def rgb(code):
    return {k: int(code[i:i + 2], 16) / 255 for k, i in (("red", 0), ("green", 2), ("blue", 4))}


HEADER, WHITE, STRIPE = rgb("34495E"), rgb("FFFFFF"), rgb("F1F5F9")
RED, GREEN = rgb("FADBD8"), rgb("D5F5E3")


def area(sheet_id, column=None, width=1, first_row=0, last_row=None):
    result = {"sheetId": sheet_id, "startRowIndex": first_row}
    if last_row is not None:
        result["endRowIndex"] = last_row
    if column is not None:
        result.update(startColumnIndex=column, endColumnIndex=column + width)
    return result


def cell_format(target, fmt, fields):
    return {"repeatCell": {"range": target, "cell": {"userEnteredFormat": fmt},
                           "fields": ",".join(f"userEnteredFormat.{f}" for f in fields)}}


def rule(target, formula, color):
    return {"addConditionalFormatRule": {"index": 0, "rule": {
        "ranges": [target],
        "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                      "values": [{"userEnteredValue": formula}]},
                        "format": {"backgroundColor": color}}}}}


def fit_requests(title, sheet_id):
    """Ширина по содержимому для всех колонок, кроме фиксированных."""
    return [{"autoResizeDimensions": {"dimensions": {
        "sheetId": sheet_id, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1}}}
        for i in range(len(HEADS[title])) if i not in FIXED.get(title, {})]


def padded(pixels):
    """Автоширина Google подгоняет впритык и режет жирные заголовки: добавляем запас."""
    return round(pixels * 1.08) + 16


def pad_requests(title, sheet_id, widths):
    """widths: ширины колонок сразу после автоподгонки (поэтому запас не накапливается)."""
    return [{"updateDimensionProperties": {
        "range": {"sheetId": sheet_id, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
        "properties": {"pixelSize": padded(widths[i])}, "fields": "pixelSize"}}
        for i in range(min(len(HEADS[title]), len(widths))) if i not in FIXED.get(title, {})]


def design_requests(title, sheet_id, existing_formulas):
    """existing_formulas: уже добавленные правила подсветки, чтобы не плодить копии."""
    width = len(HEADS[title])
    requests = [
        cell_format(area(sheet_id), {"textFormat": {"fontSize": FONT},
                                     "verticalAlignment": "MIDDLE"},
                    ["textFormat.fontSize", "verticalAlignment"]),
        cell_format(area(sheet_id, 0, width, 0, 1),
                    {"backgroundColor": HEADER, "horizontalAlignment": "CENTER",
                     "textFormat": {"fontSize": FONT, "bold": True, "foregroundColor": WHITE}},
                    ["backgroundColor", "horizontalAlignment", "textFormat"]),
        {"updateSheetProperties": {
            "properties": {"sheetId": sheet_id, "gridProperties": {
                "frozenRowCount": 1, "frozenColumnCount": FROZEN_COLUMNS.get(title, 0)}},
            "fields": "gridProperties.frozenRowCount,gridProperties.frozenColumnCount"}}]
    for letter in BOLD.get(title, []):
        requests.append(cell_format(area(sheet_id, ord(letter) - ord("A"), first_row=1),
                                    {"textFormat": {"fontSize": FONT, "bold": True}},
                                    ["textFormat"]))
    for column, pixels in FIXED.get(title, {}).items():
        requests.append(cell_format(area(sheet_id, column, first_row=1),
                                    {"wrapStrategy": "WRAP"}, ["wrapStrategy"]))
        requests.append({"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                      "startIndex": column, "endIndex": column + 1},
            "properties": {"pixelSize": pixels}, "fields": "pixelSize"}})
    # формулы без разделителей аргументов, поэтому не зависят от языка таблицы;
    # каждое следующее правило встаёт выше предыдущих: остаток важнее полос
    rules = [(area(sheet_id, 0, width, 1), '=($A2<>"")*ISEVEN(ROW())', STRIPE)]
    if title in REMAINDER:
        letter = REMAINDER[title]
        target = area(sheet_id, ord(letter) - ord("A"), first_row=1)
        rules += [(target, f'=($A2<>"")*(${letter}2*100>=1)', RED),
                  (target, f'=($A2<>"")*(${letter}2*100<1)', GREEN)]
    requests += [rule(*r) for r in rules if r[1] not in existing_formulas]
    return requests + fit_requests(title, sheet_id)
