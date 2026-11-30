"""Telegram user whitelist middleware for aiogram 3.x."""

from collections.abc import Awaitable, Callable
import logging
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

logger = logging.getLogger(__name__)


def is_authorized_user(user_id: int | None, allowed_user_id: int) -> bool:
    """Return True only when user_id is present and matches allowed_user_id."""
    return user_id is not None and user_id == allowed_user_id


class WhitelistMiddleware(BaseMiddleware):
    """Drop any Telegram update whose sender does not match the allowed user ID."""

    def __init__(self, allowed_user_id: int) -> None:
        super().__init__()
        self._allowed_user_id = allowed_user_id

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None)
        user_id = getattr(from_user, "id", None) if from_user is not None else None

        if not is_authorized_user(user_id, self._allowed_user_id):
            logger.warning("Unauthorized Telegram access attempt from user_id=%s", user_id)
            return None

        return await handler(event, data)
