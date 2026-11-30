from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup, Message

from bot.database.repositories.admin import AdminRepo


class UIManager:
    def __init__(self, bot: Bot, admin_repo: AdminRepo) -> None:
        self.bot = bot
        self.admin_repo = admin_repo

    async def delete_user_message(self, message: Message) -> None:
        try:
            await message.delete()
        except (TelegramBadRequest, TelegramForbiddenError):
            pass

    async def show_screen(
        self,
        user_id: int,
        text: str,
        reply_markup: InlineKeyboardMarkup | None = None,
        prefer_message: Message | None = None,
    ) -> Message:
        key = f"ui_msg:{user_id}"
        target_msg_id: int | None = None

        if prefer_message is not None and prefer_message.from_user and prefer_message.from_user.is_bot:
            target_msg_id = prefer_message.message_id
        else:
            saved = await self.admin_repo.get_setting(key)
            if isinstance(saved, int):
                target_msg_id = saved

        if target_msg_id is not None:
            try:
                edited = await self.bot.edit_message_text(
                    chat_id=user_id,
                    message_id=target_msg_id,
                    text=text,
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
                if isinstance(edited, Message):
                    await self.admin_repo.set_setting(key, edited.message_id)
                    return edited
            except TelegramBadRequest as e:
                if "message is not modified" in str(e).lower():
                    if prefer_message is not None:
                        return prefer_message
                # Fall through to sending a fresh screen if message was deleted or cannot be edited
            except TelegramForbiddenError:
                pass

        sent = await self.bot.send_message(
            chat_id=user_id,
            text=text,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )
        await self.admin_repo.set_setting(key, sent.message_id)
        if target_msg_id is not None and target_msg_id != sent.message_id:
            try:
                await self.bot.delete_message(chat_id=user_id, message_id=target_msg_id)
            except (TelegramBadRequest, TelegramForbiddenError):
                pass
        return sent
