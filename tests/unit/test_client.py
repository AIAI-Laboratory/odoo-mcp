import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from odoo_mcp.core.client import Json2Client
from odoo_mcp.core.errors import (
    OdooAuthError,
    OdooConnectionError,
    OdooNotFoundError,
    OdooServerError,
    OdooValidationError,
)
from odoo_mcp.core.schemas import Page, RecordRef


def make_client(handler, **kwargs):
    return Json2Client(
        "https://odoo.example.com/",
        SecretStr("key123"),
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


async def test_call_sends_json2_request_and_parses_json():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = request.read().decode()
        return httpx.Response(200, json=[[7, "WH/Stock"]])

    async with make_client(handler, database="prod") as client:
        result = await client.call(
            "stock.quant",
            "search_read",
            domain=[],
            fields=["id"],
            context={"lang": "vi_VN"},
        )

    assert result == [[7, "WH/Stock"]]
    assert seen["url"] == "https://odoo.example.com/json/2/stock.quant/search_read"
    assert seen["headers"]["authorization"] == "bearer key123"
    assert seen["headers"]["content-type"] == "application/json"
    assert seen["headers"]["x-odoo-database"] == "prod"
    assert seen["headers"]["user-agent"].startswith("odoo-mcp/")
    body = json.loads(seen["body"])
    assert "ids" not in body
    assert body == {
        "domain": [],
        "fields": ["id"],
        "context": {"lang": "vi_VN"},
    }


async def test_call_includes_ids_and_omits_database_header():
    bodies, headers = [], []

    def handler(request):
        headers.append(dict(request.headers))
        bodies.append(request.read())
        return httpx.Response(200, json=[{"id": 1}])

    async with make_client(handler) as client:
        await client.call("res.partner", "write", ids=[3, 4], vals={"name": "X"})

    assert "x-odoo-database" not in headers[0]
    body = json.loads(bodies[0])
    assert body == {"ids": [3, 4], "vals": {"name": "X"}}


async def test_call_without_ids_or_context_sends_empty_payload():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.read()))
        return httpx.Response(200, json=0)

    async with make_client(handler) as client:
        result = await client.call("res.partner", "search_count", domain=[])

    assert result == 0
    assert bodies == [{"domain": []}]


@pytest.mark.parametrize(
    "status,body,exc_type,text",
    [
        (
            401,
            {
                "name": "odoo.exceptions.AccessError",
                "message": "Invalid apikey",
                "debug": "TRACE key123",
            },
            OdooAuthError,
            "Invalid apikey",
        ),
        (
            403,
            {
                "name": "werkzeug.exceptions.Forbidden",
                "message": "Access denied",
                "debug": "TRACE",
            },
            OdooAuthError,
            "Access denied",
        ),
        (
            400,
            {
                "name": "odoo.exceptions.MissingError",
                "message": "Record not found",
                "debug": "TRACE",
            },
            OdooNotFoundError,
            "Record not found",
        ),
        (
            400,
            {
                "name": "odoo.exceptions.UserError",
                "message": "Invalid lot",
                "debug": "TRACE",
            },
            OdooValidationError,
            "Invalid lot",
        ),
        (
            404,
            {
                "name": "werkzeug.exceptions.NotFound",
                "message": "Unknown model",
                "debug": "TRACE",
            },
            OdooNotFoundError,
            "Unknown model",
        ),
        (
            422,
            {
                "name": "werkzeug.exceptions.UnprocessableEntity",
                "message": "Bad args",
                "debug": "TRACE",
            },
            OdooValidationError,
            "Bad args",
        ),
        (
            500,
            {
                "name": "builtins.ValueError",
                "message": "Boom",
                "debug": "TRACE",
            },
            OdooServerError,
            "Boom",
        ),
    ],
)
async def test_error_maps_and_strips_debug(caplog, status, body, exc_type, text):
    def handler(request):
        return httpx.Response(status, json=body)

    caplog.set_level(logging.DEBUG, logger="odoo_mcp.client")
    async with make_client(handler) as client:
        with pytest.raises(exc_type) as info:
            await client.call("stock.picking", "button_validate", ids=[1])
    assert text in str(info.value)
    assert "TRACE" not in str(info.value)
    assert "key123" not in str(info.value)
    assert "TRACE" in caplog.text
    assert "key123" not in caplog.text


async def test_error_message_and_debug_redact_api_key(caplog):
    def handler(request):
        return httpx.Response(
            401,
            json={
                "name": "odoo.exceptions.AccessError",
                "message": "Invalid apikey key123 for user",
                "debug": "TRACE with key123",
            },
        )

    caplog.set_level(logging.DEBUG, logger="odoo_mcp.client")
    async with make_client(handler) as client:
        with pytest.raises(OdooAuthError) as info:
            await client.call("stock.picking", "button_validate", ids=[1])
    assert str(info.value) == "Invalid apikey *** for user"
    assert "key123" not in str(info.value)
    assert "key123" not in caplog.text
    assert "TRACE with ***" in caplog.text


async def test_empty_secret_does_not_corrupt_error_or_debug(caplog):
    def handler(request):
        return httpx.Response(
            400,
            json={"name": "UserError", "message": "Bad request", "debug": "TRACE"},
        )

    caplog.set_level(logging.DEBUG, logger="odoo_mcp.client")
    async with Json2Client(
        "https://odoo.example.com/",
        SecretStr(""),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(OdooValidationError) as info:
            await client.call("res.partner", "search_count", domain=[])
    assert str(info.value) == "Bad request"
    assert "TRACE" in caplog.text


async def test_timeout_maps_to_connection_error():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    async with make_client(handler) as client:
        with pytest.raises(OdooConnectionError, match="timed out"):
            await client.call("res.partner", "search_count", domain=[])


async def test_transport_error_maps_to_connection_error():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    async with make_client(handler) as client:
        with pytest.raises(OdooConnectionError, match="Could not connect to Odoo"):
            await client.call("res.partner", "search_count", domain=[])


async def test_invalid_json_response_raises_server_error():
    def handler(request):
        return httpx.Response(200, content=b"not json")

    async with make_client(handler) as client:
        with pytest.raises(OdooServerError):
            await client.call("res.partner", "search_count", domain=[])


async def test_non_json_error_body_uses_http_status_fallback():
    def handler(request):
        return httpx.Response(502, text="bad gateway")

    async with make_client(handler) as client:
        with pytest.raises(OdooServerError, match="HTTP 502"):
            await client.call("res.partner", "search_count", domain=[])


@pytest.mark.parametrize(
    "exc_type,code",
    [
        (OdooAuthError, "auth_error"),
        (OdooValidationError, "validation_error"),
        (OdooNotFoundError, "not_found"),
        (OdooServerError, "server_error"),
        (OdooConnectionError, "connection_error"),
    ],
)
def test_error_codes(exc_type, code):
    exc = exc_type("boom")
    assert exc.message == "boom"
    assert str(exc) == "boom"
    assert exc.code == code


def test_record_ref_and_page_schemas():
    ref = RecordRef(id=7, name="WH/Stock")
    page = Page[RecordRef](items=[ref], total=1, limit=20, offset=0)
    assert page.model_dump() == {
        "items": [{"id": 7, "name": "WH/Stock"}],
        "total": 1,
        "limit": 20,
        "offset": 0,
    }
    assert page.items[0].name == "WH/Stock"
