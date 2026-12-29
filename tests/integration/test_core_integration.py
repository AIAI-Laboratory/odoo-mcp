"""Opt-in Odoo 19 core tool integration tests.

These tests run against a seeded development database. The lifecycle
test creates a product and removes it again before returning, including
on failure, but the suite should still never run against production.
"""

import uuid
from typing import Any

import pytest
from mcp import Client

RUN = uuid.uuid4().hex[:8]


def ok(result: Any) -> Any:
    """Assert a successful tool call and return its structured payload."""
    assert not result.is_error, "".join(
        c.text for c in result.content if c.type == "text"
    )
    payload = result.structured_content
    assert payload is not None
    return payload["result"] if set(payload) == {"result"} else payload


def err(result: Any) -> str:
    """Assert a failed tool call and return its text message."""
    assert result.is_error
    return "\n".join(c.text for c in result.content if c.type == "text")


@pytest.mark.integration
async def test_read_smoke_against_seeded_data(live_client: Client) -> None:
    """Read seeded models, schema, products, lots, stock and aggregates."""
    models = ok(
        await live_client.call_tool("list_models", {"query": "product.product"})
    )
    assert any(item["model"] == "product.product" for item in models["items"])

    schema = ok(
        await live_client.call_tool(
            "get_model_schema",
            {
                "model": "product.product",
                "attributes": ["type", "string"],
            },
        )
    )
    assert "x_warranty_months" in schema

    products = ok(
        await live_client.call_tool(
            "search_records",
            {
                "model": "product.product",
                "domain": [["name", "ilike", "Latitude"]],
                "fields": ["name", "tracking", "x_warranty_months"],
            },
        )
    )
    latitude = next(
        (item for item in products["items"] if item.get("x_warranty_months") == 24),
        None,
    )
    assert latitude is not None
    assert "Latitude" in latitude["name"]

    lots = ok(
        await live_client.call_tool(
            "search_records",
            {
                "model": "stock.lot",
                "domain": [["name", "ilike", "LOT-INK-2601"]],
                "fields": ["name", "product_id", "expiration_date"],
            },
        )
    )
    assert lots["items"]
    ink_lot = next(
        (item for item in lots["items"] if item["name"] == "LOT-INK-2601"),
        None,
    )
    assert ink_lot is not None
    assert ink_lot["expiration_date"]

    quants = ok(
        await live_client.call_tool(
            "search_records",
            {
                "model": "stock.quant",
                "fields": ["product_id", "location_id", "quantity"],
                "limit": 5,
            },
        )
    )
    assert isinstance(quants["items"], list)

    count = ok(
        await live_client.call_tool("count_records", {"model": "product.product"})
    )
    assert count >= 1

    first_id = latitude["id"]
    records = ok(
        await live_client.call_tool(
            "get_records",
            {
                "model": "product.product",
                "ids": [first_id],
                "fields": ["name"],
            },
        )
    )
    assert len(records) == 1
    assert records[0]["id"] == first_id
    assert "Latitude" in records[0]["name"]

    aggregates = ok(
        await live_client.call_tool(
            "aggregate_records",
            {
                "model": "stock.quant",
                "groupby": ["location_id"],
                "aggregates": ["quantity:sum"],
                "limit": 5,
            },
        )
    )
    assert isinstance(aggregates, list) and aggregates

    refs = ok(
        await live_client.call_tool(
            "name_search_records",
            {
                "model": "product.product",
                "name": "Latitude",
                "limit": 5,
            },
        )
    )
    assert refs
    assert any("Latitude" in ref["name"] for ref in refs)
    for ref in refs:
        assert isinstance(ref["id"], int)
        assert isinstance(ref["name"], str)


@pytest.mark.integration
async def test_policy_blocks_denied_models_and_reserved_actions(
    live_client: Client,
) -> None:
    """Reject denied models and reserved execute_action methods."""
    denied_model = err(
        await live_client.call_tool("search_records", {"model": "ir.model"})
    )
    assert "is not allowed" in denied_model

    denied_action = err(
        await live_client.call_tool(
            "execute_action",
            {
                "model": "product.product",
                "method": "write",
                "ids": [1],
                "params": {"vals": {"name": "Blocked"}},
            },
        )
    )
    assert "execute_action" in denied_action

    denied_schema = err(
        await live_client.call_tool("get_model_schema", {"model": "res.users"})
    )
    assert "is not allowed" in denied_schema

    partner_count = ok(
        await live_client.call_tool("count_records", {"model": "res.partner"})
    )
    assert isinstance(partner_count, int) and partner_count >= 0


@pytest.mark.integration
async def test_generic_crud_and_custom_field_lifecycle(
    live_client: Client,
) -> None:
    """Create, read, update, default_get, delete and verify a product."""
    product_id: int | None = None
    deleted = False
    try:
        created = ok(
            await live_client.call_tool(
                "create_records",
                {
                    "model": "product.product",
                    "vals_list": [
                        {
                            "name": f"Core IT {RUN}",
                            "type": "consu",
                            "is_storable": True,
                            "tracking": "none",
                            "x_warranty_months": 12,
                        }
                    ],
                },
            )
        )
        assert isinstance(created, list) and len(created) == 1
        product_id = created[0]
        assert isinstance(product_id, int) and product_id > 0

        detail = ok(
            await live_client.call_tool(
                "get_records",
                {
                    "model": "product.product",
                    "ids": [product_id],
                    "fields": ["name", "x_warranty_months"],
                },
            )
        )
        assert detail[0]["name"] == f"Core IT {RUN}"
        assert detail[0]["x_warranty_months"] == 12

        updated = ok(
            await live_client.call_tool(
                "update_records",
                {
                    "model": "product.product",
                    "ids": [product_id],
                    "vals": {"list_price": 2.5, "x_warranty_months": 24},
                },
            )
        )
        assert updated is True

        updated_page = ok(
            await live_client.call_tool(
                "search_records",
                {
                    "model": "product.product",
                    "domain": [["id", "=", product_id]],
                    "fields": ["id", "list_price", "x_warranty_months"],
                },
            )
        )
        assert updated_page["total"] == 1
        assert len(updated_page["items"]) == 1
        item = updated_page["items"][0]
        assert item["id"] == product_id
        assert item["list_price"] == 2.5
        assert item["x_warranty_months"] == 24

        defaults = ok(
            await live_client.call_tool(
                "execute_action",
                {
                    "model": "product.product",
                    "method": "default_get",
                    "params": {"fields_list": ["type"]},
                },
            )
        )
        assert isinstance(defaults, dict)
        assert "type" in defaults

        deleted_result = ok(
            await live_client.call_tool(
                "delete_records",
                {"model": "product.product", "ids": [product_id]},
            )
        )
        assert deleted_result is True
        deleted = True

        remaining = ok(
            await live_client.call_tool(
                "count_records",
                {
                    "model": "product.product",
                    "domain": [["id", "=", product_id]],
                },
            )
        )
        assert remaining == 0
    finally:
        if product_id is not None and not deleted:
            await live_client.call_tool(
                "delete_records",
                {"model": "product.product", "ids": [product_id]},
            )
