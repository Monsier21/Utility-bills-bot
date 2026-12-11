import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path=ROOT / ".env"):
    if not path.exists():
        sys.exit("Нет файла .env. Скопируй .env.example в .env и заполни.")
    pairs = (line.split("=", 1) for line in path.read_text(encoding="utf-8-sig").splitlines()
             if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip() for k, v in pairs}


def open_book(env):
    from .google_book import GoogleBook
    if not env.get("SHEET_ID"):
        sys.exit("В .env не заполнен SHEET_ID.")
    sheet_id = env["SHEET_ID"]
    if "/d/" in sheet_id:  # вставили всю ссылку
        sheet_id = sheet_id.split("/d/")[1].split("/")[0]
    return GoogleBook(ROOT / (env.get("GOOGLE_KEY") or "service_account.json"), sheet_id)
