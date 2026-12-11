"""Тонкая обёртка над gspread. Все сбои превращаются в LedgerError без секретов."""
import functools
from pathlib import Path

import gspread
from gspread.utils import DateTimeOption, ValueInputOption, ValueRenderOption

from .analytics import (SECTIONS, TRASH, chart_requests, format_requests, old_chart_moves,
                        own_charts, year_rule)
from .design import (DEPENDENTS, design_requests, fit_requests, pad_requests,
                     tab_order_requests)
from .sheets import HEADS, LedgerError

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def forgetting(method):
    """После ошибки забываем найденные листы: вкладку могли пересоздать."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Exception:
            self._sheets.clear()
            raise
    return guarded(wrapper)


def guarded(method):
    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except LedgerError:
            raise
        except gspread.exceptions.WorksheetNotFound as error:
            raise LedgerError(f"Нет листа «{error}». Запускался ли setup_sheet.py?") from None
        except gspread.exceptions.SpreadsheetNotFound:
            raise LedgerError("Таблица не найдена. Проверь SHEET_ID и доступ") from None
        except PermissionError:
            raise LedgerError("Нет доступа к таблице. Открыт ли доступ «Редактор» для "
                              "email сервисного аккаунта и включён ли Google Sheets API?") from None
        except gspread.exceptions.APIError as error:
            raise LedgerError(f"Google отклонил запрос: {error}") from None
        except Exception as error:
            raise LedgerError(f"Нет связи с Google или неверный ключ "
                              f"({type(error).__name__})") from None
    return wrapper


class GoogleBook:
    @guarded
    def __init__(self, key_file, sheet_id):
        if not Path(key_file).is_file():
            raise LedgerError(f"Нет файла ключа: {key_file}")
        client = gspread.service_account(filename=key_file, scopes=SCOPES)
        client.set_timeout(30)
        self.spreadsheet = client.open_by_key(sheet_id)
        self._sheets = {}
        self._dirty = set()  # листы, где после записи нужно подогнать ширину

    @property
    def url(self):
        return f"https://docs.google.com/spreadsheets/d/{self.spreadsheet.id}"

    def _sheet(self, title):  # поиск листа - тоже запрос к Google, поэтому запоминаем
        if title not in self._sheets:
            self._sheets[title] = self.spreadsheet.worksheet(title)
        return self._sheets[title]

    @guarded
    def titles(self):
        return [w.title for w in self.spreadsheet.worksheets()]

    @forgetting
    def read(self, title):
        return self._sheet(title).get_all_values(
            value_render_option=ValueRenderOption.unformatted,
            date_time_render_option=DateTimeOption.formatted_string)

    def write(self, title, row, column, values, formula=False):
        self.write_rows(title, row, column, [values], formula)

    @forgetting
    def write_rows(self, title, row, column, rows, formula=False):
        sheet = self._sheet(title)
        last = row + len(rows) - 1
        if last > sheet.row_count:
            sheet.add_rows(last - sheet.row_count + 100)
        option = ValueInputOption.user_entered if formula else ValueInputOption.raw
        sheet.update(rows, f"{column}{row}", value_input_option=option)
        self._dirty.update([title, *DEPENDENTS.get(title, [])])

    @guarded
    def create(self, title, columns):
        self.spreadsheet.add_worksheet(title, rows=500, cols=columns)

    @guarded
    def prepare_locale(self):
        self.spreadsheet.update_locale("uk_UA")  # формулы с разделителем «;»

    @forgetting
    def style(self, title, ranges, fmt):
        self._sheet(title).format(ranges, fmt)

    @forgetting
    def design(self, titles):
        """Оформление всех листов бота: один запрос на чтение и один на запись."""
        sheets = {s["properties"]["title"]: s
                  for s in self.spreadsheet.fetch_sheet_metadata()["sheets"]}
        requests = []
        for title in titles:
            existing = {v.get("userEnteredValue")
                        for r in sheets[title].get("conditionalFormats", [])
                        for v in r.get("booleanRule", {}).get("condition", {}).get("values", [])}
            requests += design_requests(title, sheets[title]["properties"]["sheetId"], existing)
        self.spreadsheet.batch_update({"requests": requests})
        self._pad(titles)
        self._dirty.clear()

    @forgetting
    def design_analytics(self, title):
        sheets = {s["properties"]["title"]: s
                  for s in self.spreadsheet.fetch_sheet_metadata()["sheets"]}
        sheet = sheets[title]
        number = sheet["properties"]["sheetId"]
        specs = [(c["chartId"], c["spec"]) for c in sheet.get("charts", [])]
        charts = [(number_, spec.get("title")) for number_, spec in specs]
        existing = own_charts(specs)
        # безымянный и неопознанный график: возможно наш без метки, копии не плодим
        if len(existing) < len(SECTIONS) and any(
                not spec.get("title") and number_ not in existing.values()
                for number_, spec in specs):
            raise LedgerError(f"На листе «{title}» есть график без названия, который бот "
                              "не узнаёт. Графики не менялись, пришли это сообщение.")
        if old_chart_moves(charts, 0):
            trash = sheets[TRASH]["properties"]["sheetId"] if TRASH in sheets \
                else self.spreadsheet.add_worksheet(TRASH, rows=200, cols=10).id
            # отдельным запросом: если Google откажет, новые графики не создаются
            self.spreadsheet.batch_update({"requests": old_chart_moves(charts, trash)})
        rule = year_rule(number, sheet.get("conditionalFormats", []))
        self.spreadsheet.batch_update({"requests": format_requests(number) + [rule]
                                       + chart_requests(number, existing)})

    @forgetting
    def order_tabs(self, order, last):
        sheets = [(s["properties"]["sheetId"], s["properties"]["title"])
                  for s in self.spreadsheet.fetch_sheet_metadata()["sheets"]]
        self.spreadsheet.batch_update({"requests": tab_order_requests(sheets, order, last)})

    def _pad(self, titles):
        found = self.spreadsheet.fetch_sheet_metadata(params={
            "includeGridData": "true", "ranges": [f"'{t}'" for t in titles],
            "fields": "sheets(properties(title,sheetId),data(columnMetadata(pixelSize)))"})
        requests = []
        for sheet in found["sheets"]:
            widths = [c["pixelSize"] for c in sheet["data"][0]["columnMetadata"]]
            requests += pad_requests(sheet["properties"]["title"],
                                     sheet["properties"]["sheetId"], widths)
        self.spreadsheet.batch_update({"requests": requests})

    @forgetting
    def tidy(self):
        """Подгоняет ширину в изменённых листах одним запросом."""
        titles = sorted(t for t in self._dirty if t in HEADS)
        if titles:
            self.spreadsheet.batch_update({"requests": [
                r for t in titles for r in fit_requests(t, self._sheet(t).id)]})
            self._pad(titles)
        self._dirty.clear()
