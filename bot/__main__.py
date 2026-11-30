import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from bot.config import Settings
from bot.database import Database
from bot.database.migrations import run_migrations
from bot.database.repositories import (
    AdminRepo,
    BroadcastRepo,
    ChannelRepo,
    LinkRepo,
    ListRepo,
    MemberRepo,
    RequestRepo,
    TemplateRepo,
    UserRepo,
)
from bot.handlers import admin_router, chat_members, join_requests, user_flow
from bot.middlewares import AdminAuthMiddleware, AntifloodMiddleware
from bot.services import (
    AntiraidService,
    ApproveQueue,
    Broadcaster,
    CaptchaService,
    FilterService,
    Notifier,
    OPChecker,
    Scheduler,
    UIManager,
    WelcomeService,
)

ALLOWED_UPDATES = [
    "message",
    "callback_query",
    "chat_join_request",
    "chat_member",
    "my_chat_member",
]


async def run() -> None:
    cfg = Settings()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("bot")

    db = Database(cfg.db_path)
    await db.connect()
    await run_migrations(db)

    admin_repo = AdminRepo(db)
    broadcast_repo = BroadcastRepo(db)
    channel_repo = ChannelRepo(db)
    link_repo = LinkRepo(db)
    list_repo = ListRepo(db)
    member_repo = MemberRepo(db)
    request_repo = RequestRepo(db)
    template_repo = TemplateRepo(db)
    user_repo = UserRepo(db)

    bot = Bot(
        token=cfg.bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    ui = UIManager(bot, admin_repo)
    notifier = Notifier(bot, admin_repo, cfg.owner_id)
    antiraid = AntiraidService()
    filter_service = FilterService(list_repo, member_repo)
    captcha_service = CaptchaService(bot, template_repo)
    op_checker = OPChecker(bot, notifier)
    welcome = WelcomeService(bot, template_repo, user_repo)
    approve_queue = ApproveQueue(
        bot=bot,
        channel_repo=channel_repo,
        request_repo=request_repo,
        link_repo=link_repo,
        member_repo=member_repo,
        user_repo=user_repo,
        welcome=welcome,
        notifier=notifier,
        rate_per_sec=cfg.queue_rate_per_sec,
    )
    broadcaster = Broadcaster(bot, broadcast_repo, user_repo, welcome)
    scheduler = Scheduler(
        bot=bot,
        db=db,
        backup_dir=cfg.backup_dir,
        channel_repo=channel_repo,
        request_repo=request_repo,
        template_repo=template_repo,
        broadcast_repo=broadcast_repo,
        member_repo=member_repo,
        user_repo=user_repo,
        admin_repo=admin_repo,
        approve_queue=approve_queue,
        welcome=welcome,
        notifier=notifier,
    )

    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(AntifloodMiddleware())
    dp.callback_query.outer_middleware(AntifloodMiddleware())
    dp.message.middleware(AdminAuthMiddleware(cfg.owner_id, admin_repo))
    dp.callback_query.middleware(AdminAuthMiddleware(cfg.owner_id, admin_repo))

    dp.include_routers(
        admin_router,
        user_flow.router,
        join_requests.router,
        chat_members.router,
    )

    deps = {
        "db": db,
        "admin_repo": admin_repo,
        "broadcast_repo": broadcast_repo,
        "channel_repo": channel_repo,
        "link_repo": link_repo,
        "list_repo": list_repo,
        "member_repo": member_repo,
        "request_repo": request_repo,
        "template_repo": template_repo,
        "user_repo": user_repo,
        "ui": ui,
        "notifier": notifier,
        "antiraid": antiraid,
        "filter_service": filter_service,
        "captcha_service": captcha_service,
        "op_checker": op_checker,
        "welcome": welcome,
        "approve_queue": approve_queue,
        "broadcaster": broadcaster,
        "scheduler": scheduler,
    }

    approve_queue.start()
    scheduler.start()
    logger.info("Bot starting polling")

    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES, **deps)
    finally:
        logger.info("Shutting down workers")
        await broadcaster.stop_all()
        await scheduler.stop()
        await approve_queue.stop(drain_sec=10.0)
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(run())
