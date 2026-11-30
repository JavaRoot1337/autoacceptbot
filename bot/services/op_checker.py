from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from bot.database.repositories.channels import Channel
from bot.services.notifier import Notifier
from bot.texts.ru import ALERT_OP_ERROR, esc

SUBSCRIBED_STATUSES = {"member", "administrator", "creator"}


@dataclass(slots=True)
class OPCheckResult:
    ok: bool
    missing: list[dict]


class OPChecker:
    def __init__(self, bot: Bot, notifier: Notifier) -> None:
        self.bot = bot
        self.notifier = notifier

    async def check_user(self, channel: Channel, user_id: int) -> OPCheckResult:
        if not channel.op_enabled or not channel.op_channels:
            return OPCheckResult(ok=True, missing=[])

        missing: list[dict] = []
        for sp in channel.op_channels:
            sp_id = int(sp["chat_id"])
            sp_title = str(sp.get("title", sp_id))
            try:
                member = await self.bot.get_chat_member(sp_id, user_id)
                is_sub = member.status in SUBSCRIBED_STATUSES or (
                    member.status == "restricted" and getattr(member, "is_member", False)
                )
                if not is_sub:
                    missing.append(sp)
            except (TelegramBadRequest, TelegramForbiddenError):
                await self.notifier.notify_owner(
                    ALERT_OP_ERROR.format(
                        sponsor=esc(sp_title),
                        sponsor_id=sp_id,
                        channel=esc(channel.title),
                    )
                )
                if not channel.op_bypass_on_error:
                    missing.append(sp)

        return OPCheckResult(ok=len(missing) == 0, missing=missing)
