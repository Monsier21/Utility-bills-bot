"""Запуск бота: python main.py (настройки в файле .env рядом)."""
import sys
import time
import traceback

from utilities.bot import Bot
from utilities.config import ROOT, load_env, open_book
from utilities.runtime import LogStream, acquire_lock, file_logger
from utilities.sheets import Ledger, LedgerError
from utilities.store import Store
from utilities.telegram import Api, TelegramError

def step(bot, api):
    bot.flush()
    for update in api.updates(bot.data["offset"]):
        try:
            bot.handle(update)
        except TelegramError:
            raise  # не скачался файл: offset не сдвигаем и повторим позже
        except Exception:
            traceback.print_exc()
            if bot.owner:
                bot.say("⛔ Внутренняя ошибка. Проверь /pay перед повтором.")
        bot.data["offset"] = update["update_id"] + 1
        bot.store.save()
        bot.flush()


def connect_ledger(env, opener=open_book, wait=time.sleep):
    """После включения ПК сеть может быть ещё не готова: ждём, а не падаем."""
    while True:
        try:
            ledger = Ledger(opener(env))
            ledger.settings()
            ledger.months()
            return ledger
        except LedgerError as error:
            print(f"Таблица: {error}. Повторю через минуту.", flush=True)
            wait(60)


def run(bot, api):
    while True:
        try:
            step(bot, api)
            bot.tick()
            bot.flush()
        except TelegramError as error:
            if error.code == 401:
                sys.exit("Неверный BOT_TOKEN.")
            if error.code == 409:
                print("Этим токеном уже пользуется другая программа.")
            else:
                print(error)
            time.sleep(10)
        except Exception:
            traceback.print_exc()
            time.sleep(30)


def main():
    if "--background" in sys.argv or sys.stdout is None:
        sys.stdout = sys.stderr = LogStream(file_logger(ROOT / "data" / "bot.log"))
    lock = acquire_lock(ROOT / "data" / "bot.lock")
    if lock is None:
        print("Бот уже работает, вторую копию не запускаю.")
        return
    try:
        env = load_env()
        if not env.get("BOT_TOKEN"):
            sys.exit("В .env не заполнен BOT_TOKEN.")
        api = Api(env["BOT_TOKEN"])
        owner = int(env["OWNER_ID"]) if env.get("OWNER_ID") else None
        ledger = connect_ledger(env)
        store = Store(ROOT / "data" / "state.json")
        backup = store.retire_trial()
        if backup:
            print(f"Пробные записи сохранены в копию: {backup.name}")
        bot = Bot(api, store, owner, ledger)
        bot.install_menu()
        print("Бот запущен. Остановить: Ctrl+C", flush=True)
        run(bot, api)
    except KeyboardInterrupt:
        pass
    except SystemExit as stop:
        print(stop)  # причина остановки должна попасть в журнал
        raise SystemExit(1) from None
    except Exception:
        traceback.print_exc()
        raise SystemExit(1) from None
    finally:
        lock.close()


if __name__ == "__main__":
    main()
