from __future__ import annotations

import inspect
from typing import Any, Awaitable, Callable


async def call_maybe_async(
    func: Callable[..., Any | Awaitable[Any]],
    *args: Any,
    **kwargs: Any,
) -> Any:
    result = func(*args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result
