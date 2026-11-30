import html
import re
from datetime import timedelta, timezone

MODE_LABELS = {
    "instant": "Мгновенный",
    "delay": "Отложенный",
    "hold": "Пауза",
}

CAPTCHA_TYPE_LABELS = {
    "button": "1 кнопка",
    "random": "Рандом",
    "math": "Пример",
}

PERM_LABELS = {
    "stats": "Статистика",
    "broadcast": "Рассылки",
    "requests": "Заявки и фильтры",
    "channels": "Настройки канала",
}

USER_START_STUB = (
    "Бот обрабатывает заявки на вступление в каналы.\n"
    "Откройте пригласительную ссылку нужного канала, чтобы подать заявку."
)

DEFAULT_WELCOME_TEXT = "Заявка в «{channel_title}» одобрена."

DEFAULT_BYE_TEXT = (
    "Вы вышли из канала «{channel_title}».\n"
    "Если это произошло случайно, можете подать заявку снова."
)

CAPTCHA_BUTTON_PROMPT = (
    "Канал: {channel_title}\n"
    "Подтвердите, что вы не бот — нажмите кнопку ниже в течение {timeout}."
)

CAPTCHA_MATH_PROMPT = (
    "Канал: {channel_title}\n"
    "Выберите верный ответ, чтобы попасть в канал: {a} + {b} = ?"
)

CAPTCHA_PASSED_INSTANT = "Проверка пройдена. Заявка в «{channel_title}» одобрена."
CAPTCHA_PASSED_QUEUED = "Проверка пройдена. Заявка поставлена в очередь на одобрение."
CAPTCHA_TIMEOUT_MSG = (
    "Время проверки вышло, заявка в «{channel_title}» отклонена. "
    "Подайте её заново по ссылке."
)
CAPTCHA_REMINDER_MSG = (
    "Напоминание: завершите проверку для канала «{channel_title}», "
    "иначе заявка будет отклонена."
)

OP_PROMPT = (
    "Чтобы заявка в «{channel_title}» была одобрена, "
    "подпишитесь на каналы ниже и нажмите «Проверить подписку»."
)
OP_NOT_SUBSCRIBED = (
    "Подписка не найдена. Проверьте, что вступили во все каналы из списка, "
    "и нажмите ещё раз."
)

ALERT_CHANNEL_DETECTED = (
    "Подключён канал: {title} ({chat_id})\n"
    "Статус: Пауза (автоприём выключен)\n\n"
    "Откройте настройки, чтобы выбрать режим приёма."
)

ALERT_ANTIRAID = (
    "Анти-рейд: {title}\n"
    "Поступило {count} заявок за {window} сек (порог: {threshold}).\n"
    "Режим переключён: {action_label}."
)

ALERT_NO_RIGHTS = (
    "Нет прав в канале «{title}».\n"
    "Выдайте боту право «Пригласительные ссылки», иначе он не сможет принимать заявки."
)

ALERT_OP_ERROR = (
    "Ошибка проверки ОП в канале-спонсоре «{sponsor}» ({sponsor_id}) для «{channel}».\n"
    "Проверьте, что бот остался администратором спонсора."
)


def esc(value: str | None) -> str:
    return html.escape(value or "", quote=False)


def fmt_num(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def fmt_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} сек"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} мин"
    hours = minutes // 60
    rem_min = minutes % 60
    if rem_min == 0:
        return f"{hours} ч"
    return f"{hours} ч {rem_min} мин"


def parse_tz_offset(tz_str: str) -> timezone:
    m = re.fullmatch(r"UTC([+-])(\d{1,2})(?::(\d{2}))?", tz_str.strip().upper())
    if not m:
        return timezone(timedelta(hours=3))
    sign = 1 if m.group(1) == "+" else -1
    hours = int(m.group(2))
    mins = int(m.group(3) or 0)
    return timezone(timedelta(hours=sign * hours, minutes=sign * mins))


def format_delay_label(delay_min: int, delay_max: int) -> str:
    if delay_min <= 0 and delay_max <= 0:
        return "Нет"
    if delay_min == delay_max or delay_max <= 0:
        return fmt_duration(delay_min)
    return f"{delay_min}–{delay_max} сек"
