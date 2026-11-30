import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aiogram.types import User

from bot.database.repositories.channels import Channel
from bot.database.repositories.lists import ListRepo
from bot.database.repositories.members import MemberRepo

FOREIGN_SCRIPT_RE = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF]"
)


@dataclass(slots=True)
class FilterDecision:
    outcome: str  # allow | bypass | decline | hold
    reason: str = ""


class FilterService:
    def __init__(self, list_repo: ListRepo, member_repo: MemberRepo) -> None:
        self.list_repo = list_repo
        self.member_repo = member_repo

    async def evaluate(
        self,
        channel: Channel,
        user: User,
        bio: str | None = None,
    ) -> FilterDecision:
        if await self.list_repo.is_whitelisted(channel.chat_id, user.id, user.username):
            return FilterDecision("bypass", "whitelist")

        if await self.list_repo.is_blacklisted(channel.chat_id, user.id, user.username):
            return FilterDecision("decline", "blacklist")

        cfg = channel.filters
        action = str(cfg.get("action", "decline"))

        if cfg.get("require_username") and not user.username:
            return FilterDecision(action, "no_username")

        full_text = " ".join(
            part for part in (user.first_name, user.last_name or "", bio or "") if part
        )
        lowered = full_text.lower()

        for word in cfg.get("stop_words", []):
            w = str(word).strip().lower()
            if w and w in lowered:
                return FilterDecision(action, f"stop_word:{w}")

        for pattern in cfg.get("regex_patterns", []):
            try:
                if re.search(str(pattern), full_text, re.IGNORECASE):
                    return FilterDecision(action, f"regex:{pattern}")
            except re.error:
                continue

        if cfg.get("block_foreign_scripts") and FOREIGN_SCRIPT_RE.search(full_text):
            return FilterDecision(action, "foreign_script")

        cooldown_max = int(cfg.get("cooldown_max", 0))
        if cooldown_max > 0:
            since = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
            joins_24h = await self.member_repo.count_joins_since(channel.chat_id, user.id, since)
            if joins_24h >= cooldown_max:
                cd_action = str(cfg.get("cooldown_action", action))
                return FilterDecision(cd_action, "cooldown")

        return FilterDecision("allow")
