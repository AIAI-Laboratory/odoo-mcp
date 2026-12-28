"""Shared fakes for unit tests."""

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Call:
    """One recorded Odoo client call."""

    model: str
    method: str
    ids: list[int] | None = None
    context: dict[str, Any] | None = None
    params: dict[str, Any] = field(default_factory=dict)


class FakeOdooClient:
    """Fake ``OdooClient`` delegating to a handler callable."""

    def __init__(self, handler: Callable[[Call], Any]) -> None:
        """Store the handler used to produce fake Odoo responses.

        Args:
            handler: Callable receiving a :class:`Call` and returning
                the fake Odoo result (or an awaitable of it).
        """
        self._handler = handler
        self.calls: list[Call] = []

    async def call(
        self,
        model: str,
        method: str,
        *,
        ids: Any = None,
        context: Any = None,
        **params: Any,
    ) -> Any:
        """Record the call and return the handler result.

        Args:
            model: Odoo model name.
            method: Odoo model method name.
            ids: Optional record ids.
            context: Optional Odoo context override.
            **params: Additional named parameters.

        Returns:
            The handler result, awaited when awaitable.
        """
        call = Call(
            model=model,
            method=method,
            ids=list(ids) if ids is not None else None,
            context=dict(context) if context is not None else None,
            params=dict(params),
        )
        self.calls.append(call)
        result = self._handler(call)
        if inspect.isawaitable(result):
            result = await result
        return result
