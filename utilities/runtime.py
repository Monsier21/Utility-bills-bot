"""Фоновая работа: одна копия и журнал ограниченного размера."""
import logging
import sys
from logging.handlers import RotatingFileHandler

LOG_BYTES = 300_000  # всего не больше двух файлов: bot.log и bot.log.1


def acquire_lock(path):
    """Открытый файл-замок или None, если бот уже работает. Замок снимается сам
    при завершении процесса, файл не удаляется."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        handle.seek(0)
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


class LogStream:
    """Подменяет вывод, когда окна нет (pythonw). Повторы подряд не пишет."""

    def __init__(self, logger):
        self.logger, self.buffer, self.previous = logger, "", None

    def write(self, text):
        self.buffer += text
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            if line.strip() and line != self.previous:
                self.logger.info(line)
            if line.strip():
                self.previous = line
        return len(text)

    def flush(self):
        pass


def file_logger(path, max_bytes=LOG_BYTES):
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"bot:{path}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%d.%m.%Y %H:%M:%S"))
    logger.addHandler(handler)
    return logger
