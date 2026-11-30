"""Auto-dispatch checkout when exactly one payment method is usable.

Instead of rendering the "choose payment method" screen with a single
button, the lone provider callback is replayed through the dispatcher as a
synthetic ``CallbackQuery``. The provider handler then runs with the usual
middlewares and service injection, exactly as if the user had tapped the
button.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

from aiogram import Bot, Dispatcher, types
from pydantic import PrivateAttr

logger = logging.getLogger(__name__)


class _AutoCallbackQuery(types.CallbackQuery):
    """Synthetic callback whose ``answer()`` is forwarded to the real query.

    The auto-generated ``id`` does not exist on Telegram's side, so a raw
    ``answer()`` would fail with "query id is invalid" and abort provider
    handlers that call it unguarded. Forwarding to the originating callback
    keeps the user-facing toast behaviour intact.
    """

    _source: types.CallbackQuery | None = PrivateAttr(default=None)

    async def answer(self, *args: Any, **kwargs: Any) -> bool:
        source = self._source
        if source is None:
            return True
        try:
            await source.answer(*args, **kwargs)
        except Exception:
            logger.debug("auto payment callback answer failed", exc_info=True)
        return True


async def dispatch_lone_payment_method(
    *,
    dispatcher: Dispatcher,
    bot: Bot,
    source: types.CallbackQuery,
    methods: list[tuple[str, str]],
) -> bool:
    """Replay the single usable payment method callback. Returns True when dispatched."""

    if len(methods) != 1:
        return False
    callback_data = str(methods[0][0] or "")
    if not callback_data:
        return False

    query = _AutoCallbackQuery(
        id=f"auto-{secrets.token_hex(8)}",
        from_user=source.from_user,
        message=source.message,
        chat_instance=source.chat_instance or "auto",
        data=callback_data,
    )
    query._source = source

    update = types.Update(
        # Negative ids can never collide with real Telegram update ids.
        update_id=-secrets.randbelow(2**30) - 1,
        callback_query=query,
    )
    # Pre-mount the bot so feed_update skips its model_dump/model_validate
    # roundtrip, which would strip the _AutoCallbackQuery subclass.
    query.as_(bot)
    update.as_(bot)
    try:
        await dispatcher.feed_update(bot, update)
    except Exception:
        logger.exception("Failed to auto-dispatch payment callback %s", callback_data)
        return False
    return True
