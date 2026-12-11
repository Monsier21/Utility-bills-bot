"""Служебное состояние бота: черновик, ввод, очередь. Месяцы и платежи в Google-таблице."""
import json
import os
from pathlib import Path


class Store:
    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            # повреждённый файл не подменяем пустым: бот остановится с ошибкой
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"offset": 0, "pending": {}, "draft": None,
                         "ask": None, "counter": 0}

    def retire_trial(self):
        """Пробные записи этапа 2 уходят в резервную копию. Файл копии не перезаписывается."""
        if "months" not in self.data:
            return None
        backup = self.path.with_name("state.trial-backup.json")
        number = 1
        while backup.exists():
            number += 1
            backup = self.path.with_name(f"state.trial-backup-{number}.json")
        with open(backup, "x", encoding="utf-8") as file:
            json.dump(self.data, file, ensure_ascii=False, indent=1)
        del self.data["months"]
        self.data.update(pending={}, draft=None, ask=None, outbox=[])
        self.save()  # offset и счётчик кнопок остаются: старые кнопки не оживут
        return backup

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, self.path)  # сбой во время записи не испортит старый файл
