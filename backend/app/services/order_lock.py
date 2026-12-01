"""Serialize order discovery and local lifecycle changes in the single backend."""

import asyncio
from functools import wraps

order_state_lock = asyncio.Lock()


def serialized_order_update(function):
    @wraps(function)
    async def wrapped(*args, **kwargs):
        async with order_state_lock:
            return await function(*args, **kwargs)

    return wrapped
