"""Минимальный клиент Telegram Bot API на стандартной библиотеке."""
import json
import urllib.error
import urllib.request


class TelegramError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class Api:
    def __init__(self, token):
        self._token = token

    def _open(self, request, timeout):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            raise TelegramError(f"Telegram ответил {error.code}", error.code) from None
        except Exception as error:  # URL с токеном не должен попасть в лог
            raise TelegramError(f"Нет связи с Telegram ({type(error).__name__})") from None

    def call(self, method, timeout=30, **params):
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self._token}/{method}",
            data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
        return json.loads(self._open(request, timeout))["result"]

    def updates(self, offset):
        # long polling: пока сообщений нет, программа просто ждёт и не грузит ПК
        url = (f"https://api.telegram.org/bot{self._token}/getUpdates"
               f"?offset={int(offset)}&timeout=50")
        return json.loads(self._open(urllib.request.Request(url), 70))["result"]

    def send(self, chat_id, text, markup=None, html=False):
        if len(text) > 4000:
            text = text[:3990] + "\n…"
        params = {"chat_id": chat_id, "text": text}
        if markup:
            params["reply_markup"] = markup
        if html:
            params["parse_mode"] = "HTML"
        self.call("sendMessage", **params)

    def set_commands(self, commands):
        """Список для кнопки «Меню» рядом с полем ввода."""
        self.call("setMyCommands", commands=[
            {"command": name, "description": text} for name, text in commands])

    def answer(self, query_id):
        try:
            self.call("answerCallbackQuery", callback_query_id=query_id)
        except TelegramError:
            pass  # кнопка нажата давно (ПК был выключен), это не мешает обработке

    def download(self, file_id):
        path = self.call("getFile", file_id=file_id)["file_path"]
        return self._open(urllib.request.Request(
            f"https://api.telegram.org/file/bot{self._token}/{path}"), 60)
