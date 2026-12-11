"""Управление автозапуском: python autostart.py install | status | stop | start"""
import getpass
import os
import subprocess
import sys
import time
from xml.sax.saxutils import escape

from utilities.config import ROOT
from utilities.runtime import acquire_lock

TASK = "UtilitiesBot"


def task_xml(user, root):
    python = root / ".venv" / "Scripts" / "pythonw.exe"
    # повтор каждые 10 минут поднимает упавший бот; IgnoreNew не даёт второй копии
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <LogonTrigger>
      <Repetition>
        <Interval>PT10M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <Enabled>true</Enabled>
      <UserId>{escape(user)}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(python))}</Command>
      <Arguments>main.py --background</Arguments>
      <WorkingDirectory>{escape(str(root))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def schtasks(*args):
    result = subprocess.run(["schtasks", *args], capture_output=True)
    raw = result.stdout if result.returncode == 0 else result.stderr
    encoding = "utf-16" if b"\x00" in raw else "oem"
    return result.returncode, raw.decode(encoding, errors="replace").strip()


def must(*args):
    code, text = schtasks(*args)
    if code:
        sys.exit(f"Планировщик не выполнил команду: {text}")


def exists():
    return schtasks("/Query", "/TN", TASK)[0] == 0


def running():
    lock = acquire_lock(ROOT / "data" / "bot.lock")
    if lock:
        lock.close()
    return lock is None


def wait_for(state, seconds=15):
    for _ in range(seconds):
        if running() == state:
            return True
        time.sleep(1)
    return False


def report():
    if not exists():
        print("Автозапуск: не установлен")
    else:
        xml = schtasks("/Query", "/TN", TASK, "/XML")[1]
        settings = xml.split("<Settings>")[-1].split("</Settings>")[0]
        off = "<Enabled>false</Enabled>" in settings
        print("Автозапуск:", "выключен" if off else "включён")
    print("Бот:", "работает" if running() else "не работает")
    log = ROOT / "data" / "bot.log"
    if log.exists():
        print("Последние строки журнала:")
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]:
            print("  " + line)


def main(action):
    if sys.platform != "win32":
        sys.exit("Автозапуск настраивается только в Windows.")
    if action == "install":
        if exists():
            sys.exit(f"Задание {TASK} уже есть, не перезаписываю. Проверь: autostart.py status")
        if running():
            sys.exit("Бот сейчас запущен в окне. Сначала останови его (Ctrl+C).")
        if not (ROOT / ".venv" / "Scripts" / "pythonw.exe").exists():
            sys.exit("Не найден .venv\\Scripts\\pythonw.exe")
        user = f"{os.environ.get('USERDOMAIN', '.')}\\{getpass.getuser()}"
        path = ROOT / "data" / "autostart.xml"
        path.parent.mkdir(exist_ok=True)
        path.write_text(task_xml(user, ROOT), encoding="utf-16")
        must("/Create", "/TN", TASK, "/XML", str(path))
        must("/Run", "/TN", TASK)
        wait_for(True)
    elif action in ("start", "stop"):
        if not exists():
            sys.exit("Автозапуск ещё не установлен.")
        if action == "start":
            must("/Change", "/TN", TASK, "/ENABLE")
            if not running():
                must("/Run", "/TN", TASK)
            wait_for(True)
        else:
            must("/Change", "/TN", TASK, "/DISABLE")  # иначе поднимется снова
            if running():
                schtasks("/End", "/TN", TASK)
                if not wait_for(False):
                    print("Внимание: процесс бота всё ещё работает.")
    elif action != "status":
        sys.exit(__doc__)
    report()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
