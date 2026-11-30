from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.keyboards.callbacks import UserByeCB, UserCapCB, UserOpCB


def kb_captcha_one(req_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Подтвердить вход",
                    callback_data=UserCapCB(req_id=req_id, ans="ok").pack(),
                )
            ]
        ]
    )


def kb_captcha_random(req_id: int, valid_idx: int, total: int = 3) -> InlineKeyboardMarkup:
    row: list[InlineKeyboardButton] = []
    for idx in range(total):
        is_ok = idx == valid_idx
        row.append(
            InlineKeyboardButton(
                text="Войти" if is_ok else "•",
                callback_data=UserCapCB(req_id=req_id, ans="ok" if is_ok else f"no{idx}").pack(),
            )
        )
    return InlineKeyboardMarkup(inline_keyboard=[row])


def kb_captcha_math(req_id: int, options: list[int]) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(
            text=str(val),
            callback_data=UserCapCB(req_id=req_id, ans=str(val)).pack(),
        )
        for val in options
    ]
    return InlineKeyboardMarkup(inline_keyboard=[row])


def kb_op_channels(req_id: int, sponsors: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for sp in sponsors:
        url = sp.get("url")
        if url:
            rows.append([InlineKeyboardButton(text=str(sp.get("title", "Канал")), url=str(url))])
    rows.append(
        [
            InlineKeyboardButton(
                text="Проверить подписку",
                callback_data=UserOpCB(req_id=req_id).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_bye_poll(chat_id: int, invite_url: str | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if invite_url:
        rows.append([InlineKeyboardButton(text="Вернуться в канал", url=invite_url)])
    rows.append(
        [
            InlineKeyboardButton(
                text="Много постов",
                callback_data=UserByeCB(chat_id=chat_id, reason="spam").pack(),
            ),
            InlineKeyboardButton(
                text="Неактуально",
                callback_data=UserByeCB(chat_id=chat_id, reason="topic").pack(),
            ),
            InlineKeyboardButton(
                text="Случайно",
                callback_data=UserByeCB(chat_id=chat_id, reason="miss").pack(),
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)
