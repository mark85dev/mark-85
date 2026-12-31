# -*- coding: utf-8 -*-
"""
МАРК-85 — Android-версия (APK, Kivy).
Чат, голос, память, математика, Википедия, запуск приложений.
Аккаунт по почте (Firebase) и облачная синхронизация: история и память
переносятся между телефонами. Без ключа Firebase работает локально.
"""

import json
import os
import re
import datetime
import random
import traceback
import urllib.request
import urllib.error
import urllib.parse

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.scrollview import ScrollView
from kivy.uix.popup import Popup
from kivy.core.clipboard import Clipboard
from kivy.utils import platform, get_color_from_hex

# Клавиатура не накрывает поле ввода
Window.softinput_mode = "below_target"

# ---------------- ИИ-МОЗГ ----------------
# Бесплатный ключ с openrouter.ai — и МАРК-85 начнёт настоящий диалог.
КЛЮЧ_ИИ = ""
ИИ_МОДЕЛЬ = "deepseek/deepseek-chat-v3-0324:free"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# ---------------- ОБЛАКО (FIREBASE) ----------------
# >>> ВСТАВЬ СЮДА СВОИ ДВА ЗНАЧЕНИЯ ИЗ КОНСОЛИ FIREBASE <<<
FIREBASE_API_KEY = ""   # Ключ веб-API из настроек проекта
FIREBASE_DB = ""        # адрес базы вида https://проект-default-rtdb.firebaseio.com

IS_ANDROID = platform == "android"
if IS_ANDROID:
    from jnius import autoclass
    from android import activity as android_activity
    from android.permissions import request_permissions, Permission
    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    TextToSpeech = autoclass("android.speech.tts.TextToSpeech")
    Locale = autoclass("java.util.Locale")
    Intent = autoclass("android.content.Intent")
    Uri = autoclass("android.net.Uri")
    RecognizerIntent = autoclass("android.speech.RecognizerIntent")

# ---------------- палитра ----------------
BG = "#0d1117"
PANEL = "#101820"
ACCENT = "#00c8ff"
ACCENT_DARK = "#0b3947"
TEXT_C = "#e6f1ff"
DIM = "#7fb3d0"

CONFIG_NAME = "config.json"
MEMORY_NAME = "memory.json"
ACCOUNT_NAME = "account.json"
HISTORY_DIR = "история"
REQUEST_MIC = 1510

СПРАВКА = (
    "Что я умею, сэр:\n"
    "• «который час», «какая дата»\n"
    "• математика: «пять плюс три», «25 умножить на 4»\n"
    "• «запомни: у меня тренировка в шесть» и «что ты помнишь»\n"
    "• «что такое фотосинтез» — ответ из Википедии\n"
    "• «открой ютуб», «открой телеграм», «открой браузер»\n"
    "• «найди котят» — поиск в интернете\n"
    "• «скопируй» — мой последний ответ в буфер обмена\n"
    "• «история» — прошлые переписки\n"
    "• «очисти чат», «пока»\n"
    "• любые вопросы — просто напиши, если подключён ИИ"
)

FALLBACK = [
    "Не понял команду, сэр. Скажите «что ты умеешь» — покажу список.",
    "Похоже, я ещё не знаю такой команды. Попробуйте «помощь».",
    "Хм, этой команды в моей базе нет. Что скажете ещё?",
]

КАК_ДЕЛА = [
    "Все системы в норме, сэр. Арк-реактор стабилен.",
    "Отлично, сэр. Слушаю и готов работать.",
    "Работаю штатно. Чем могу помочь?",
]

ПРИВЕТ = [
    "Приветствую, сэр. МАРК-85 к вашим услугам.",
    "Здравствуйте, сэр. Система активна.",
]


class TTSBridge:
    """Синтез речи средствами Android."""

    def __init__(self):
        self.engine = None
        if IS_ANDROID:
            try:
                self.engine = TextToSpeech(PythonActivity.mActivity, None)
            except Exception:
                self.engine = None

    def say(self, текст):
        if not (IS_ANDROID and self.engine):
            return
        try:
            self.engine.setLanguage(Locale("ru"))
            self.engine.speak(текст, TextToSpeech.QUEUE_FLUSH, None, None)
        except Exception:
            pass


class SpeechBridge:
    """Распознавание речи средствами Android (микрофон)."""

    def __init__(self, on_text):
        self.on_text = on_text
        self.ready = IS_ANDROID
        if IS_ANDROID:
            try:
                android_activity.bind(on_activity_result=self._on_result)
                request_permissions([Permission.RECORD_AUDIO])
            except Exception:
                self.ready = False

    def listen(self):
        if not self.ready:
            return False
        try:
            intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                            RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ru-RU")
            PythonActivity.mCurrentActivity.startActivityForResult(
                intent, REQUEST_MIC)
            return True
        except Exception:
            return False

    def _on_result(self, request_code, result_code, intent):
        if request_code != REQUEST_MIC or result_code != -1 or intent is None:
            return
        try:
            results = intent.getStringArrayListExtra(
                RecognizerIntent.EXTRA_RESULTS)
            if results and results.size() > 0:
                текст = str(results.get(0))
                if текст:
                    self.on_text(текст)
        except Exception:
            pass


class Firebase:
    """Аккаунты по почте и облачное хранилище через REST API."""

    def __init__(self):
        self.token = None
        self.refresh = None
        self.uid = None
        self.email = None

    def настроен(self):
        return bool(FIREBASE_API_KEY and FIREBASE_DB)

    def запрос(self, url, тело=None, метод="GET"):
        данные = (json.dumps(тело).encode("utf-8")
                  if тело is not None else None)
        req = urllib.request.Request(
            url, data=данные, method=метод,
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as ответ:
            return json.load(ответ)

    def ошибка(self, exc):
        try:
            сообщение = json.loads(exc.read().decode("utf-8"))["error"]["message"]
        except Exception:
            return "Нет доступа к интернету, сэр."
        if сообщение == "EMAIL_EXISTS":
            return "Эта почта уже зарегистрирована, сэр."
        if сообщение in ("EMAIL_NOT_FOUND", "INVALID_PASSWORD",
                         "INVALID_LOGIN_CREDENTIALS"):
            return "Неверная почта или пароль, сэр."
        if сообщение == "WEAK_PASSWORD":
            return "Пароль слишком короткий: минимум 6 символов, сэр."
        return "Сервер ответил отказом: " + сообщение

    def регистрация(self, почта, пароль):
        if not self.настроен():
            return "Облако не настроено, сэр."
        try:
            данные = self.запрос(
                "https://identitytoolkit.googleapis.com/v1/accounts:signUp"
                "?key=" + FIREBASE_API_KEY,
                {"email": почта, "password": пароль,
                 "returnSecureToken": True}, "POST")
            self.token = данные["idToken"]
            self.refresh = данные["refreshToken"]
            self.uid = данные["localId"]
            self.email = почта
            return True
        except urllib.error.HTTPError as e:
            return self.ошибка(e)
        except Exception:
            return "Нет доступа к интернету, сэр."

    def вход(self, почта, пароль):
        if not self.настроен():
            return "Облако не настроено, сэр."
        try:
            данные = self.запрос(
                "https://identitytoolkit.googleapis.com/v1/accounts:"
                "signInWithPassword?key=" + FIREBASE_API_KEY,
                {"email": почта, "password": пароль,
                 "returnSecureToken": True}, "POST")
            self.token = данные["idToken"]
            self.refresh = данные["refreshToken"]
            self.uid = данные["localId"]
            self.email = почта
            return True
        except urllib.error.HTTPError as e:
            return self.ошибка(e)
        except Exception:
            return "Нет доступа к интернету, сэр."

    def обновить_токен(self, refresh):
        """Молча продлевает вход при запуске приложения."""
        try:
            данные = self.запрос(
                "https://securetoken.googleapis.com/v1/token?key="
                + FIREBASE_API_KEY,
                {"grant_type": "refresh_token",
                 "refresh_token": refresh}, "POST")
            self.token = данные["id_token"]
            self.refresh = данные["refresh_token"]
            self.uid = данные["user_id"]
            return True
        except Exception:
            return False

    def скачать(self, путь):
        if not (self.token and self.uid):
            return None
        try:
            url = (FIREBASE_DB.rstrip("/") + "/users/" + self.uid + "/"
                   + путь + ".json?auth=" + self.token)
            return self.запрос(url)
        except Exception:
            return None

    def залить(self, путь, данные):
        if not (self.token and self.uid):
            return False
        try:
            url = (FIREBASE_DB.rstrip("/") + "/users/" + self.uid + "/"
                   + путь + ".json?auth=" + self.token)
            self.запрос(url, данные, "PUT")
            return True
        except Exception:
            return False


СЛОВА_ЧИСЛА = {
    "ноль": 0, "один": 1, "два": 2, "три": 3, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10,
    "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13,
    "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16,
    "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50,
    "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80,
    "девяносто": 90, "сто": 100, "двести": 200, "триста": 300,
    "четыреста": 400, "пятьсот": 500, "шестьсот": 600, "семьсот": 700,
    "восемьсот": 800, "девятьсот": 900, "тысяча": 1000,
}


def слова_в_числа(текст):
    """Переводит числа словами в цифры: «сто двадцать пять» -> 125."""
    слова = текст.split()
    выход = []
    буфер = None

    def сбросить():
        nonlocal буфер
        if буфер is not None:
            выход.append(str(буфер))
            буфер = None

    for слово in слова:
        значение = СЛОВА_ЧИСЛА.get(слово)
        if значение is None:
            сбросить()
            выход.append(слово)
            continue
        if буфер is None:
            буфер = значение
        elif буфер % 100 == 0 and значение < 100:
            буфер += значение
        elif буфер % 10 == 0 and буфер % 100 != 0 and значение < 10:
            буфер += значение
        else:
            сбросить()
            буфер = значение
    сбросить()
    return " ".join(выход)


def решить(текст):
    """Математика словами и цифрами. Возвращает строку или None."""
    т = слова_в_числа(текст.lower())
    т = (т.replace("умножить на", "*").replace("умножь на", "*")
          .replace("умножить", "*").replace("разделить на", "/")
          .replace("разделить", "/").replace("плюс", "+")
          .replace("минус", "-").replace(",", "."))
    совпадение = re.search(
        r"(-?\d+(?:\.\d+)?)\s*([+\-*/])\s*(-?\d+(?:\.\d+)?)", т)
    if not совпадение:
        return None
    а, знак, б = (float(совпадение.group(1)), совпадение.group(2),
                  float(совпадение.group(3)))
    if знак == "/" and б == 0:
        return "На ноль делить нельзя, сэр."
    if знак == "+":
        результат = а + б
    elif знак == "-":
        результат = а - б
    elif знак == "*":
        результат = а * б
    else:
        результат = а / б
    if результат == int(результат):
        результат = int(результат)
    return (совпадение.group(1) + " " + знак + " " + совпадение.group(3)
            + " = " + str(результат))


ПАКЕТЫ = {
    "ютуб": "com.google.android.youtube",
    "телеграм": "org.telegram.messenger",
    "вк": "com.vkontakte.android",
    "калькулятор": "com.google.android.calculator",
    "кэлкулатор": "com.google.android.calculator",
}


class Logic:
    """Командный мозг МАРК-85."""

    def __init__(self, data_dir, fb=None):
        self.dir = data_dir
        self.fb = fb
        os.makedirs(os.path.join(self.dir, HISTORY_DIR), exist_ok=True)
        self.config_path = os.path.join(self.dir, CONFIG_NAME)
        self.memory_path = os.path.join(self.dir, MEMORY_NAME)
        self.account_path = os.path.join(self.dir, ACCOUNT_NAME)
        self.config = self._читать(self.config_path) or {}
        self.memory = self._читать(self.memory_path) or {}
        if "факты" not in self.memory:
            self.memory["факты"] = []
        self.last_answer = ""

    def _читать(self, путь):
        try:
            with open(путь, "r", encoding="utf-8") as файл:
                return json.load(файл)
        except Exception:
            return None

    def _записать(self, путь, данные):
        try:
            with open(путь, "w", encoding="utf-8") as файл:
                json.dump(данные, файл, ensure_ascii=False, indent=2)
            return True
        except Exception:
            return False

    # ---------------- аккаунт ----------------
    def сохранить_аккаунт(self):
        return self._записать(self.account_path, {
            "email": self.fb.email, "uid": self.fb.uid,
            "token": self.fb.token, "refresh": self.fb.refresh})

    def загрузить_аккаунт(self):
        данные = self._читать(self.account_path)
        return данные if isinstance(данные, dict) else None

    def выйти(self):
        try:
            if os.path.exists(self.account_path):
                os.remove(self.account_path)
        except Exception:
            pass
        if self.fb:
            self.fb.token = None
            self.fb.refresh = None
            self.fb.uid = None
            self.fb.email = None

    # ---------------- облако ----------------
    def подтянуть_облако(self):
        """При входе скачивает память и историю пользователя."""
        if not (self.fb and self.fb.token):
            return
        память = self.fb.скачать("memory")
        if isinstance(память, dict):
            if "факты" not in память:
                память["факты"] = []
            self.memory = память
            self._записать(self.memory_path, память)
        сессии = self.fb.скачать("sessions")
        if isinstance(сессии, dict):
            папка = os.path.join(self.dir, HISTORY_DIR)
            os.makedirs(папка, exist_ok=True)
            for ключ, значение in сессии.items():
                try:
                    имя = значение.get("дата") or ключ
                    путь = os.path.join(папка, имя)
                    if not os.path.exists(путь):
                        with open(путь, "w", encoding="utf-8") as файл:
                            json.dump(значение.get("сообщения", []),
                                      файл, ensure_ascii=False, indent=2)
                except Exception:
                    pass

    def сохранить_конфиг(self, код):
        self.config = {"кодовое_слово": код.lower().strip()}
        return self._записать(self.config_path, self.config)

    def сохранить_память(self):
        self._записать(self.memory_path, self.memory)
        if self.fb:
            self.fb.залить("memory", self.memory)

    def сохранить_сессию(self, диалог):
        if not диалог:
            return
        имя = datetime.datetime.now().strftime("сессия_%d-%m-%Y_%H-%M.json")
        данные = [{"кто": кто, "текст": текст} for кто, текст in диалог]
        self._записать(os.path.join(self.dir, HISTORY_DIR, имя), данные)
        if self.fb:
            ключ = имя.replace(".", "-")
            self.fb.залить("sessions/" + ключ,
                           {"дата": имя, "сообщения": данные})

    def список_сессий(self):
        папка = os.path.join(self.dir, HISTORY_DIR)
        try:
            файлы = sorted(os.listdir(папка))
            return [ф for ф in файлы if ф.endswith(".json")]
        except Exception:
            return []

    def прочитать_сессию(self, имя):
        try:
            with open(os.path.join(self.dir, HISTORY_DIR, имя), "r",
                      encoding="utf-8") as файл:
                данные = json.load(файл)
            строки = []
            for запись in данные:
                строки.append(запись["кто"] + ": " + запись["текст"])
            return "\n\n".join(строки) if строки else "Сессия пуста."
        except Exception:
            return "Не удалось прочитать сессию."

    def wiki(self, запрос):
        try:
            url = ("https://ru.wikipedia.org/api/rest_v1/page/summary/"
                   + urllib.parse.quote(запрос))
            req = urllib.request.Request(
                url, headers={"User-Agent": "MARK-85/1.0"})
            with urllib.request.urlopen(req, timeout=10) as ответ:
                данные = json.load(ответ)
            извлечение = данные.get("extract", "")
            if извлечение:
                return извлечение[:400]
            return "Не нашёл это в Википедии, сэр."
        except Exception:
            return "Похоже, нет доступа к интернету, сэр."

    def ии_ответ(self, текст, контекст):
        """Настоящий диалог через ИИ. Работает, если вписан КЛЮЧ_ИИ."""
        if not КЛЮЧ_ИИ:
            return None
        try:
            сообщения = [{"role": "system", "content":
                "Ты — МАРК-85, ИИ-ассистент в стиле Джарвиса. "
                "Отвечай кратко, по делу и обращайся к собеседнику «сэр»."}]
            for кто, т in (контекст or []):
                роль = "assistant" if кто == "МАРК-85" else "user"
                сообщения.append({"role": роль, "content": т})
            сообщения.append({"role": "user", "content": текст})
            тело = json.dumps({"model": ИИ_МОДЕЛЬ,
                               "messages": сообщения}).encode("utf-8")
            запрос = urllib.request.Request(
                OPENROUTER_URL, data=тело, method="POST",
                headers={"Authorization": "Bearer " + КЛЮЧ_ИИ,
                         "Content-Type": "application/json"})
            with urllib.request.urlopen(запрос, timeout=30) as ответ:
                данные = json.load(ответ)
            результат = данные["choices"][0]["message"]["content"].strip()
            return результат or None
        except Exception:
            traceback.print_exc()
            return None

    def открыть(self, текст):
        if not IS_ANDROID:
            return "Приложения открываются только на телефоне, сэр."
        т = текст.lower()
        try:
            if "браузер" in т or "гугл" in т:
                интент = Intent(Intent.ACTION_VIEW)
                интент.setData(Uri.parse("https://www.google.com"))
                интент.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                PythonActivity.mCurrentActivity.startActivity(интент)
                return "Открываю браузер, сэр."
            пакет = None
            имя = ""
            for ключ in ПАКЕТЫ:
                if ключ in т:
                    пакет = ПАКЕТЫ[ключ]
                    имя = ключ
            if not пакет:
                return ("Не знаю такого приложения, сэр. Могу открыть: "
                        + ", ".join(ПАКЕТЫ) + ", браузер.")
            менеджер = PythonActivity.mCurrentActivity.getPackageManager()
            интент = менеджер.getLaunchIntentForPackage(пакет)
            if интент is None:
                return "Приложение «" + имя + "» не установлено, сэр."
            интент.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            PythonActivity.mCurrentActivity.startActivity(интент)
            return "Открываю " + имя + ", сэр."
        except Exception:
            return "Не смог открыть приложение, сэр."

    def поиск(self, запрос):
        if not IS_ANDROID:
            return "Поиск работает только на телефоне, сэр."
        try:
            url = ("https://www.google.com/search?q="
                   + urllib.parse.quote(запрос))
            интент = Intent(Intent.ACTION_VIEW)
            интент.setData(Uri.parse(url))
            интент.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            PythonActivity.mCurrentActivity.startActivity(интент)
            return "Ищу «" + запрос + "» в браузере."
        except Exception:
            return "Не смог открыть браузер, сэр."

    def ответ(self, текст, контекст=None):
        """Возвращает ответ или служебную строку интерфейсу."""
        т = текст.strip().lower()
        if not т:
            return None
        if т in ("история", "открой историю", "историю"):
            return "OPEN_HISTORY"
        if т in ("очисти чат", "очистить чат", "очисти"):
            return "CLEAR_CHAT"
        if т in ("пока", "выключись", "отключись"):
            return "EXIT"
        if т in ("скопируй", "скопируй ответ"):
            Clipboard.copy(self.last_answer)
            return "Ответ скопирован в буфер обмена."
        if т.startswith("запомни"):
            факт = текст.strip()[len("запомни"):].strip(" .:!,")
            if факт:
                self.memory.setdefault("факты", []).append(факт)
                self.сохранить_память()
                return "Запомнил: «" + факт + "»."
            return "Что именно запомнить, сэр?"
        if т in ("что ты помнишь", "покажи память"):
            факты = self.memory.get("факты", [])
            if not факты:
                return "Пока я ничего не запоминал, сэр."
            return "Вот что я помню: " + "; ".join(факты)
        if т in ("забудь всё", "забудь все", "стереть память"):
            self.memory = {"факты": []}
            self.сохранить_память()
            return "Память очищена, сэр."
        if т in ("привет", "здравствуй", "здравствуйте", "привет марк"):
            return random.choice(ПРИВЕТ)
        if т in ("как дела", "как ты", "как жизнь"):
            return random.choice(КАК_ДЕЛА)
        if "который час" in т or "сколько времени" in т:
            return "Сейчас " + datetime.datetime.now().strftime("%H:%M") + "."
        if ("какая дата" in т or "какой сегодня день" in т
                or "какое сегодня число" in т):
            return ("Сегодня "
                    + datetime.datetime.now().strftime("%d.%m.%Y") + ".")
        результат = решить(т)
        if результат:
            return результат
        for префикс in ("что такое ", "кто такой ", "кто такая ", "вики "):
            if т.startswith(префикс):
                return self.wiki(т[len(префикс):].strip())
        if т.startswith("открой"):
            return self.открыть(т)
        if т.startswith("найди "):
            return self.поиск(т[len("найди "):].strip())
        if т in ("что ты умеешь", "помощь", "команды"):
            return СПРАВКА
        живой = self.ии_ответ(текст, контекст)
        if живой:
            return живой
        return random.choice(FALLBACK)


class MarkApp(App):
    title = "МАРК-85"

    def build(self):
        self.фон = get_color_from_hex(BG)
        Window.clearcolor = self.фон
        self.fb = Firebase()
        self.logic = Logic(self.user_data_dir, self.fb)
        self.диалог = []
        self.tts = TTSBridge()
        self.speech = SpeechBridge(self.на_речь)
        self.корень = BoxLayout(orientation="vertical", padding=8, spacing=6)
        аккаунт = self.logic.загрузить_аккаунт()
        if аккаунт and аккаунт.get("refresh") and self.fb.настроен():
            # тихий вход по сохранённому сеансу
            if self.fb.обновить_токен(аккаунт["refresh"]):
                self.logic.сохранить_аккаунт()
                self.logic.подтянуть_облако()
        if аккаунт:
            self.показать_основное()
        else:
            self.экран_входа()
        return self.корень

    # ---------------- вход / регистрация ----------------
    def экран_входа(self):
        блок = BoxLayout(orientation="vertical", spacing=10, padding=30)
        блок.add_widget(Label(
            text="[color=" + ACCENT + "][b]МАРК-85[/b][/color]\n\n"
                 "[color=" + TEXT_C + "]Вход по почте.\nВаши данные "
                 "переносятся между телефонами.[/color]",
            markup=True, font_size="18sp", halign="center"))
        self.поле_почты = TextInput(multiline=False, font_size="16sp",
                                    size_hint=(1, None), height=48,
                                    hint_text="почта",
                                    background_color=get_color_from_hex(PANEL),
                                    foreground_color=get_color_from_hex(TEXT_C))
        self.поле_пароля = TextInput(multiline=False, font_size="16sp",
                                     size_hint=(1, None), height=48,
                                     password=True, hint_text="пароль",
                                     background_color=get_color_from_hex(PANEL),
                                     foreground_color=get_color_from_hex(TEXT_C))
        блок.add_widget(self.поле_почты)
        блок.add_widget(self.поле_пароля)
        self.статус = Label(text="", font_size="14sp",
                            color=get_color_from_hex(DIM), halign="center")
        блок.add_widget(self.статус)
        войти = Button(text="ВОЙТИ", size_hint=(1, None), height=50,
                       background_normal="",
                       background_color=get_color_from_hex(ACCENT_DARK),
                       color=get_color_from_hex(ACCENT))
        войти.bind(on_release=lambda i: self.вход(False))
        создать = Button(text="СОЗДАТЬ АККАУНТ", size_hint=(1, None),
                         height=50, background_normal="",
                         background_color=get_color_from_hex(ACCENT_DARK),
                         color=get_color_from_hex(ACCENT))
        создать.bind(on_release=lambda i: self.вход(True))
        блок.add_widget(войти)
        блок.add_widget(создать)
        без_облака = Button(text="РАБОТАТЬ БЕЗ ОБЛАКА",
                            size_hint=(1, None), height=40,
                            background_normal="",
                            background_color=get_color_from_hex(BG),
                            color=get_color_from_hex(DIM),
                            font_size="13sp")
        без_облака.bind(on_release=lambda i: self.показать_основное())
        блок.add_widget(без_облака)
        self.корень.add_widget(блок)

    def вход(self, регистрация):
        почта = self.поле_почты.text.strip()
        пароль = self.поле_пароля.text
        if "@" not in почта or "." not in почта:
            self.статус.text = "Похоже, почта указана неверно."
            return
        if len(пароль) < 6:
            self.статус.text = "Пароль: минимум 6 символов."
            return
        self.статус.text = "Связываюсь с сервером..."
        результат = (self.fb.регистрация(почта, пароль) if регистрация
                     else self.fb.вход(почта, пароль))
        if результат is True:
            self.logic.сохранить_аккаунт()
            self.logic.подтянуть_облако()
            self.корень.clear_widgets()
            self.показать_основное()
        else:
            self.статус.text = результат or "Не удалось войти, сэр."

    def показать_основное(self):
        self.корень.clear_widgets()
        self.шапка()
        if self.logic.config.get("кодовое_слово"):
            self.экран_чата()
        else:
            self.экран_регистрации()

    # ---------------- шапка ----------------
    def шапка(self):
        полоса = BoxLayout(size_hint=(1, None), height=48, spacing=6)
        название = Label(
            text="[color=" + ACCENT + "][b]МАРК-85[/b][/color]",
            markup=True, font_size="22sp", size_hint=(0.45, 1),
            halign="left", valign="middle")
        название.bind(size=lambda i, s: setattr(название, "text_size", s))
        кнопка_ист = Button(
            text="ИСТОРИЯ", size_hint=(0.25, 1),
            background_normal="",
            background_color=get_color_from_hex(ACCENT_DARK),
            color=get_color_from_hex(ACCENT), font_size="13sp")
        кнопка_ист.bind(on_release=lambda i: self.окно_истории())
        кнопка_сброс = Button(
            text="СБРОС", size_hint=(0.15, 1),
            background_normal="",
            background_color=get_color_from_hex(ACCENT_DARK),
            color=get_color_from_hex(ACCENT), font_size="13sp")
        кнопка_сброс.bind(on_release=self.сброс)
        кнопка_выход = Button(
            text="ВЫХОД", size_hint=(0.15, 1),
            background_normal="",
            background_color=get_color_from_hex(ACCENT_DARK),
            color=get_color_from_hex(ACCENT), font_size="13sp")
        кнопка_выход.bind(on_release=self.выйти_аккаунт)
        полоса.add_widget(название)
        полоса.add_widget(кнопка_ист)
        полоса.add_widget(кнопка_сброс)
        полоса.add_widget(кнопка_выход)
        self.корень.add_widget(полоса)

    def выйти_аккаунт(self, кнопка):
        self.logic.выйти()
        self.корень.clear_widgets()
        self.экран_входа()

    # ---------------- регистрация (кодовое слово) ----------------
    def экран_регистрации(self):
        блок = BoxLayout(orientation="vertical", spacing=12, padding=30)
        блок.add_widget(Label(
            text="[color=" + ACCENT + "][b]МАРК-85[/b][/color]\n\n"
                 "[color=" + TEXT_C + "]Придумайте кодовое слово доступа.\n"
                 "Оно останется только на этом телефоне.[/color]",
            markup=True, font_size="18sp", halign="center"))
        self.поле_кода = TextInput(multiline=False, font_size="18sp",
                                   size_hint=(1, None), height=48,
                                   background_color=get_color_from_hex(PANEL),
                                   foreground_color=get_color_from_hex(TEXT_C))
        блок.add_widget(self.поле_кода)
        кнопка = Button(text="СОЗДАТЬ КОД", size_hint=(1, None), height=52,
                        background_normal="",
                        background_color=get_color_from_hex(ACCENT_DARK),
                        color=get_color_from_hex(ACCENT))
        кнопка.bind(on_release=lambda i: self.создать_код())
        блок.add_widget(кнопка)
        self.корень.add_widget(блок)

    def создать_код(self):
        код = self.поле_кода.text.strip()
        if len(код) < 2:
            return
        if self.logic.сохранить_конфиг(код):
            self.корень.clear_widgets()
            self.шапка()
            self.экран_чата()
            self.добавить(
                "МАРК-85",
                "МАРК-85 активен. Код принят, сэр. Скажите или напишите "
                "что-нибудь — или нажмите микрофон.")

    def сброс(self, кнопка):
        """Сброс кодового слова с подтверждением. Не закрывает приложение."""
        try:
            блок = BoxLayout(orientation="vertical", spacing=10, padding=10)
            блок.add_widget(Label(
                text="Сбросить кодовое слово и вернуться\nк регистрации?",
                halign="center", font_size="16sp"))
            ряд = BoxLayout(spacing=10, size_hint=(1, None), height=48)
            да = Button(text="ДА, СБРОСИТЬ", background_normal="",
                        background_color=get_color_from_hex(ACCENT_DARK),
                        color=get_color_from_hex(ACCENT))
            нет = Button(text="ОТМЕНА", background_normal="",
                         background_color=get_color_from_hex(ACCENT_DARK),
                         color=get_color_from_hex(TEXT_C))
            ряд.add_widget(да)
            ряд.add_widget(нет)
            блок.add_widget(ряд)
            окно = Popup(title="Сброс", content=блок,
                         size_hint=(0.85, 0.4), auto_dismiss=False)
            нет.bind(on_release=окно.dismiss)

            def подтвердить(i):
                окно.dismiss()
                try:
                    if os.path.exists(self.logic.config_path):
                        os.remove(self.logic.config_path)
                except Exception:
                    pass
                self.logic.config = {}
                self.корень.clear_widgets()
                self.шапка()
                self.экран_регистрации()

            да.bind(on_release=подтвердить)
            окно.open()
        except Exception:
            traceback.print_exc()

    # ---------------- чат ----------------
    def экран_чата(self):
        self.чат = ScrollView(bar_color=get_color_from_hex(ACCENT))
        self.сетка = GridLayout(cols=1, size_hint=(1, None), spacing=10,
                                padding=10)
        self.сетка.bind(minimum_height=self.сетка.setter("height"))
        self.чат.add_widget(self.сетка)
        низ = BoxLayout(size_hint=(1, None), height=54, spacing=6)
        self.поле = TextInput(multiline=False, font_size="16sp",
                              background_color=get_color_from_hex(PANEL),
                              foreground_color=get_color_from_hex(TEXT_C),
                              hint_text="Команда для МАРК-85")
        self.поле.bind(on_text_validate=lambda i: self.отправить())
        кнопка_отп = Button(text="➤", size_hint=(0.14, 1),
                            background_normal="",
                            background_color=get_color_from_hex(ACCENT_DARK),
                            color=get_color_from_hex(ACCENT))
        кнопка_отп.bind(on_release=lambda i: self.отправить())
        кнопка_мик = Button(text="МИКРОФОН", size_hint=(0.3, 1),
                            background_normal="",
                            background_color=get_color_from_hex(ACCENT_DARK),
                            color=get_color_from_hex(ACCENT), font_size="12sp")
        кнопка_мик.bind(on_release=lambda i: self.микрофон())
        низ.add_widget(self.поле)
        низ.add_widget(кнопка_отп)
        низ.add_widget(кнопка_мик)
        self.корень.add_widget(self.чат)
        self.корень.add_widget(низ)

    def добавить(self, кто, текст):
        """Сообщение отдельной строкой с высотой по тексту —
        наложений больше не будет."""
        время = datetime.datetime.now().strftime("%H:%M")
        безопасный = текст.replace("[", "(").replace("]", ")")
        цвет_текста = ACCENT if кто == "МАРК-85" else TEXT_C
        метка = Label(markup=True, size_hint=(1, None), halign="left",
                      valign="top", font_size="15sp")
        метка.text = ("[color=" + DIM + "][" + кто + " · " + время +
                      "][/color]\n[color=" + цвет_текста + "]" +
                      безопасный + "[/color]")
        метка.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        метка.bind(texture_size=lambda i, s: setattr(i, "height", s[1]))
        self.сетка.add_widget(метка)
        self.диалог.append((кто, текст))
        Clock.schedule_once(
            lambda dt: setattr(self.чат, "scroll_y", 0), 0.1)

    def обработать(self, текст):
        try:
            ответ = self.logic.ответ(текст, self.диалог[-6:])
        except Exception:
            traceback.print_exc()
            ответ = "Сбой в одном из модулей, сэр. Уже разбираюсь."
        if ответ is None:
            return
        if ответ == "OPEN_HISTORY":
            self.окно_истории()
            return
        if ответ == "CLEAR_CHAT":
            self.сетка.clear_widgets()
            self.диалог = []
            return
        if ответ == "EXIT":
            App.get_running_app().stop()
            return
        self.добавить("ВЫ", текст)
        self.добавить("МАРК-85", ответ)
        self.logic.last_answer = ответ
        self.tts.say(ответ)

    def отправить(self):
        текст = self.поле.text.strip()
        if not текст:
            return
        self.поле.text = ""
        self.обработать(текст)

    def микрофон(self):
        ok = self.speech.listen()
        if not ok:
            self.добавить("МАРК-85",
                          "Микрофон недоступен, сэр. Пользуйтесь клавиатурой.")
            self.tts.say("Микрофон недоступен, сэр")

    def на_речь(self, текст):
        Clock.schedule_once(lambda dt: self.обработать(текст), 0)

    # ---------------- история ----------------
    def окно_истории(self):
        try:
            блок = BoxLayout(orientation="vertical", spacing=8, padding=10)
            сетка = GridLayout(cols=2, size_hint=(1, None), spacing=6)
            сетка.bind(minimum_height=сетка.setter("height"))
            просмотр = ScrollView()
            просмотр.add_widget(сетка)
            показ = Label(text="", markup=True, font_size="14sp",
                          halign="left", valign="top",
                          size_hint=(1, 1.6),
                          color=get_color_from_hex(TEXT_C))

            def открыть_файл(i):
                try:
                    показ.text = self.logic.прочитать_сессию(i.text)
                except Exception:
                    показ.text = "Не удалось прочитать сессию."

            имена = self.logic.списка_сессий()
            for имя in имена:
                кнопка = Button(text=имя, size_hint=(1, None), height=42,
                                background_normal="",
                                background_color=get_color_from_hex(ACCENT_DARK),
                                color=get_color_from_hex(ACCENT),
                                font_size="11sp")
                кнопка.bind(on_release=открыть_файл)
                сетка.add_widget(кнопка)
            if not имена:
                показ.text = "Пока нет сохранённых переписок."
            блок.add_widget(просмотр)
            блок.add_widget(показ)
            закрыть = Button(text="ЗАКРЫТЬ", size_hint=(1, None), height=46,
                             background_normal="",
                             background_color=get_color_from_hex(ACCENT_DARK),
                             color=get_color_from_hex(ACCENT))
            блок.add_widget(закрыть)
            окно = Popup(title="История переписок",
                         content=блок, size_hint=(0.92, 0.92))
            закрыть.bind(on_release=окно.dismiss)
            окно.open()
        except Exception:
            traceback.print_exc()

    def on_stop(self):
        self.logic.сохранить_сессию(self.диалог)


if __name__ == "__main__":
    MarkApp().run()
