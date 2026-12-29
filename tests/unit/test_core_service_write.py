import pytest
from conftest import FakeOdooClient

from odoo_mcp.core.errors import OdooServerError, OperationError, PolicyError
from odoo_mcp.core.service import OdooService


async def test_create_records_normalizes_int_and_list():
    values = [{"name": "A"}, {"name": "B"}]
    fake = FakeOdooClient(lambda c: 42)
    service = OdooService(fake)
    assert await service.create_records("product.product", values) == [42]
    call = fake.calls[-1]
    assert (call.model, call.method, call.ids) == ("product.product", "create", None)
    assert call.params == {"vals_list": values}

    fake_list = FakeOdooClient(lambda c: [1, 2])
    assert await OdooService(fake_list).create_records(
        "product.product", [{"name": "A"}]
    ) == [1, 2]


async def test_create_records_validation_and_fail_closed_shapes():
    service = OdooService(FakeOdooClient(lambda c: 1))
    for bad in ([], [{"name": "A"}] * 101, ["not-a-dict"]):
        with pytest.raises(OperationError):
            await service.create_records("product.product", bad)  # type: ignore[arg-type]
    with pytest.raises(PolicyError):
        await service.create_records("ir.model", [{}])
    for bad in (True, None, "1", [1, "x"], [True]):
        with pytest.raises(OdooServerError):
            await OdooService(FakeOdooClient(lambda c, b=bad: b)).create_records(
                "product.product", [{"name": "A"}]
            )


async def test_update_and_delete_records_call_write_and_unlink():
    fake = FakeOdooClient(lambda c: True)
    service = OdooService(fake)
    assert (
        await service.update_records("product.product", [1, 2], {"name": "X"}) is True
    )
    call = fake.calls[-1]
    assert (call.method, call.ids) == ("write", [1, 2])
    assert call.params == {"vals": {"name": "X"}}
    assert await service.delete_records("product.product", [3]) is True
    call = fake.calls[-1]
    assert (call.method, call.ids) == ("unlink", [3])
    assert call.params == {}
    for ids in ([], list(range(1, 102))):
        with pytest.raises(OperationError):
            await service.update_records("product.product", ids, {"name": "X"})
        with pytest.raises(OperationError):
            await service.delete_records("product.product", ids)
    with pytest.raises(OperationError):
        await service.update_records("product.product", [1], ["not-a-dict"])  # type: ignore[arg-type]
    with pytest.raises(PolicyError):
        await service.delete_records("res.users", [1])


async def test_execute_action_passes_ids_and_params_and_checks_policy():
    fake = FakeOdooClient(lambda c: {"ok": True})
    service = OdooService(fake)
    result = await service.execute_action(
        "stock.picking",
        "button_validate",
        ids=[5],
        params={"context": {"active_test": False}, "force": True},
    )
    assert result == {"ok": True}
    call = fake.calls[-1]
    assert (call.model, call.method, call.ids) == (
        "stock.picking",
        "button_validate",
        [5],
    )
    assert call.context == {"active_test": False}
    assert call.params == {"force": True}
    await service.execute_action(
        "product.product", "default_get", params={"fields_list": ["type"]}
    )
    assert fake.calls[-1].ids is None
    calls_before = len(fake.calls)
    with pytest.raises(OperationError, match="'ids'"):
        await service.execute_action(
            "product.product", "default_get", params={"ids": [1]}
        )
    for key in ("model", "method", "self"):
        with pytest.raises(OperationError, match=key):
            await service.execute_action(
                "product.product", "default_get", params={key: "bad"}
            )
    with pytest.raises(OperationError, match="context"):
        await service.execute_action(
            "product.product", "default_get", params={"context": ["not-a-mapping"]}
        )
    with pytest.raises(OperationError, match="params must be a dict"):
        await service.execute_action(
            "product.product",
            "default_get",
            params=["not-a-dict"],  # type: ignore[arg-type]
        )
    assert len(fake.calls) == calls_before
    with pytest.raises(PolicyError):
        await service.execute_action(
            "product.product", "write", ids=[1], params={"vals": {}}
        )
    with pytest.raises(PolicyError):
        await service.execute_action("product.product", "_private")
    with pytest.raises(OperationError):
        await service.execute_action("product.product", "default_get", ids=[])
