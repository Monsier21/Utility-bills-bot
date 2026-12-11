"""Расчёт платёжки. Только Decimal, без округлений «на глаз»."""
import re
from dataclasses import asdict, dataclass
from decimal import Decimal

from .models import BillError

ZERO = Decimal("0.00")


def ru(text: str) -> str:
    """Суммы в предупреждениях пишем с запятой."""
    return re.sub(r"(?<=\d)\.(?=\d)", ",", text)


SERVICES = ["heat", "heat_fee", "water", "power", "house", "intercom", "gas"]
KINDS = {"erc": "ЕРЦ (вода, тепло, Жилсервис)", "power": "свет", "gas": "газ"}


@dataclass
class Result:
    bill_year: int
    bill_month: int
    pay_year: int          # месяц аренды = следующий после квитанций
    pay_month: int
    amounts: dict          # что платят арендаторы, по услугам
    utilities: Decimal
    rent: Decimal
    total: Decimal
    debt: Decimal          # только для владельца
    warnings: list         # нужно проверить
    notes: list            # просто к сведению
    readings: list         # строки для листа истории
    dues: dict             # сколько владельцу платить поставщикам («до сплати» как есть)


def calculate(bills, rent: Decimal, intercom: Decimal) -> Result:
    kinds = [b.kind for b in bills]
    missing = [KINDS[k] for k in KINDS if k not in kinds]
    if missing:
        raise BillError("Не хватает квитанции: " + ", ".join(missing))
    if len(kinds) != len(set(kinds)):
        raise BillError("Одна и та же квитанция прислана дважды")
    periods = {(b.year, b.month) for b in bills}
    if len(periods) != 1:
        raise BillError("Квитанции за разные месяцы: " + ", ".join(
            f"{KINDS[b.kind]} {b.month:02d}.{b.year}" for b in bills))
    year, month = periods.pop()

    amounts = {s: ZERO for s in SERVICES}
    amounts["intercom"] = intercom
    dues = {s: ZERO for s in SERVICES}
    dues["intercom"] = intercom
    debt, warnings, notes = ZERO, [], []
    warnings += [p for b in bills for p in b.problems]
    for c in (c for b in bills for c in b.charges):
        unpaid = max(c.opening - c.paid, ZERO)
        gap = c.due - (c.opening + c.accrued + c.recalc - c.paid)
        tenant = c.due
        dues[c.service] += c.due
        if gap:
            warnings.append(f"{c.name}: «до сплати» {c.due} отличается от расчёта "
                            f"по строкам на {gap:+}")
        if unpaid:
            debt += unpaid
            if not gap and c.due >= unpaid:
                tenant = c.due - unpaid
                warnings.append(f"{c.name}: долг {unpaid} вычтен из суммы арендаторов "
                                f"({c.due} → {tenant})")
            else:
                warnings.append(f"{c.name}: есть долг {unpaid}, но неясно, входит ли он "
                                f"в {c.due}. Проверь сумму вручную")
        if c.paid > max(c.opening, ZERO) or c.opening < 0:
            warnings.append(f"{c.name}: похоже на переплату (на начало {c.opening}, "
                            f"оплачено {c.paid}). Проверь сумму вручную")
        if tenant < 0:
            warnings.append(f"{c.name}: отрицательная сумма {tenant}. Проверь вручную")
        if c.recalc:
            notes.append(f"{c.name}: перерасчёт/корректировка {c.recalc:+}")
        amounts[c.service] += tenant

    utilities = sum(amounts.values(), ZERO)
    return Result(year, month, year + (month == 12), month % 12 + 1, amounts,
                  utilities, rent, utilities + rent, debt,
                  [ru(w) for w in warnings], [ru(n) for n in notes],
                  [{k: str(v) for k, v in asdict(charge).items()}
                   for b in bills for charge in b.charges], dues)
