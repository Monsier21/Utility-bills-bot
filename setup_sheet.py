"""Одноразовая подготовка пустой Google-таблицы: python setup_sheet.py"""
import sys

from utilities.config import load_env, open_book
from utilities.setup import prepare
from utilities.sheets import Ledger, LedgerError

try:
    book = open_book(load_env())
    prepare(book)
    rent, intercom = Ledger(book).settings()
    Ledger(book).months()
except LedgerError as error:
    sys.exit(f"СТОП: {error}")
print(f"Таблица готова. Аренда: {rent}, домофон: {intercom}")
