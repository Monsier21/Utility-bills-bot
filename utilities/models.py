from dataclasses import dataclass, field
from decimal import Decimal


class BillError(Exception):
    """Квитанцию нельзя надёжно разобрать: расчёт останавливается."""


@dataclass
class Charge:
    """Одна строка квитанции в том виде, как она напечатана."""
    service: str          # heat, heat_fee, water, power, house, gas
    name: str
    opening: Decimal      # долг на начало (минус = переплата)
    accrued: Decimal
    recalc: Decimal
    paid: Decimal
    due: Decimal          # «до сплати»
    # для истории; пусто, если в квитанции этого нет
    start: str = ""       # показания
    end: str = ""
    volume: str = ""
    unit: str = ""
    tariff: str = ""
    penalty: str = ""


@dataclass
class Bill:
    kind: str             # erc, power, gas
    year: int
    month: int
    charges: list = field(default_factory=list)
    problems: list = field(default_factory=list)  # что не прочиталось для истории
    pay_until: str = ""   # срок оплаты ISO, если он напечатан в квитанции
