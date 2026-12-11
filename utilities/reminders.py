"""Напоминания владельцу. Бот напоминает о действии; куда и как передавать, не подсказывает."""
import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from . import texts
from .owner import bill_title, due_left, keyboard
from .sheets import LEASE, SETTINGS, LedgerError

METERS = {"meter_water": "воды", "meter_gas": "газа", "meter_power": "света"}


@dataclass
class Event:
    rid: str       # один повод напомнить, без двоеточий (идёт в кнопку)
    slots: list    # дни, когда о нём напоминать
    text: str
    title: str     # строка для /reminders


def parse_date(value, where):
    try:
        return datetime.strptime(str(value).strip(), "%d.%m.%Y").date()
    except ValueError:
        raise LedgerError(f"{where}: нужна дата вида 31.12.2026, а там «{value}»") from None


def read_config(raw):
    """raw: {ключ: (ячейка, значение)}. Пусто или 0 = напоминание выключено."""
    config = {}
    for key, (where, value) in raw.items():
        text = str(value).strip()
        if key in METERS:
            config[key] = parse_date(text, where) if text else None
            continue
        if text.endswith(".0"):
            text = text[:-2]
        if key.endswith("_list"):
            if not re.fullmatch(r"(\d{1,3}([;, ]+\d{1,3})*)?", text):
                raise LedgerError(f"{where}: нужны числа через «;», например 30; 7")
            config[key] = [int(x) for x in re.findall(r"\d+", text) if int(x)]
        else:
            low, high = (0, 23) if key == "hour" else (0, 31)
            if text and not (text.isdigit() and low <= int(text) <= high):
                raise LedgerError(f"{where}: нужно число от {low} до {high}, а там «{value}»")
            config[key] = int(text) if text else (10 if key == "hour" else 0)
    return config


def shift(year, month, by):
    index = year * 12 + month - 1 + by
    return index // 12, index % 12 + 1


def day_in(year, month, day):
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def monthly_events(c, year, month, months, preview):
    key, found = f"{year}-{month:02d}", []

    def add(kind, days, text, title):
        slots = sorted({day_in(year, month, d) for d in days if d})
        if slots:
            found.append(Event(f"{kind}_{key}", slots, text, title))

    if c["gas"]:
        add("gas", [c["gas"], c["gas_repeat"]], "🔥 Передай показания газа.",
            "показания газа (повтор, если не нажать «Сделал»)")
    add("power", [c["power"]], "💡 Передай показания света.", "показания света")
    add("water", [c["water"]], "💧 Передай показания воды.", "показания воды")
    if preview or key not in months:
        add("upload", [c["upload"]],
            f"📄 Пришли мне квитанции: расчёта за {texts.month_name(month)} {year} ещё нет.",
            "загрузить квитанции, если нет расчёта")
    unpaid = [(k, texts.left_of(r)) for k, r in sorted(months.items())
              if k <= key and texts.left_of(r) > 0]
    if (preview or unpaid) and c["tenants"]:
        every = c["tenants_every"]
        last = calendar.monthrange(year, month)[1]
        days = range(c["tenants"], last + 1, every) if every else [c["tenants"]]
        lines = [f"• {texts.month_name(int(k[5:]))} {k[:4]}: {texts.num(v)}" for k, v in unpaid]
        add("tenants", days, "\n".join(["💰 Нет полной оплаты от арендаторов:", *lines,
                                        "Отметить оплату: /pay"]),
            "оплата от арендаторов, если не оплачено")
    return found


def due_events(c, dues, due_dates):
    unpaid = {}
    for (key, name), item in sorted(dues.items()):
        if due_left(item) > 0:
            unpaid.setdefault(key, []).append((name, due_left(item)))
    found = []
    for key, items in unpaid.items():
        year, month = shift(int(key[:4]), int(key[5:]), 1)  # платят в следующем месяце
        slots = set()
        for name, _ in items:
            until = due_dates.get(key) if name == "Свет" else None
            if until and c["providers"]:
                slots.add(date.fromisoformat(until) - timedelta(days=c["providers_before"]))
            elif c["providers"]:
                slots.add(day_in(year, month, c["providers"]))
        if not slots:
            continue
        lines = [f"• {name}: {texts.num(left)}" for name, left in items]
        if due_dates.get(key) and any(name == "Свет" for name, _ in items):
            until = date.fromisoformat(due_dates[key])
            lines.append(f"За свет по квитанции: до {until:%d.%m.%Y}")
        found.append(Event(f"dues_{key}", sorted(slots), "\n".join(
            [f"🏦 Не оплачено поставщикам за {bill_title(key)}:", *lines,
             "Отметить оплату: /bills"]), f"оплата поставщикам за {key[5:]}.{key[:4]}"))
    return found


def date_events(c, lease_end):
    found = []

    def add(kind, target, before, text, title):
        slots = sorted({target - timedelta(days=d) for d in before})
        if slots:
            found.append(Event(f"{kind}_{target.isoformat()}", slots,
                               f"{text} {target:%d.%m.%Y}.", f"{title} {target:%d.%m.%Y}"))

    if lease_end:
        add("lease", lease_end, c["lease_before_list"], "📝 Договор аренды заканчивается",
            "скоро конец договора")
    for key, what in METERS.items():
        if c[key]:
            add(key.replace("_", ""), c[key], c["meter_before_list"],
                f"🔧 Подходит срок поверки счётчика {what}:", f"поверка счётчика {what}")
    return found


class Reminders:
    """Часть бота. Нужны say, data, store, ledger, now."""
    _checked = None

    def reminder_state(self):
        state = self.data.setdefault("reminders", {})
        # при первом запуске прошлые даты не присылаем пачкой
        state.setdefault("since", self.now().date().isoformat())
        for name in ("sent", "snooze"):
            state.setdefault(name, {})
        state.setdefault("done", [])
        return state

    def events(self, preview=False):
        now = self.now()
        config = read_config(self.ledger.reminder_settings())
        months, state = self.ledger.months(), self.reminder_state()
        found = []
        for by in ((0, 1, 2) if preview else (-1, 0)):
            batch = monthly_events(config, *shift(now.year, now.month, by), months, preview)
            if by == -1:  # из прошлого месяца только отложенное на завтра
                batch = [e for e in batch if e.rid in state["snooze"]]
            found += batch
        lease = self.ledger.lease_end()
        end = parse_date(lease[1], lease[0]) if lease else None
        found += due_events(config, self.ledger.dues(), self.data.get("due_dates", {}))
        found += date_events(config, end)
        return config, found

    def tick(self):
        """Вызывается постоянно; таблицу читает не чаще раза в час."""
        if self.owner is None:
            return
        now = self.now()
        self.reminder_state()
        if self._checked == (now.date(), now.hour):
            return
        new_day = not self._checked or self._checked[0] != now.date()
        self._checked = (now.date(), now.hour)
        if new_day:  # раз в день подхватываем ручные правки таблицы в «Аналитику»
            self.ledger.changed = True
            self.ledger.tidy()
        try:
            self.send_due_reminders(now)
        except LedgerError as error:
            state = self.reminder_state()
            if state.get("error_day") != now.date().isoformat():
                state["error_day"] = now.date().isoformat()
                self.say(f"⚠️ Напоминания не проверены: {error}")
        self.store.save()

    def send_due_reminders(self, now):
        config, events = self.events()
        state = self.reminder_state()
        since = date.fromisoformat(state["since"])

        def reached(day):
            return now >= datetime.combine(day, time(config["hour"]), now.tzinfo)

        for event in events:
            if event.rid in state["done"]:
                continue
            past = [s for s in event.slots if s >= since and reached(s)]
            latest = past[-1].isoformat() if past else None
            later = state["snooze"].get(event.rid)
            if later:
                if not reached(date.fromisoformat(later)):
                    continue
                del state["snooze"][event.rid]
            elif not latest or state["sent"].get(event.rid) == latest:
                continue
            if latest:  # пропущенные дни дают одно сообщение, а не пачку
                state["sent"][event.rid] = latest
            self.say(event.text, keyboard([("✅ Сделал", f"rdone:{event.rid}"),
                                           ("⏰ Напомнить завтра", f"rlater:{event.rid}")]))
        old = (now.date() - timedelta(days=7)).isoformat()
        state["snooze"] = {k: v for k, v in state["snooze"].items() if v >= old}

    def reminder_button(self, action, rid):
        state = self.reminder_state()
        if action == "rlater":
            tomorrow = self.now().date() + timedelta(days=1)
            state["snooze"][rid] = tomorrow.isoformat()
            if rid in state["done"]:
                state["done"].remove(rid)
            return self.say(f"⏰ Напомню {tomorrow:%d.%m.%Y}.")
        state["snooze"].pop(rid, None)
        if rid.startswith("gas_") and rid not in state["done"]:
            state["done"].append(rid)  # отменяет повтор в этом месяце
        extra = " Саму оплату эта кнопка не записывает: /pay или /bills." \
            if rid.startswith(("tenants_", "dues_")) else ""
        self.say("👍 Отметил." + extra)

    def upcoming_reminders(self):
        """(час, [(дата, название)]) по возрастанию даты."""
        config, events = self.events(preview=True)
        today, hour = self.now().date(), config["hour"]
        upcoming, seen = [], set()
        for event in events:
            kind = event.rid.rsplit("_", 1)[0]
            future = [s for s in event.slots if s > today
                      or (s == today and self.now().hour < hour)]
            if future and (kind not in seen or kind == "dues"):
                seen.add(kind)
                upcoming.append((future[0], event.title))
        return hour, sorted(upcoming)

    def list_reminders(self):
        hour, upcoming = self.upcoming_reminders()
        if not upcoming:
            return self.say(f"Ближайших напоминаний нет. Даты: лист «{SETTINGS}», "
                            f"конец договора: лист «{LEASE}».")
        lines = [f"• {day:%d.%m.%Y}: {title}" for day, title in upcoming]
        self.say("\n".join([f"Ближайшие напоминания (в {hour}:00, пока включён ПК):", *lines,
                            "", f"Даты меняются в листе «{SETTINGS}»."]))
