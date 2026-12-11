import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath

import autostart
import main
from utilities.runtime import LogStream, acquire_lock, file_logger
from utilities.sheets import LedgerError


def test_only_one_copy(tmp_path):
    first = acquire_lock(tmp_path / "bot.lock")
    assert first and acquire_lock(tmp_path / "bot.lock") is None
    first.close()
    again = acquire_lock(tmp_path / "bot.lock")
    assert again
    again.close()


def test_log_is_limited_and_skips_repeats(tmp_path):
    stream = LogStream(file_logger(tmp_path / "bot.log", max_bytes=2000))
    for _ in range(50):
        print("нет связи", file=stream)
    assert (tmp_path / "bot.log").read_text(encoding="utf-8").count("нет связи") == 1
    for number in range(500):
        print(f"строка {number}", file=stream)
    files = sorted(p.name for p in tmp_path.iterdir())
    assert files == ["bot.log", "bot.log.1"]
    assert all(p.stat().st_size <= 2000 for p in tmp_path.iterdir())


def test_waits_for_network_at_startup():
    from test_bot import FakeBook
    from utilities.setup import prepare
    book, attempts, pauses = FakeBook(), [], []
    prepare(book)

    def opener(env):
        attempts.append(1)
        if len(attempts) < 3:
            raise LedgerError("нет связи")
        return book

    assert main.connect_ledger({}, opener, pauses.append).settings()[0] == 9000
    assert pauses == [60, 60]


def test_task_xml():
    root = PureWindowsPath(r"C:\Users\user\utilities-bot")
    xml = autostart.task_xml(r"PC\a&b", root)
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    tree = ET.fromstring(xml.split("?>", 1)[1])
    assert tree.find(".//t:Command", ns).text.endswith(r".venv\Scripts\pythonw.exe")
    assert tree.find(".//t:WorkingDirectory", ns).text == str(root)
    assert tree.find(".//t:MultipleInstancesPolicy", ns).text == "IgnoreNew"
    assert tree.find(".//t:LogonTrigger/t:UserId", ns).text == r"PC\a&b"
