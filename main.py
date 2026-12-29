# -*- coding: utf-8 -*-
"""
МАРК-85 — Android-версия (APK, Kivy).
Чат, голос (распознавание и синтез речи Android), память, математика,
Википедия, запуск приложений. Все данные хранятся только на устройстве.
"""

import json
import os
import re
import datetime
import random
import urllib.request
import urllib.parse

from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.scrollview import ScrollView
from kivy.uix.popup import Popup
from kivy.core.clipboard import Clipboard
from kivy.utils import platform, get_color_from_hex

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
    "• «очисти чат», «пока»"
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

    def say(self, text):
        if not (IS_ANDROID and self.engine):
            return
        try:
            self.engine.setLanguage(Locale("ru"))
            self.engine.speak(text, TextToSpeech.QUEUE_FLUSH, None, None)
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
                text = str(results.get(0))
                if text:
                    self.on_text(text)
        except Exception:
            pass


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

    def __init__(self, data_dir):
        self.dir = data_dir
        os.makedirs(os.path.join(self.dir, HISTORY_DIR), exist_ok=True)
        self.config_path = os.path.join(self.dir, CONFIG_NAME)
        self.memory_path = os.path.join(self.dir, MEMORY_NAME)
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

    def сохранить_конфиг(self, код):
        self.config = {"кодовое_слово": код.lower().strip()}
        try:
            with open(self.config_path, "w", encoding="utf-8") as файл:
                json.dump(self.config, файл, ensure_ascii=False, indent=2)
            return True
        except Exception:
            return False

    def сохранить_память(self):
        try:
            with open(self.memory_path, "w", encoding="utf-8") as файл:
                json.dump(self.memory, файл, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def сохранить_сессию(self, диалог):
        try:
            имя = datetime.datetime.now().strftime(
                "сессия_%d.%m.%Y_%H-%M.json")
            данные = [{"кто": кто, "текст": текст} for кто, текст in диалог]
            with open(os.path.join(self.dir, HISTORY_DIR, имя), "w",
                      encoding="utf-8") as файл:
                json.dump(данные, файл, ensure_ascii=False, indent=2)
            return имя
        except Exception:
            return None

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
            url = "https://www.google.com/search?q=" + urllib.parse.quote(запрос)
            интент = Intent(Intent.ACTION_VIEW)
            интент.setData(Uri.parse(url))
            интент.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            PythonActivity.mCurrentActivity.startActivity(интент)
            return "Ищу «" + запрос + "» в браузере."
        except Exception:
            return "Не смог открыть браузер, сэр."

    def ответ(self, текст):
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
        if т in ("забудь всё", "стереть память", "забудь все"):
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
            return ("Сегодня " + datetime.datetime.now().strftime("%d.%m.%Y")
                    + ".")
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
        return random.choice(FALLBACK)


class MarkApp(App):
    title = "МАРК-85"

    def build(self):
        self.фон = get_color_from_hex(BG)
        from kivy.core.window import Window
        Window.clearcolor = self.фон
        self.logic = Logic(self.user_data_dir)
        self.диалог = []
        self.tts = TTSBridge()
        self.speech = SpeechBridge(self.на_речь)
        self.корень = BoxLayout(orientation="vertical", padding=8, spacing=6)
        self.шапка()
        if self.logic.config.get("кодовое_слово"):
            self.экран_чата()
        else:
            self.экран_регистрации()
        return self.корень

    # ---------------- шапка ----------------
    def шапка(self):
        полоса = BoxLayout(size_hint=(1, None), height=48, spacing=8)
        название = Label(
            text="[color=" + ACCENT + "][b]МАРК-85[/b][/color]",
            markup=True, font_size="22sp", size_hint=(0.6, 1),
            halign="left", valign="middle")
        название.bind(size=lambda i, s: setattr(название, "text_size", s))
        кнопка_ист = Button(
            text="ИСТОРИЯ", size_hint=(0.25, 1),
            background_normal="", background_color=get_color_from_hex(ACCENT_DARK),
            color=get_color_from_hex(ACCENT))
        кнопка_ист.bind(on_release=lambda i: self.окно_истории())
        кнопка_настр = Button(
            text="СБРОС", size_hint=(0.15, 1),
            background_normal="", background_color=get_color_from_hex(ACCENT_DARK),
            color=get_color_from_hex(ACCENT))
        кнопка_настр.bind(on_release=self.сброс)
        полоса.add_widget(название)
        полоса.add_widget(кнопка_ист)
        полоса.add_widget(кнопка_настр)
        self.корень.add_widget(полоса)

    # ---------------- регистрация ----------------
    def экран_регистрации(self):
        блок = BoxLayout(orientation="vertical", spacing=12, padding=30)
        блок.add_widget(Label(
            text="[color=" + ACCENT + "][b]МАРК-85[/b][/color]\n\n"
                 "[color=" + TEXT_C + "]Придумайте кодовое слово доступа.\n"
                 "Оно останется только на этом телефоне.[/color]",
            markup=True, font_size="18sp", halign="center"))
        self.поле_кода = TextInput(multiline=False, password=False,
                                   font_size="18sp", size_hint=(1, None),
                                   height=48, background_color=get_color_from_hex(PANEL),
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
            self.добавить("МАРК-85",
                          "МАРК-85 активен. Код принят, сэр. Скажите или "
                          "напишите что-нибудь — или нажмите микрофон.")

    def сброс(self, кнопка):
        try:
            if os.path.exists(self.logic.config_path):
                os.remove(self.logic.config_path)
        except Exception:
            pass
        App.get_running_app().stop()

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
                            color=get_color_from_hex(ACCENT))
        кнопка_мик.bind(on_release=lambda i: self.микрофон())
        низ.add_widget(self.поле)
        низ.add_widget(кнопка_отп)
        низ.add_widget(кнопка_мик)
        self.корень.add_widget(self.чат)
        self.корень.add_widget(низ)

    def добавить(self, кто, текст):
        время = datetime.datetime.now().strftime("%H:%M")
        безопасный = текст.replace("[", "(").replace("]", ")")
        цвет_текста = ACCENT if кто == "МАРК-85" else TEXT_C
        метка = Label(markup=True, size_hint=(1, None), halign="left",
                      valign="top", font_size="15sp")
        метка.text = ("[color=" + DIM + "][" + кто + " · " + время +
                      "][/color]\n[color=" + цвет_текста + "]" +
                      безопасный + "[/color]")

        def подстрой(i, s):
            i.text_size = (s[0], None)

        метка.bind(size=подстрой)
        self.сетка.add_widget(метка)
        self.диалог.append((кто, текст))

    def обработать(self, текст):
        ответ = self.logic.ответ(текст)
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
        from kivy.clock import Clock
        Clock.schedule_once(lambda dt: self.обработать(текст), 0)

    # ---------------- история ----------------
    def окно_истории(self):
        блок = BoxLayout(orientation="vertical", spacing=8, padding=10)
        сетка = GridLayout(cols=2, size_hint=(1, None), spacing=6)
        сетка.bind(minimum_height=сетка.setter("height"))
        просмотр = ScrollView()
        просмотр.add_widget(сетка)
        показ = Label(text="", markup=True, font_size="14sp",
                      halign="left", valign="top", size_hint=(1, 1.6),
                      color=get_color_from_hex(TEXT_C))
        показ.bind(size=lambda i, s: setattr(i, "text_size", s))

        def открыть_файл(i):
            показ.text = self.logic.прочитать_сессию(i.text)

        for имя in self.logic.списка_сессий():
            кнопка = Button(text=имя, size_hint=(1, None), height=42,
                            background_normal="",
                            background_color=get_color_from_hex(ACCENT_DARK),
                            color=get_color_from_hex(ACCENT))
            кнопка.bind(on_release=открыть_файл)
            сетка.add_widget(кнопка)
        if not self.logic.списка_сессий():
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

    def on_stop(self):
        if self.диалог:
            self.logic.сохранить_сессию(self.диалог)


if __name__ == "__main__":
    MarkApp().run()
