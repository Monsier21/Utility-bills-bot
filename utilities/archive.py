"""Архив оригиналов квитанций. Существующие файлы не перезаписываются и не удаляются."""
import hashlib


def archive(root, bill, raw) -> None:
    extension = "pdf" if raw.lstrip()[:5] == b"%PDF-" else "html"
    folder = root / f"{bill.year}-{bill.month:02d}"
    folder.mkdir(parents=True, exist_ok=True)
    # одинаковый файл получает то же имя, исправленная квитанция - новое
    path = folder / f"{bill.kind}_{hashlib.sha256(raw).hexdigest()[:12]}.{extension}"
    if path.exists() and path.read_bytes() == raw:
        return
    with open(path, "xb") as file:
        file.write(raw)
