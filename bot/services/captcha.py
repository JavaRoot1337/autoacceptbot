import random
from datetime import UTC, datetime, timedelta
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup

from bot.database.repositories.channels import Channel
from bot.database.repositories.templates import TemplateRepo
from bot.keyboards.user import kb_captcha_math, kb_captcha_one, kb_captcha_random
from bot.texts.ru import (
    CAPTCHA_BUTTON_PROMPT,
    CAPTCHA_MATH_PROMPT,
    esc,
    fmt_duration,
)


def generate_captcha_challenge(captcha_cfg: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    ctype = str(captcha_cfg.get("type", "button"))
    if ctype == "math":
        a = random.randint(2, 12)
        b = random.randint(2, 12)
        ans = a + b
        choices = {ans}
        while len(choices) < 4:
            delta = random.choice([-3, -2, -1, 1, 2, 3, 4])
            if ans + delta > 0:
                choices.add(ans + delta)
        options = list(choices)
        random.shuffle(options)
        return "math", {"a": a, "b": b, "answer": str(ans), "options": options}

    if ctype == "random":
        valid_idx = random.randint(0, 2)
        return "random", {"answer": "ok", "valid_idx": valid_idx}

    return "button", {"answer": "ok"}


def build_captcha_prompt_and_kb(
    req_id: int,
    channel_title: str,
    captcha_cfg: dict[str, Any],
    data: dict[str, Any],
) -> tuple[str, InlineKeyboardMarkup]:
    timeout_sec = int(captcha_cfg.get("timeout_sec", 600))
    ctype = str(data.get("type", captcha_cfg.get("type", "button")))
    title = esc(channel_title)
    if ctype == "math":
        text = CAPTCHA_MATH_PROMPT.format(channel_title=title, a=data["a"], b=data["b"])
        kb = kb_captcha_math(req_id, list(data["options"]))
        return text, kb
    if ctype == "random":
        text = CAPTCHA_BUTTON_PROMPT.format(
            channel_title=title, timeout=fmt_duration(timeout_sec)
        )
        kb = kb_captcha_random(req_id, int(data.get("valid_idx", 1)))
        return text, kb

    text = CAPTCHA_BUTTON_PROMPT.format(channel_title=title, timeout=fmt_duration(timeout_sec))
    return text, kb_captcha_one(req_id)


class CaptchaService:
    def __init__(self, bot: Bot, template_repo: TemplateRepo) -> None:
        self.bot = bot
        self.template_repo = template_repo

    async def send_challenge(
        self,
        req_id: int,
        target_chat_id: int,
        channel: Channel,
        data: dict[str, Any],
    ) -> int | None:
        text, kb = build_captcha_prompt_and_kb(req_id, channel.title, channel.captcha, data)
        try:
            msg = await self.bot.send_message(chat_id=target_chat_id, text=text, reply_markup=kb)
            return msg.message_id
        except (TelegramBadRequest, TelegramForbiddenError):
            return None

    async def schedule_cleanup(self, chat_id: int, message_id: int, delay_sec: int) -> None:
        if delay_sec <= 0:
            try:
                await self.bot.delete_message(chat_id=chat_id, message_id=message_id)
            except (TelegramBadRequest, TelegramForbiddenError):
                pass
            return
        delete_at = (datetime.now(UTC) + timedelta(seconds=delay_sec)).isoformat()
        await self.template_repo.add_service_message(chat_id, message_id, delete_at)
