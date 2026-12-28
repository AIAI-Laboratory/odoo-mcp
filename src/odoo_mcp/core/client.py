"""Odoo client protocol and Odoo 19 External JSON-2 API implementation."""

import logging
from collections.abc import Mapping, Sequence
from types import TracebackType
from typing import Any, Protocol, Self

import httpx
from pydantic import SecretStr

from odoo_mcp import __version__
from odoo_mcp.core.errors import (
    OdooAuthError,
    OdooConnectionError,
    OdooError,
    OdooNotFoundError,
    OdooServerError,
    OdooValidationError,
)

logger = logging.getLogger("odoo_mcp.client")


class OdooClient(Protocol):
    """Protocol for Odoo clients used by domain services."""

    async def call(
        self,
        model: str,
        method: str,
        *,
        ids: Sequence[int] | None = None,
        context: Mapping[str, Any] | None = None,
        **params: Any,
    ) -> Any:
        """Call an Odoo model method and return its decoded JSON result.

        Args:
            model: Odoo model name, e.g. ``stock.quant``.
            method: Model method name, e.g. ``search_read``.
            ids: Optional record ids sent as the JSON-2 ``ids`` parameter.
            context: Optional Odoo context override.
            **params: Additional named parameters for the method call.

        Returns:
            The decoded JSON value returned by Odoo.
        """
        ...


class Json2Client:
    """Async client for the Odoo 19 External JSON-2 API (``/json/2/``)."""

    def __init__(
        self,
        base_url: str,
        api_key: SecretStr,
        *,
        database: str | None = None,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """Configure the HTTP client for an Odoo instance.

        Args:
            base_url: Base URL of the Odoo server.
            api_key: Odoo API key, kept as a secret.
            database: Optional database name sent as ``X-Odoo-Database``.
            timeout: Request timeout in seconds.
            transport: Optional httpx transport, useful for tests.
        """
        self._base_url = str(base_url).rstrip("/")
        self._api_key = api_key
        self._timeout = timeout
        headers = {
            "Authorization": f"bearer {api_key.get_secret_value()}",
            "Content-Type": "application/json",
            "User-Agent": f"odoo-mcp/{__version__}",
        }
        if database:
            headers["X-Odoo-Database"] = database
        self._http = httpx.AsyncClient(
            base_url=f"{self._base_url}/json/2/",
            timeout=timeout,
            transport=transport,
            headers=headers,
        )

    async def call(
        self,
        model: str,
        method: str,
        *,
        ids: Sequence[int] | None = None,
        context: Mapping[str, Any] | None = None,
        **params: Any,
    ) -> Any:
        """Call ``model.method`` through the JSON-2 API without retries.

        Args:
            model: Odoo model name, e.g. ``stock.quant``.
            method: Model method name, e.g. ``search_read``.
            ids: Optional record ids sent as the JSON-2 ``ids`` parameter.
            context: Optional Odoo context override.
            **params: Additional named parameters for the method call.

        Returns:
            The decoded JSON value returned by Odoo.

        Raises:
            OdooAuthError: On HTTP 401/403 responses.
            OdooValidationError: On HTTP 400/422 validation errors.
            OdooNotFoundError: On HTTP 404 or ``MissingError`` responses.
            OdooServerError: On HTTP 5xx responses or invalid JSON.
            OdooConnectionError: On network errors or timeouts.
            OdooError: On any other non-200 response.
        """
        payload: dict[str, Any] = dict(params)
        if ids is not None:
            payload["ids"] = list(ids)
        if context is not None:
            payload["context"] = dict(context)
        try:
            response = await self._http.post(f"{model}/{method}", json=payload)
        except httpx.TimeoutException as exc:
            raise OdooConnectionError(
                f"Odoo request timed out after {self._timeout:g} seconds"
            ) from exc
        except httpx.HTTPError as exc:
            raise OdooConnectionError(f"Could not connect to Odoo: {exc}") from exc
        if response.status_code == 200:
            try:
                return response.json()
            except ValueError as exc:
                raise OdooServerError("Odoo returned an invalid JSON response") from exc
        raise self._map_error(response)

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self._http.aclose()

    async def __aenter__(self) -> Self:
        """Enter the async context manager and return this client."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the underlying HTTP client when leaving the context."""
        await self.aclose()

    def _map_error(self, response: httpx.Response) -> OdooError:
        """Map a non-200 HTTP response to a safe Odoo error.

        Args:
            response: The non-200 HTTP response from Odoo.

        Returns:
            An ``OdooError`` subclass with only the safe error message.
        """
        status = response.status_code
        body: dict[str, Any] = {}
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            body = parsed
        secret = self._api_key.get_secret_value()
        name = str(body.get("name") or "")
        message = str(body.get("message") or name or f"HTTP {status}")
        debug = body.get("debug")
        redacted_debug = str(debug) if debug else ""
        if secret:
            message = message.replace(secret, "***")
            if debug:
                redacted_debug = redacted_debug.replace(secret, "***")
        if debug:
            logger.debug(
                "Odoo error response %s (%s): %s", status, name, redacted_debug
            )
        error_type: type[OdooError]
        if status in (401, 403):
            error_type = OdooAuthError
        elif status == 404 or name.endswith("MissingError"):
            error_type = OdooNotFoundError
        elif status in (400, 422):
            error_type = OdooValidationError
        elif status >= 500:
            error_type = OdooServerError
        else:
            error_type = OdooError
        return error_type(message)
