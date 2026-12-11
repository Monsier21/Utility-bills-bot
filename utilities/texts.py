"""Все тексты для арендаторов и черновик для владельца."""
from decimal import Decimal

MONTHS = [("Січень", "Январь"), ("Лютий", "Февраль"), ("Березень", "Март"),
          ("Квітень", "Апрель"), ("Травень", "Май"), ("Червень", "Июнь"),
          ("Липень", "Июль"), ("Серпень", "Август"), ("Вересень", "Сентябрь"),
          ("Жовтень", "Октябрь"), ("Листопад", "Ноябрь"), ("Грудень", "Декабрь")]
NAMES = {"heat": "Тепло", "heat_fee": "Обслуж. тепло", "water": "Вода", "power": "Свет",
         "house": "Жилсервис", "intercom": "Домофон", "gas": "Газ"}


def num(value) -> str:
    """Как в таблице владельца: 756 / 5,8 / 252,23."""
    text = f"{Decimal(value):.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def month_name(month: int) -> str:
    uk, ru = MONTHS[month - 1]
    return f"{uk} ({ru})"


def utilities_of(record) -> Decimal:
    return sum((Decimal(v) for v in record["amounts"].values()), Decimal(0))


def total_of(record) -> Decimal:
    return utilities_of(record) + Decimal(record["rent"])


def paid_of(record) -> Decimal:
    return sum((Decimal(p["amount"]) for p in record.get("payments", [])), Decimal(0))


def left_of(record) -> Decimal:
    return total_of(record) - paid_of(record)


def tenant_message(r) -> str:
    pay, bill = month_name(r["pay_month"]), month_name(r["bill_month"])
    lines = [f"‼️ {pay}", f"{r['pay_month']:02d}.{r['pay_year']}", "-" * 30]
    lines += [f"{NAMES[k]} | {num(r['amounts'][k])} грн" for k in NAMES]
    lines += [f"Всего коммуналка за {bill} | {num(utilities_of(r))} грн",
              f"Аренда за {pay} | {num(r['rent'])} грн",
              f"Итого | {num(total_of(r))} грн"]
    return "\n".join(lines)


def payment_message(r, amount: Decimal) -> str:
    """r уже содержит этот платёж."""
    pay = month_name(r["pay_month"])
    left = left_of(r)
    if left > 0:
        return "\n".join([f"✅ Получил частичную оплату {num(amount)} за {pay}",
                          f"- Всего к оплате {num(total_of(r))}",
                          f"- Остаток {num(left)}"])
    lines = [f"✅ Получил оплату {num(amount)} за {pay}"]
    if len(r["payments"]) > 1:
        lines.append(f"- Оплачено полностью {num(total_of(r))}")
    lines += [f"- Коммуналка {num(utilities_of(r))} за {month_name(r['bill_month'])}",
              f"- Аренда {num(r['rent'])} за {pay}"]
    return "\n".join(lines)


def draft_message(r, reminders) -> str:
    lines = [f"ЧЕРНОВИК: квитанции за {month_name(r['bill_month'])}, "
             f"расчёт за {month_name(r['pay_month'])} {r['pay_year']}", ""]
    for key, title in NAMES.items():
        mark = " ✏️" if key in r.get("edited", []) else ""
        lines.append(f"{title}: {num(r['amounts'][key])}{mark}")
    lines += ["", f"Коммуналка: {num(utilities_of(r))}", f"Аренда: {num(r['rent'])}",
              f"Итого: {num(total_of(r))}", f"Долг по квитанциям (только тебе): {num(r['debt'])}"]
    if r["warnings"]:
        lines += ["", "⚠️ Проверить:"] + [f"• {w}" for w in r["warnings"]]
    if r.get("checks"):
        lines += ["", "🔎 Проверки:"] + [f"• {c}" for c in r["checks"]]
    if r["notes"]:
        lines += ["", "ℹ️ К сведению:"] + [f"• {n}" for n in r["notes"]]
    if reminders:
        lines += ["", "💰 Арендаторы не доплатили (в их сообщение не добавляется):"] + reminders
    return "\n".join(lines)
