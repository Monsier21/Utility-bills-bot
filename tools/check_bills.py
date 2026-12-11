"""Проверка расчёта без Telegram и без таблицы.

    python tools/check_bills.py erc.pdf power.pdf gas.html --rent 9000 --intercom 65

Запускать из корня проекта. Для пробы можно взять файлы из tests/fixtures.
"""
import argparse
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utilities.calc import calculate  # noqa: E402
from utilities.models import BillError  # noqa: E402
from utilities.parsers import parse_file  # noqa: E402

NAMES = {"heat": "Тепло", "heat_fee": "Обслуж. тепло", "water": "Вода", "power": "Свет",
         "house": "Жилсервис", "intercom": "Домофон", "gas": "Газ"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs=3, type=Path, metavar="FILE",
                        help="три квитанции за один месяц: ЕРЦ (PDF), свет (PDF), газ (HTML)")
    parser.add_argument("--rent", type=Decimal, default=Decimal("0"), help="аренда за месяц")
    parser.add_argument("--intercom", type=Decimal, default=Decimal("0"), help="домофон за месяц")
    args = parser.parse_args(argv)
    try:
        r = calculate([parse_file(p.read_bytes()) for p in args.files],
                      rent=args.rent, intercom=args.intercom)
    except (BillError, OSError) as error:
        sys.exit(f"СТОП: {error}")
    print(f"Квитанции за {r.bill_month:02d}.{r.bill_year}, "
          f"расчёт за {r.pay_month:02d}.{r.pay_year}")
    for key, value in r.amounts.items():
        print(f"  {NAMES[key]}: {value}")
    print(f"Коммуналка: {r.utilities}\nАренда: {r.rent}\nИтого: {r.total}")
    print(f"Долг (только для владельца): {r.debt}")
    for title, lines in (("Проверить", r.warnings), ("К сведению", r.notes)):
        if lines:
            print(title + ":\n" + "\n".join("  - " + x for x in lines))


if __name__ == "__main__":
    main()
