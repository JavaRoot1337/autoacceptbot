from aiogram import Router

from bot.handlers.admin import (
    broadcast,
    channels,
    links,
    protection,
    settings,
    start,
    stats,
    welcome,
)

admin_router = Router(name="admin")
admin_router.include_routers(
    start.router,
    channels.router,
    protection.router,
    welcome.router,
    links.router,
    broadcast.router,
    stats.router,
    settings.router,
)

__all__ = ["admin_router"]
