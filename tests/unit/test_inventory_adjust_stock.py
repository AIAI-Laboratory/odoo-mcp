import pytest
from conftest import FakeOdooClient

from odoo_mcp.core.errors import OdooNotFoundError, OperationError
from odoo_mcp.core.schemas import RecordRef
from odoo_mcp.domains.inventory.models import StockLevel
from odoo_mcp.domains.inventory.service import InventoryService


def find_calls(client, model, method):
    return [
        call for call in client.calls if call.model == model and call.method == method
    ]


def find_quant_calls(client):
    return [call for call in client.calls if call.model == "stock.quant"]


def make_product(tracking="none", product_type="consu", is_storable=True):
    return {
        "id": 1,
        "name": "Paper",
        "type": product_type,
        "is_storable": is_storable,
        "tracking": tracking,
    }


def make_location(company_ref=(1, "Co")):
    company_id = list(company_ref) if company_ref else False
    return {
        "id": 5,
        "name": "WH/Stock",
        "complete_name": "WH/Stock",
        "usage": "internal",
        "company_id": company_id,
    }


def make_quant_row(quant_id=100, owner_id=False, package_id=False, lot_ref=False):
    return {
        "id": quant_id,
        "product_id": [1, "Paper"],
        "location_id": [5, "WH/Stock"],
        "lot_id": lot_ref,
        "owner_id": owner_id,
        "package_id": package_id,
    }


def make_quant_read_row(
    quantity=7,
    reserved_quantity=0,
    available_quantity=7,
    lot_ref=False,
    omit_available=False,
):
    row = {
        "id": 100,
        "product_id": [1, "Paper"],
        "location_id": [5, "WH/Stock"],
        "lot_id": lot_ref,
        "quantity": quantity,
        "reserved_quantity": reserved_quantity,
    }
    if not omit_available:
        row["available_quantity"] = available_quantity
    return row


def make_handler(
    *,
    product=None,
    product_missing=False,
    location=None,
    location_missing=False,
    quant_rows=None,
    lot_read_rows=None,
    lot_search_rows=None,
    quant_read=None,
    action_result=None,
    lot_create_id=9,
    quant_create_id=100,
):
    def handler(call):
        if call.model == "product.product" and call.method == "read":
            if product_missing:
                return []
            return [product if product is not None else make_product()]
        if call.model == "stock.location" and call.method == "read":
            if location_missing:
                return []
            return [location if location is not None else make_location()]
        if call.model == "stock.lot" and call.method == "read":
            if lot_read_rows is not None:
                return lot_read_rows
            return [{"id": 9, "name": "LOT-1", "product_id": [1, "Paper"]}]
        if call.model == "stock.lot" and call.method == "search_read":
            return lot_search_rows if lot_search_rows is not None else []
        if call.model == "stock.lot" and call.method == "create":
            return [lot_create_id]
        if call.model == "stock.quant" and call.method == "search_read":
            return quant_rows if quant_rows is not None else []
        if call.model == "stock.quant" and call.method == "create":
            return [quant_create_id]
        if call.model == "stock.quant" and call.method == "write":
            return True
        if call.model == "stock.quant" and call.method == "action_apply_inventory":
            return action_result
        if call.model == "stock.quant" and call.method == "read":
            return [quant_read if quant_read is not None else make_quant_read_row()]
        raise AssertionError(f"unexpected call {call.model}.{call.method}")

    return handler


def make_service(handler):
    client = FakeOdooClient(handler)
    return InventoryService(client), client


async def test_adjust_untracked_creates_quant_and_applies():
    service, client = make_service(make_handler())

    result = await service.adjust_stock(
        product_id=1,
        location_id=5,
        quantity=7,
        reason="count",
    )

    assert result == StockLevel(
        product=RecordRef(id=1, name="Paper"),
        location=RecordRef(id=5, name="WH/Stock"),
        lot=None,
        quantity=7.0,
        reserved_quantity=0.0,
        available_quantity=7.0,
    )

    product_read_calls = find_calls(client, "product.product", "read")
    assert len(product_read_calls) == 1
    assert product_read_calls[0].ids == [1]
    assert product_read_calls[0].params == {
        "fields": ["id", "name", "type", "is_storable", "tracking"]
    }

    location_read_calls = find_calls(client, "stock.location", "read")
    assert len(location_read_calls) == 1
    assert location_read_calls[0].ids == [5]
    assert location_read_calls[0].params == {
        "fields": ["id", "name", "complete_name", "usage", "company_id"]
    }

    quant_search_calls = find_calls(client, "stock.quant", "search_read")
    assert len(quant_search_calls) == 1
    assert quant_search_calls[0].params == {
        "domain": [
            ("product_id", "=", 1),
            ("location_id", "=", 5),
            ("lot_id", "=", False),
        ],
        "fields": [
            "id",
            "product_id",
            "location_id",
            "lot_id",
            "owner_id",
            "package_id",
        ],
    }

    quant_create_calls = find_calls(client, "stock.quant", "create")
    assert len(quant_create_calls) == 1
    assert quant_create_calls[0].params == {
        "vals_list": [
            {
                "product_id": 1,
                "location_id": 5,
                "inventory_quantity": 7.0,
                "inventory_quantity_set": True,
            }
        ]
    }
    created_vals = quant_create_calls[0].params["vals_list"][0]
    assert "lot_id" not in created_vals
    assert "lot_name" not in created_vals
    assert "reason" not in created_vals

    apply_calls = find_calls(client, "stock.quant", "action_apply_inventory")
    assert len(apply_calls) == 1
    assert apply_calls[0].ids == [100]
    assert apply_calls[0].params == {}

    quant_read_calls = find_calls(client, "stock.quant", "read")
    assert len(quant_read_calls) == 1
    assert quant_read_calls[0].ids == [100]
    assert quant_read_calls[0].params == {
        "fields": [
            "id",
            "product_id",
            "location_id",
            "lot_id",
            "quantity",
            "reserved_quantity",
            "available_quantity",
        ]
    }
    assert find_calls(client, "stock.quant", "write") == []
    assert find_calls(client, "stock.lot", "read") == []
    assert find_calls(client, "stock.lot", "search_read") == []
    assert find_calls(client, "stock.lot", "create") == []


async def test_adjust_untracked_existing_quant_writes():
    service, client = make_service(make_handler(quant_rows=[make_quant_row()]))

    result = await service.adjust_stock(product_id=1, location_id=5, quantity=7)

    assert result.quantity == 7.0
    assert find_calls(client, "stock.quant", "create") == []
    write_calls = find_calls(client, "stock.quant", "write")
    assert len(write_calls) == 1
    assert write_calls[0].ids == [100]
    assert write_calls[0].params == {
        "vals": {"inventory_quantity": 7.0, "inventory_quantity_set": True}
    }
    apply_calls = find_calls(client, "stock.quant", "action_apply_inventory")
    assert len(apply_calls) == 1
    assert apply_calls[0].ids == [100]


@pytest.mark.parametrize(
    "product",
    [
        make_product(product_type="service", is_storable=False),
        make_product(product_type="consu", is_storable=False),
    ],
    ids=["service", "not-storable"],
)
async def test_adjust_rejects_non_storable(product):
    service, client = make_service(make_handler(product=product))

    with pytest.raises(OperationError, match="is not storable"):
        await service.adjust_stock(product_id=1, location_id=5, quantity=7)

    assert find_calls(client, "stock.location", "read") == []
    assert find_quant_calls(client) == []


async def test_adjust_untracked_rejects_lot_fields_and_multiple_or_owned_quants():
    lot_name_service, lot_name_client = make_service(make_handler())
    with pytest.raises(OperationError):
        await lot_name_service.adjust_stock(
            product_id=1,
            location_id=5,
            quantity=7,
            lot_name="L",
        )
    assert find_quant_calls(lot_name_client) == []
    assert find_calls(lot_name_client, "stock.lot", "search_read") == []
    assert find_calls(lot_name_client, "stock.lot", "create") == []

    lot_id_service, lot_id_client = make_service(make_handler())
    with pytest.raises(OperationError):
        await lot_id_service.adjust_stock(
            product_id=1,
            location_id=5,
            quantity=7,
            lot_id=9,
        )
    assert find_quant_calls(lot_id_client) == []
    assert find_calls(lot_id_client, "stock.lot", "read") == []

    multiple_service, multiple_client = make_service(
        make_handler(quant_rows=[make_quant_row(), make_quant_row(quant_id=101)])
    )
    with pytest.raises(OperationError):
        await multiple_service.adjust_stock(product_id=1, location_id=5, quantity=7)
    assert find_calls(multiple_client, "stock.quant", "create") == []
    assert find_calls(multiple_client, "stock.quant", "write") == []
    assert find_calls(multiple_client, "stock.quant", "action_apply_inventory") == []

    owned_cases = [
        make_quant_row(owner_id=[9, "Owner"]),
        make_quant_row(package_id=[3, "PACK"]),
    ]
    for quant_row in owned_cases:
        owned_service, owned_client = make_service(make_handler(quant_rows=[quant_row]))
        with pytest.raises(OperationError):
            await owned_service.adjust_stock(product_id=1, location_id=5, quantity=7)
        assert find_calls(owned_client, "stock.quant", "create") == []
        assert find_calls(owned_client, "stock.quant", "write") == []
        assert find_calls(owned_client, "stock.quant", "action_apply_inventory") == []


@pytest.mark.parametrize(
    "tracking,kwargs",
    [
        ("lot", {}),
        ("serial", {}),
        ("lot", {"lot_id": 9, "lot_name": "L"}),
        ("serial", {"lot_id": 9, "lot_name": "L"}),
    ],
    ids=["lot-neither", "serial-neither", "lot-both", "serial-both"],
)
async def test_adjust_tracked_requires_exactly_one_lot_ref(tracking, kwargs):
    service, client = make_service(
        make_handler(product=make_product(tracking=tracking))
    )

    with pytest.raises(OperationError):
        await service.adjust_stock(product_id=1, location_id=5, quantity=1, **kwargs)

    assert find_quant_calls(client) == []
    assert find_calls(client, "stock.lot", "read") == []
    assert find_calls(client, "stock.lot", "search_read") == []
    assert find_calls(client, "stock.lot", "create") == []


async def test_adjust_lot_id_must_belong_to_product():
    mismatch_service, mismatch_client = make_service(
        make_handler(
            product=make_product(tracking="lot"),
            lot_read_rows=[{"id": 9, "name": "LOT-1", "product_id": [2, "Other"]}],
        )
    )
    with pytest.raises(OperationError, match="does not belong"):
        await mismatch_service.adjust_stock(
            product_id=1,
            location_id=5,
            quantity=3,
            lot_id=9,
        )
    assert find_quant_calls(mismatch_client) == []

    lot_read_calls = find_calls(mismatch_client, "stock.lot", "read")
    assert len(lot_read_calls) == 1
    assert lot_read_calls[0].ids == [9]
    assert lot_read_calls[0].params == {"fields": ["id", "name", "product_id"]}

    matching_service, matching_client = make_service(
        make_handler(
            product=make_product(tracking="lot"),
            quant_read=make_quant_read_row(
                quantity=3,
                available_quantity=3,
                lot_ref=[9, "LOT-1"],
            ),
        )
    )
    result = await matching_service.adjust_stock(
        product_id=1,
        location_id=5,
        quantity=3,
        lot_id=9,
    )

    assert result.lot == RecordRef(id=9, name="LOT-1")
    quant_search_calls = find_calls(matching_client, "stock.quant", "search_read")
    assert quant_search_calls[0].params["domain"] == [
        ("product_id", "=", 1),
        ("location_id", "=", 5),
        ("lot_id", "=", 9),
    ]
    quant_create_calls = find_calls(matching_client, "stock.quant", "create")
    assert quant_create_calls[0].params == {
        "vals_list": [
            {
                "product_id": 1,
                "location_id": 5,
                "inventory_quantity": 3.0,
                "inventory_quantity_set": True,
                "lot_id": 9,
            }
        ]
    }

    existing_service, existing_client = make_service(
        make_handler(
            product=make_product(tracking="lot"),
            quant_rows=[make_quant_row(lot_ref=[9, "LOT-1"])],
            quant_read=make_quant_read_row(
                quantity=3,
                available_quantity=3,
                lot_ref=[9, "LOT-1"],
            ),
        )
    )
    existing_result = await existing_service.adjust_stock(
        product_id=1,
        location_id=5,
        quantity=3,
        lot_id=9,
    )

    assert existing_result.lot == RecordRef(id=9, name="LOT-1")
    assert find_calls(existing_client, "stock.quant", "create") == []
    write_calls = find_calls(existing_client, "stock.quant", "write")
    assert len(write_calls) == 1
    assert write_calls[0].ids == [100]
    assert write_calls[0].params == {
        "vals": {"inventory_quantity": 3.0, "inventory_quantity_set": True}
    }


async def test_adjust_lot_name_resolves_existing_or_creates():
    create_service, create_client = make_service(
        make_handler(
            product=make_product(tracking="lot"),
            lot_search_rows=[],
            quant_read=make_quant_read_row(
                quantity=4,
                available_quantity=4,
                lot_ref=[9, "LOT-NEW"],
            ),
        )
    )
    create_result = await create_service.adjust_stock(
        product_id=1,
        location_id=5,
        quantity=4,
        lot_name="  LOT-NEW  ",
    )

    assert create_result.lot == RecordRef(id=9, name="LOT-NEW")
    lot_search_calls = find_calls(create_client, "stock.lot", "search_read")
    assert len(lot_search_calls) == 1
    assert lot_search_calls[0].params == {
        "domain": [("name", "=", "LOT-NEW"), ("product_id", "=", 1)],
        "fields": ["id", "name", "product_id"],
        "limit": 1,
    }
    lot_create_calls = find_calls(create_client, "stock.lot", "create")
    assert len(lot_create_calls) == 1
    assert lot_create_calls[0].params == {
        "vals_list": [{"name": "LOT-NEW", "product_id": 1, "company_id": 1}]
    }
    quant_create_calls = find_calls(create_client, "stock.quant", "create")
    assert quant_create_calls[0].params["vals_list"][0]["lot_id"] == 9

    existing_service, existing_client = make_service(
        make_handler(
            product=make_product(tracking="lot"),
            lot_search_rows=[{"id": 9, "name": "LOT-NEW", "product_id": [1, "Paper"]}],
            quant_read=make_quant_read_row(
                quantity=4,
                available_quantity=4,
                lot_ref=[9, "LOT-NEW"],
            ),
        )
    )
    existing_result = await existing_service.adjust_stock(
        product_id=1,
        location_id=5,
        quantity=4,
        lot_name="LOT-NEW",
    )

    assert existing_result.lot == RecordRef(id=9, name="LOT-NEW")
    assert find_calls(existing_client, "stock.lot", "create") == []
    existing_quant_create_calls = find_calls(existing_client, "stock.quant", "create")
    assert existing_quant_create_calls[0].params["vals_list"][0]["lot_id"] == 9

    no_company_service, no_company_client = make_service(
        make_handler(
            product=make_product(tracking="lot"),
            location=make_location(company_ref=False),
            lot_search_rows=[],
            quant_read=make_quant_read_row(
                quantity=4,
                available_quantity=4,
                lot_ref=[9, "LOT-NEW"],
            ),
        )
    )
    await no_company_service.adjust_stock(
        product_id=1,
        location_id=5,
        quantity=4,
        lot_name="LOT-NEW",
    )

    no_company_create_calls = find_calls(no_company_client, "stock.lot", "create")
    assert len(no_company_create_calls) == 1
    assert no_company_create_calls[0].params == {
        "vals_list": [{"name": "LOT-NEW", "product_id": 1}]
    }
    assert "company_id" not in no_company_create_calls[0].params["vals_list"][0]


async def test_adjust_lot_name_blank_rejected():
    service, client = make_service(make_handler(product=make_product(tracking="lot")))

    with pytest.raises(OperationError):
        await service.adjust_stock(
            product_id=1,
            location_id=5,
            quantity=1,
            lot_name="   ",
        )

    assert find_calls(client, "stock.lot", "search_read") == []
    assert find_calls(client, "stock.lot", "create") == []
    assert find_quant_calls(client) == []


async def test_adjust_serial_quantity_rules():
    for invalid_quantity in (2, 0.5):
        service, client = make_service(
            make_handler(product=make_product(tracking="serial"))
        )
        with pytest.raises(OperationError):
            await service.adjust_stock(
                product_id=1,
                location_id=5,
                quantity=invalid_quantity,
                lot_id=9,
            )
        assert find_calls(client, "stock.quant", "create") == []
        assert find_calls(client, "stock.quant", "write") == []
        assert find_calls(client, "stock.quant", "action_apply_inventory") == []

    zero_service, zero_client = make_service(
        make_handler(
            product=make_product(tracking="serial"),
            quant_read=make_quant_read_row(
                quantity=0,
                available_quantity=0,
                lot_ref=[9, "LOT-1"],
            ),
        )
    )
    zero_result = await zero_service.adjust_stock(
        product_id=1,
        location_id=5,
        quantity=0,
        lot_id=9,
    )
    assert zero_result.quantity == 0.0
    zero_create_calls = find_calls(zero_client, "stock.quant", "create")
    assert zero_create_calls[0].params["vals_list"][0]["inventory_quantity"] == 0.0

    one_service, one_client = make_service(
        make_handler(
            product=make_product(tracking="serial"),
            quant_read=make_quant_read_row(
                quantity=1,
                available_quantity=1,
                lot_ref=[9, "LOT-1"],
            ),
        )
    )
    one_result = await one_service.adjust_stock(
        product_id=1,
        location_id=5,
        quantity=1,
        lot_id=9,
    )
    assert one_result.quantity == 1.0
    one_create_calls = find_calls(one_client, "stock.quant", "create")
    assert one_create_calls[0].params["vals_list"][0]["inventory_quantity"] == 1.0


async def test_adjust_returns_wizard_error():
    service, client = make_service(
        make_handler(
            action_result={
                "res_model": "stock.inventory.conflict",
                "type": "ir.actions.act_window",
            }
        )
    )

    with pytest.raises(OperationError, match=r"stock\.inventory\.conflict"):
        await service.adjust_stock(product_id=1, location_id=5, quantity=7)

    apply_calls = find_calls(client, "stock.quant", "action_apply_inventory")
    assert len(apply_calls) == 1
    assert apply_calls[0].ids == [100]
    assert find_calls(client, "stock.quant", "read") == []


async def test_adjust_location_missing_raises():
    service, client = make_service(make_handler(location_missing=True))

    with pytest.raises(OdooNotFoundError):
        await service.adjust_stock(
            product_id=1,
            location_id=5,
            quantity=7,
            reason="do-not-send-me-123",
        )

    assert find_quant_calls(client) == []
    assert "do-not-send-me-123" not in repr(client.calls)


async def test_adjust_product_missing_raises():
    service, client = make_service(make_handler(product_missing=True))

    with pytest.raises(OdooNotFoundError):
        await service.adjust_stock(product_id=1, location_id=5, quantity=7)

    assert find_calls(client, "stock.location", "read") == []
    assert find_quant_calls(client) == []


async def test_adjust_rejects_negative_quantity():
    service, client = make_service(make_handler())

    with pytest.raises(OperationError):
        await service.adjust_stock(product_id=1, location_id=5, quantity=-1)

    assert find_quant_calls(client) == []


async def test_adjust_readback_available_fallback():
    service, client = make_service(
        make_handler(
            quant_read=make_quant_read_row(
                quantity=7,
                reserved_quantity=2,
                omit_available=True,
            )
        )
    )

    result = await service.adjust_stock(product_id=1, location_id=5, quantity=7)

    assert result.quantity == 7.0
    assert result.reserved_quantity == 2.0
    assert result.available_quantity == 5.0
    assert len(find_calls(client, "stock.quant", "read")) == 1
