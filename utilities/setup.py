from .analytics import ANALYTICS, MARKER, TRASH
from .sheets import (DATA, DEFAULTS, DUE_PAYS, DUES, EXPENSES, HEADS, HISTORY, LEASE,
                     LEASE_ROWS, MONEY, NOTES, PAYMENTS, READINGS, REMINDER_SETTINGS, SETTINGS,
                     Ledger, LedgerError)


# сначала то, что открываешь чаще; журналы бота в конце
TAB_ORDER = [DATA, ANALYTICS, DUES, EXPENSES, READINGS, NOTES, LEASE, SETTINGS, PAYMENTS,
             DUE_PAYS, HISTORY]


def prepare(book):
    """Создаёт недостающие листы. Существующие данные не меняет и не удаляет."""
    existing = book.titles()
    # сначала проверяем всё, чтобы не изменить чужую таблицу наполовину
    for title, head in HEADS.items():
        if title in existing:
            rows = book.read(title)
            if any(any(str(c).strip() for c in r) for r in rows) and \
                    [str(c) for c in rows[0][:len(head)]] != head:
                raise LedgerError(f"Лист «{title}» уже занят другими данными. "
                                  "Нужна новая пустая таблица")
    if ANALYTICS in existing:
        rows = book.read(ANALYTICS)
        if any(any(str(c).strip() for c in r) for r in rows) and \
                str((rows[0] or [""])[0]) != MARKER:
            raise LedgerError(f"Лист «{ANALYTICS}» уже занят другими данными. "
                              "Переименуй его и запусти снова")
    book.prepare_locale()
    for title, head in HEADS.items():
        if title not in existing:
            book.create(title, len(head))
        rows = book.read(title)
        if not any(any(str(c).strip() for c in r) for r in rows):
            book.write(title, 1, "A", head)
            if title == SETTINGS:
                book.write_rows(title, 2, "A", DEFAULTS)  # одним запросом
            elif title == LEASE:
                book.write_rows(title, 2, "A", LEASE_ROWS)
        elif title == SETTINGS:  # новые настройки дописываем снизу, старые не трогаем
            names = {str(r[0]).strip() for r in rows if r}
            missing = [row for row in DEFAULTS if row[0] not in names]
            if missing:
                book.write_rows(title, len(rows) + 1, "A", missing)
    text, money = {"numberFormat": {"type": "TEXT"}}, MONEY
    book.style(DATA, ["A2:B"], text)
    book.style(DATA, ["C2:N", "P2:P"], money)
    book.style(PAYMENTS, ["A2:B", "D2:D"], text)
    book.style(PAYMENTS, ["C2:C"], money)
    book.style(READINGS, ["A2:B"], text)
    book.style(NOTES, ["A2:C"], text)
    # даты и списки «30; 7», введённые вручную, остаются текстом
    first = next(n for n, row in enumerate(book.read(SETTINGS), start=1)
                 if row and row[0] == REMINDER_SETTINGS["lease_before_list"][0])
    book.style(SETTINGS, [f"B{first}:B{first + 4}"], text)
    book.style(DUES, ["A2:B", "F2:F"], text)
    book.style(DUES, ["C2:E"], money)
    book.style(DUE_PAYS, ["A2:C", "E2:E"], text)
    book.style(DUE_PAYS, ["D2:D"], money)
    book.style(EXPENSES, ["A2:A", "C2:E"], text)
    book.style(EXPENSES, ["B2:B"], money)
    book.style(LEASE, ["B2:B"], text)
    book.design(list(HEADS))  # в конце: ширина считается по готовому содержимому
    if ANALYTICS not in existing:
        book.create(ANALYTICS, 26)  # справа от таблиц нужно место под графики
    try:
        Ledger(book).refresh_analytics()
    except LedgerError as error:
        if ANALYTICS not in existing:
            raise
        print(f"Аналитика не пересчитана: {error}")
    book.design_analytics(ANALYTICS)
    book.order_tabs(TAB_ORDER, TRASH)
