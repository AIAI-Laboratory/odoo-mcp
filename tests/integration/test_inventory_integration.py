"""Opt-in Odoo 19 inventory integration tests.

These tests mutate the development database: they create products, lots,
stock adjustments and transfers, and never delete their records. Run them
only against a seeded development stack; never run them against production.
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
    """Read seeded products, lots, stock, locations and transfers."""
    warehouses = ok(await live_client.call_tool("list_warehouses", {}))
    assert isinstance(warehouses, list)
    by_code = {warehouse["code"]: warehouse for warehouse in warehouses}
    assert {"WH", "DN"} <= set(by_code)
    assert by_code["WH"]["stock_location"] is not None
    wh_id = by_code["WH"]["id"]

    products = ok(
        await live_client.call_tool(
            "search_products",
            {
                "query": "Latitude",
                "tracking": "serial",
                "extra_fields": ["x_warranty_months"],
            },
        )
    )
    assert products["total"] >= 1
    latitude = next(
        (
            item
            for item in products["items"]
            if item["extra"].get("x_warranty_months") == 24
        ),
        None,
    )
    assert latitude is not None
    detail = ok(
        await live_client.call_tool(
            "get_product",
            {
                "product_id": latitude["id"],
                "extra_fields": ["x_warranty_months"],
            },
        )
    )
    assert "Latitude" in detail["name"]
    assert detail["extra"]["x_warranty_months"] == 24

    lots = ok(
        await live_client.call_tool(
            "search_lots",
            {"query": "LOT-INK", "extra_fields": ["expiration_date"]},
        )
    )
    ink_lot = next(
        (item for item in lots["items"] if item["name"] == "LOT-INK-2601"), None
    )
    assert ink_lot is not None
    assert ink_lot["product"] is not None
    assert ink_lot["extra"]["expiration_date"]

    described = ok(
        await live_client.call_tool(
            "describe_model", {"model": "product.product", "query": "warranty"}
        )
    )
    assert any(
        field["name"] == "x_warranty_months" and field["type"] == "integer"
        for field in described["fields"]
    )

    levels = ok(await live_client.call_tool("get_stock_levels", {"limit": 100}))
    assert levels["items"]
    for level in levels["items"]:
        assert level["product"] is not None and "id" in level["product"]
        assert level["location"] is not None and "id" in level["location"]
        assert isinstance(level["quantity"], (int, float))

    locations = ok(
        await live_client.call_tool(
            "search_locations",
            {"warehouse_id": wh_id, "usage": "internal", "limit": 100},
        )
    )
    assert {"Kệ A1", "Kệ A2"} <= {loc["name"] for loc in locations["items"]}

    assigned = ok(
        await live_client.call_tool(
            "search_transfers", {"query": "SO-2026-0051", "state": "assigned"}
        )
    )
    assert assigned["total"] == 1
    assert len(assigned["items"]) == 1
    transfer = ok(
        await live_client.call_tool(
            "get_transfer", {"picking_id": assigned["items"][0]["id"]}
        )
    )
    assert transfer["moves"]
    assert transfer["move_lines"]
    for line in transfer["move_lines"]:
        assert line["product"] is not None and "id" in line["product"]
        assert line["location"] is not None and "id" in line["location"]

    draft = ok(
        await live_client.call_tool(
            "search_transfers", {"query": "PO-2026-0018", "state": "draft"}
        )
    )
    assert draft["total"] >= 1
    assert any(item["state"] == "draft" for item in draft["items"])

    unknown_error = err(
        await live_client.call_tool(
            "search_products", {"query": "Paper", "extra_fields": ["nope"]}
        )
    )
    assert "Unknown field 'nope'" in unknown_error
    assert "not allowed" in err(
        await live_client.call_tool("describe_model", {"model": "res.partner"})
    )
    not_found_error = err(
        await live_client.call_tool("get_transfer", {"picking_id": 999999999})
    )
    assert "not found" in not_found_error.lower() or (
        "does not exist" in not_found_error.lower()
    )


@pytest.mark.integration
async def test_untracked_product_write_flow_and_extra_values(
    live_client: Client,
) -> None:
    """Create, adjust, update and ship an untracked product."""
    warehouses = ok(await live_client.call_tool("list_warehouses", {}))
    wh = next(item for item in warehouses if item["code"] == "WH")
    wh_id = wh["id"]
    wh_stock_id = wh["stock_location"]["id"]

    created = ok(
        await live_client.call_tool(
            "create_product",
            {
                "name": f"Integration Paper {RUN}",
                "sku": f"INT-PAPER-{RUN}",
                "product_type": "consu",
                "is_storable": True,
                "tracking": "none",
                "list_price": 1.5,
                "extra_values": {"x_warranty_months": 12},
            },
        )
    )
    product_id = created["id"]
    assert isinstance(product_id, int) and product_id > 0
    assert created["sku"] == f"INT-PAPER-{RUN}"
    assert created["tracking"] == "none"
    assert created["extra"]["x_warranty_months"] == 12
    detail = ok(
        await live_client.call_tool(
            "get_product",
            {"product_id": product_id, "extra_fields": ["x_warranty_months"]},
        )
    )
    assert detail["extra"]["x_warranty_months"] == 12

    adjusted = ok(
        await live_client.call_tool(
            "adjust_stock",
            {
                "product_id": product_id,
                "location_id": wh_stock_id,
                "quantity": 10,
                "reason": "integration count",
            },
        )
    )
    assert adjusted["quantity"] == 10
    assert adjusted["available_quantity"] == 10
    levels = ok(
        await live_client.call_tool(
            "get_stock_levels", {"product_id": product_id, "include_zero": True}
        )
    )
    assert len(levels["items"]) == 1
    assert levels["items"][0]["location"]["id"] == wh_stock_id
    assert levels["items"][0]["quantity"] == 10

    ok(
        await live_client.call_tool(
            "update_product",
            {
                "product_id": product_id,
                "sku": f"INT-PAPER-{RUN}-B",
                "list_price": 2.0,
                "extra_values": {"x_warranty_months": 24},
            },
        )
    )
    detail = ok(
        await live_client.call_tool(
            "get_product",
            {"product_id": product_id, "extra_fields": ["x_warranty_months"]},
        )
    )
    assert detail["sku"] == f"INT-PAPER-{RUN}-B"
    assert detail["list_price"] == 2.0
    assert detail["extra"]["x_warranty_months"] == 24

    picking = ok(
        await live_client.call_tool(
            "create_transfer",
            {
                "transfer_type": "outgoing",
                "warehouse_id": wh_id,
                "lines": [{"product_id": product_id, "quantity": 2}],
                "origin": f"INT-{RUN}",
            },
        )
    )
    assert picking["state"] == "assigned"
    done = ok(
        await live_client.call_tool("validate_transfer", {"picking_id": picking["id"]})
    )
    assert done["state"] == "done"
    levels = ok(
        await live_client.call_tool(
            "get_stock_levels", {"product_id": product_id, "include_zero": True}
        )
    )
    assert sum(item["quantity"] for item in levels["items"]) == 8

    assert err(
        await live_client.call_tool(
            "create_product",
            {"name": f"Bad {RUN}", "extra_values": {"type": "service"}},
        )
    )
    assert "Unknown field 'nope'" in err(
        await live_client.call_tool(
            "create_product",
            {"name": f"Bad {RUN}", "extra_values": {"nope": 1}},
        )
    )
    assert err(
        await live_client.call_tool(
            "create_product",
            {
                "name": f"Bad2 {RUN}",
                "product_type": "service",
                "tracking": "lot",
            },
        )
    )


@pytest.mark.integration
async def test_lot_lifecycle_internal_outgoing_and_adjust_stock(
    live_client: Client,
) -> None:
    """Receive, move, ship and adjust a lot-tracked product on a child shelf."""
    warehouses = ok(await live_client.call_tool("list_warehouses", {}))
    wh = next(item for item in warehouses if item["code"] == "WH")
    wh_id = wh["id"]
    wh_stock_id = wh["stock_location"]["id"]
    locations = ok(
        await live_client.call_tool(
            "search_locations",
            {"warehouse_id": wh_id, "usage": "internal", "limit": 100},
        )
    )
    shelf_ids = {loc["name"]: loc["id"] for loc in locations["items"]}
    assert "Kệ A1" in shelf_ids and "Kệ A2" in shelf_ids
    shelf_a1_id = shelf_ids["Kệ A1"]

    created = ok(
        await live_client.call_tool(
            "create_product",
            {
                "name": f"Integration Ink {RUN}",
                "sku": f"INT-INK-{RUN}",
                "product_type": "consu",
                "is_storable": True,
                "tracking": "lot",
            },
        )
    )
    product_id = created["id"]
    lot_name = f"INT-LOT-{RUN}"

    incoming = ok(
        await live_client.call_tool(
            "create_transfer",
            {
                "transfer_type": "incoming",
                "warehouse_id": wh_id,
                "lines": [
                    {"product_id": product_id, "quantity": 7, "lot_name": lot_name}
                ],
                "origin": f"IN-{RUN}",
            },
        )
    )
    assert incoming["state"] == "assigned"
    incoming_done = ok(
        await live_client.call_tool("validate_transfer", {"picking_id": incoming["id"]})
    )
    assert incoming_done["state"] == "done"

    lots = ok(
        await live_client.call_tool(
            "search_lots", {"product_id": product_id, "query": lot_name}
        )
    )
    assert lots["total"] == 1
    assert len(lots["items"]) == 1
    lot = lots["items"][0]
    assert lot["name"] == lot_name
    assert lot["product"]["id"] == product_id
    assert lot["product_qty"] == 7
    lot_id = lot["id"]

    internal = ok(
        await live_client.call_tool(
            "create_transfer",
            {
                "transfer_type": "internal",
                "warehouse_id": wh_id,
                "source_location_id": wh_stock_id,
                "destination_location_id": shelf_a1_id,
                "lines": [{"product_id": product_id, "quantity": 7, "lot_id": lot_id}],
                "origin": f"INT-{RUN}",
            },
        )
    )
    assert internal["state"] == "assigned"
    internal_done = ok(
        await live_client.call_tool("validate_transfer", {"picking_id": internal["id"]})
    )
    assert internal_done["state"] == "done"
    levels = ok(
        await live_client.call_tool(
            "get_stock_levels", {"product_id": product_id, "lot_id": lot_id}
        )
    )
    assert len(levels["items"]) == 1
    assert levels["items"][0]["location"]["id"] == shelf_a1_id
    assert levels["items"][0]["quantity"] == 7

    outgoing = ok(
        await live_client.call_tool(
            "create_transfer",
            {
                "transfer_type": "outgoing",
                "warehouse_id": wh_id,
                "lines": [{"product_id": product_id, "quantity": 3, "lot_id": lot_id}],
                "origin": f"OUT-{RUN}",
            },
        )
    )
    assert outgoing["state"] == "assigned"
    detail = ok(
        await live_client.call_tool("get_transfer", {"picking_id": outgoing["id"]})
    )
    assert any(
        line["lot"]
        and line["lot"]["id"] == lot_id
        and line["location"]
        and line["location"]["id"] == shelf_a1_id
        and line["quantity"] == 3
        for line in detail["move_lines"]
    )
    outgoing_done = ok(
        await live_client.call_tool("validate_transfer", {"picking_id": outgoing["id"]})
    )
    assert outgoing_done["state"] == "done"
    levels = ok(
        await live_client.call_tool(
            "get_stock_levels", {"product_id": product_id, "lot_id": lot_id}
        )
    )
    assert len(levels["items"]) == 1
    assert levels["items"][0]["location"]["id"] == shelf_a1_id
    assert levels["items"][0]["quantity"] == 4

    adjusted = ok(
        await live_client.call_tool(
            "adjust_stock",
            {
                "product_id": product_id,
                "location_id": shelf_a1_id,
                "quantity": 2,
                "lot_id": lot_id,
                "reason": f"lot count {RUN}",
            },
        )
    )
    assert adjusted["quantity"] == 2
    assert adjusted["lot"]["id"] == lot_id
    lots = ok(
        await live_client.call_tool(
            "search_lots", {"product_id": product_id, "query": lot_name}
        )
    )
    assert lots["items"][0]["product_qty"] == 2


@pytest.mark.integration
async def test_serial_lifecycle_and_quantity_guards(live_client: Client) -> None:
    """Receive, guard, zero, restore and ship a serial-tracked product."""
    warehouses = ok(await live_client.call_tool("list_warehouses", {}))
    wh = next(item for item in warehouses if item["code"] == "WH")
    wh_id = wh["id"]
    wh_stock_id = wh["stock_location"]["id"]

    created = ok(
        await live_client.call_tool(
            "create_product",
            {
                "name": f"Integration Router {RUN}",
                "sku": f"INT-SN-{RUN}",
                "product_type": "consu",
                "is_storable": True,
                "tracking": "serial",
            },
        )
    )
    product_id = created["id"]
    serial = f"INT-SN-{RUN}-1"

    incoming = ok(
        await live_client.call_tool(
            "create_transfer",
            {
                "transfer_type": "incoming",
                "warehouse_id": wh_id,
                "lines": [
                    {"product_id": product_id, "quantity": 1, "lot_name": serial}
                ],
                "origin": f"IN-{RUN}",
            },
        )
    )
    assert incoming["state"] == "assigned"
    incoming_done = ok(
        await live_client.call_tool("validate_transfer", {"picking_id": incoming["id"]})
    )
    assert incoming_done["state"] == "done"
    lots = ok(
        await live_client.call_tool(
            "search_lots", {"product_id": product_id, "query": serial}
        )
    )
    assert lots["total"] == 1
    assert lots["items"][0]["product_qty"] == 1
    lot_id = lots["items"][0]["id"]

    adjust_error = err(
        await live_client.call_tool(
            "adjust_stock",
            {
                "product_id": product_id,
                "location_id": wh_stock_id,
                "quantity": 2,
                "lot_id": lot_id,
            },
        )
    )
    assert "serial" in adjust_error.lower() and "0 or 1" in adjust_error
    line_error = err(
        await live_client.call_tool(
            "create_transfer",
            {
                "transfer_type": "incoming",
                "warehouse_id": wh_id,
                "lines": [
                    {
                        "product_id": product_id,
                        "quantity": 2,
                        "lot_name": f"{serial}-BAD",
                    }
                ],
            },
        )
    )
    assert "serial" in line_error.lower() and "1" in line_error

    ok(
        await live_client.call_tool(
            "adjust_stock",
            {
                "product_id": product_id,
                "location_id": wh_stock_id,
                "quantity": 0,
                "lot_id": lot_id,
            },
        )
    )
    levels = ok(
        await live_client.call_tool(
            "get_stock_levels", {"product_id": product_id, "lot_id": lot_id}
        )
    )
    assert all(item["quantity"] <= 0 for item in levels["items"])
    ok(
        await live_client.call_tool(
            "adjust_stock",
            {
                "product_id": product_id,
                "location_id": wh_stock_id,
                "quantity": 1,
                "lot_id": lot_id,
            },
        )
    )
    levels = ok(
        await live_client.call_tool(
            "get_stock_levels", {"product_id": product_id, "lot_id": lot_id}
        )
    )
    assert sum(item["quantity"] for item in levels["items"]) == 1

    outgoing = ok(
        await live_client.call_tool(
            "create_transfer",
            {
                "transfer_type": "outgoing",
                "warehouse_id": wh_id,
                "lines": [{"product_id": product_id, "quantity": 1, "lot_id": lot_id}],
                "origin": f"OUT-{RUN}",
            },
        )
    )
    assert outgoing["state"] == "assigned"
    outgoing_done = ok(
        await live_client.call_tool("validate_transfer", {"picking_id": outgoing["id"]})
    )
    assert outgoing_done["state"] == "done"
    levels = ok(
        await live_client.call_tool(
            "get_stock_levels", {"product_id": product_id, "lot_id": lot_id}
        )
    )
    assert sum(item["quantity"] for item in levels["items"]) == 0


@pytest.mark.integration
async def test_validate_transfer_rejections(live_client: Client) -> None:
    """Reject draft, done and short-stock transfer validations cleanly."""
    draft = ok(
        await live_client.call_tool(
            "search_transfers", {"query": "PO-2026-0018", "state": "draft"}
        )
    )
    assert draft["items"]
    draft_error = err(
        await live_client.call_tool(
            "validate_transfer", {"picking_id": draft["items"][0]["id"]}
        )
    )
    assert "draft" in draft_error.lower() and "assigned" in draft_error.lower()

    done = ok(
        await live_client.call_tool("search_transfers", {"state": "done", "limit": 1})
    )
    assert done["items"]
    done_error = err(
        await live_client.call_tool(
            "validate_transfer", {"picking_id": done["items"][0]["id"]}
        )
    )
    assert "done" in done_error.lower()

    warehouses = ok(await live_client.call_tool("list_warehouses", {}))
    wh_id = next(item for item in warehouses if item["code"] == "WH")["id"]
    created = ok(
        await live_client.call_tool(
            "create_product",
            {
                "name": f"Integration Short {RUN}",
                "sku": f"INT-SHORT-{RUN}",
                "product_type": "consu",
                "is_storable": True,
                "tracking": "none",
            },
        )
    )
    picking = ok(
        await live_client.call_tool(
            "create_transfer",
            {
                "transfer_type": "outgoing",
                "warehouse_id": wh_id,
                "lines": [{"product_id": created["id"], "quantity": 50}],
                "origin": f"SHORT-{RUN}",
            },
        )
    )
    assert picking["state"] != "assigned"
    rejection = await live_client.call_tool(
        "validate_transfer", {"picking_id": picking["id"]}
    )
    assert rejection.is_error is True
    assert err(rejection)
