"""Проверки по истории. Только сравнения чисел, причин бот не придумывает."""
from decimal import Decimal, ROUND_HALF_UP

from .texts import num

USAGE_UNITS = ("м³", "кВт·ч", "Гкал")


def value(item, field):
    text = str((item or {}).get(field, "")).strip()
    return Decimal(text) if text else None


def precise(number) -> str:
    """Тарифы и объёмы: без округления до копеек."""
    text = f"{number:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def previous_month(key):
    year, month = map(int, key.split("-"))
    return f"{year - (month == 1)}-{(month - 2) % 12 + 1:02d}"


def check(readings, history, bill_key, percent, min_money):
    """history: {(месяц квитанции, услуга): строка}. Возвращает список текстов."""
    found = []
    prev = previous_month(bill_key)
    year_ago = f"{int(bill_key[:4]) - 1}{bill_key[4:]}"
    for item in readings:
        name, unit = item["name"], item.get("unit", "")
        tariff, volume = value(item, "tariff"), value(item, "volume")
        start, end = value(item, "start"), value(item, "end")

        earlier = sorted((month, row) for (month, service), row in history.items()
                         if service == name and month < bill_key
                         and value(row, "tariff") is not None)
        if tariff is not None and earlier and value(earlier[-1][1], "tariff") != tariff:
            found.append(f"{name}: тариф изменился {precise(value(earlier[-1][1], 'tariff'))} "
                         f"→ {precise(tariff)}")

        if volume is not None and tariff is not None and unit in USAGE_UNITS:
            for month, label in ((prev, "прошлым месяцем"),
                                 (year_ago, "тем же месяцем год назад")):
                base = value(history.get((month, name)), "volume")
                if base is None:
                    continue
                extra = (volume - base) * tariff
                if volume > base and volume * 100 >= base * (100 + percent) and extra >= min_money:
                    found.append(f"{name}: расход вырос по сравнению с {label}: "
                                 f"{precise(base)} → {precise(volume)} {unit}, это примерно "
                                 f"+{num(extra.quantize(Decimal('0.01'), ROUND_HALF_UP))} грн")

        before = value(history.get((prev, name)), "end")
        if start is not None and before is not None and start != before:
            found.append(f"{name}: разрыв в показаниях. В прошлый раз конец был "
                         f"{precise(before)}, а сейчас начало {precise(start)}")
        if start is not None and end is not None:
            if end < start:
                found.append(f"{name}: конечные показания меньше начальных")
            elif volume is not None and end - start != volume:
                found.append(f"{name}: по показаниям {precise(end - start)} {unit}, "
                             f"а в квитанции объём {precise(volume)}")
            recalc = value(item, "recalc") or Decimal(0)
            if tariff and recalc >= min_money:
                units = recalc / tariff
                shown = precise(units) if units == units.to_integral_value() \
                    else "около " + precise(units.quantize(Decimal("0.1"), ROUND_HALF_UP))
                found.append(f"{name}: кроме расхода по счётчику добавлено {num(recalc)} грн "
                             f"(по тарифу это {shown} {unit}). Проверь причину у поставщика")

        penalty = value(item, "penalty")
        if penalty:
            found.append(f"{name}: начислена пеня {num(penalty)} грн")
    return found
