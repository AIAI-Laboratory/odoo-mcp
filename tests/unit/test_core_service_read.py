import pytest
from conftest import FakeOdooClient

from odoo_mcp.core.errors import OdooServerError, OperationError, PolicyError
from odoo_mcp.core.schemas import ModelInfo, Page, RecordRef
from odoo_mcp.core.service import OdooService


async def test_list_models_filters_denylist_and_paginates():
    fake = FakeOdooClient(
        lambda c: (
            3
            if c.method == "search_count"
            else [{"model": "stock.picking", "name": "Transfer"}]
        )
    )
    service = OdooService(fake)
    page = await service.list_models(query="pick", offset=5, limit=10)
    assert page == Page(
        items=[ModelInfo(model="stock.picking", name="Transfer")],
        total=3,
        limit=10,
        offset=5,
    )
    count_call, read_call = fake.calls
    for call in (count_call, read_call):
        assert call.model == "ir.model"
        assert ("model", "not =like", "ir.%") in call.params["domain"]
        assert ("model", "not =like", "base.%") in call.params["domain"]
        assert ("model", "not =like", "base_import.%") in call.params["domain"]
        assert (
            "model",
            "not in",
            sorted(
                {
                    "res.users",
                    "res.users.apikeys",
                    "res.users.log",
                    "res.groups",
                    "res.groups.privilege",
                    "res.config.settings",
                }
            ),
        ) in call.params["domain"]
        assert call.params["domain"][:3] == [
            "|",
            ("model", "ilike", "pick"),
            ("name", "ilike", "pick"),
        ]
    assert read_call.params["fields"] == ["model", "name"]
    assert read_call.params["offset"] == 5 and read_call.params["limit"] == 10


async def test_get_model_schema_checks_policy_and_passes_only_given_kwargs():
    fake = FakeOdooClient(lambda c: {"name": {"type": "char"}})
    service = OdooService(fake)
    result = await service.get_model_schema(
        "product.product", allfields=["name"], attributes=["type"]
    )
    assert result == {"name": {"type": "char"}}
    call = fake.calls[0]
    assert (call.model, call.method) == ("product.product", "fields_get")
    assert call.params == {"allfields": ["name"], "attributes": ["type"]}
    await service.get_model_schema("product.product")
    assert fake.calls[-1].params == {}
    for denied in ("ir.model", "bad/model"):
        with pytest.raises(PolicyError):
            await service.get_model_schema(denied)


async def test_search_records_defaults_and_page():
    fake = FakeOdooClient(
        lambda c: 4 if c.method == "search_count" else [{"id": 1, "display_name": "A"}]
    )
    service = OdooService(fake)
    page = await service.search_records("product.product")
    assert page.total == 4 and page.items == [{"id": 1, "display_name": "A"}]
    count_call, read_call = fake.calls
    assert count_call.method == "search_count" and count_call.params == {"domain": []}
    assert read_call.method == "search_read"
    assert read_call.params == {
        "domain": [],
        "fields": ["display_name"],
        "offset": 0,
        "limit": 20,
        "order": None,
    }
    await service.search_records(
        "product.product",
        domain=[("id", "in", [1])],
        fields=["id"],
        offset=2,
        limit=5,
        order="id desc",
    )
    assert fake.calls[-1].params == {
        "domain": [("id", "in", [1])],
        "fields": ["id"],
        "offset": 2,
        "limit": 5,
        "order": "id desc",
    }


async def test_search_records_rejects_bad_bounds():
    service = OdooService(FakeOdooClient(lambda c: []))
    for kwargs in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        with pytest.raises(OperationError):
            await service.search_records("product.product", **kwargs)


async def test_get_records_read_load_and_validation():
    fake = FakeOdooClient(lambda c: [{"id": 1, "display_name": "A"}])
    service = OdooService(fake)
    assert await service.get_records("product.product", [1]) == [
        {"id": 1, "display_name": "A"}
    ]
    call = fake.calls[-1]
    assert (call.method, call.ids) == ("read", [1])
    assert call.params == {"fields": ["display_name"]}
    await service.get_records(
        "product.product", [1, 2], fields=["id"], load="_classic_write"
    )
    assert fake.calls[-1].params == {"fields": ["id"], "load": "_classic_write"}
    with pytest.raises(OperationError):
        await service.get_records("product.product", [])
    with pytest.raises(OperationError):
        await service.get_records("product.product", list(range(1, 102)))


@pytest.mark.parametrize("bad_ids", [["1"], [True], [0], [-1], [1, "2"]])
async def test_get_records_rejects_invalid_id_elements(bad_ids):
    fake = FakeOdooClient(lambda c: [])
    service = OdooService(fake)
    with pytest.raises(OperationError, match="positive integers"):
        await service.get_records("product.product", bad_ids)
    assert fake.calls == []


async def test_count_records_and_limit_omission():
    fake = FakeOdooClient(lambda c: 9)
    service = OdooService(fake)
    assert await service.count_records("product.product") == 9
    assert fake.calls[-1].params == {"domain": []}
    await service.count_records("product.product", domain=[("id", "=", 1)], limit=5)
    assert fake.calls[-1].params == {"domain": [("id", "=", 1)], "limit": 5}
    with pytest.raises(OperationError):
        await service.count_records("product.product", limit=0)


async def test_aggregate_records_maps_formatted_read_group():
    fake = FakeOdooClient(lambda c: [{"location_id": [1, "WH"], "quantity": 5.0}])
    service = OdooService(fake)
    result = await service.aggregate_records(
        "stock.quant",
        domain=[("quantity", ">", 0)],
        groupby=["location_id"],
        aggregates=["quantity:sum"],
        having=[("quantity:sum", ">", 0)],
        offset=1,
        limit=10,
        order="quantity:sum desc",
    )
    assert result == [{"location_id": [1, "WH"], "quantity": 5.0}]
    call = fake.calls[0]
    assert call.method == "formatted_read_group"
    assert call.params == {
        "domain": [("quantity", ">", 0)],
        "groupby": ["location_id"],
        "aggregates": ["quantity:sum"],
        "having": [("quantity:sum", ">", 0)],
        "offset": 1,
        "limit": 10,
        "order": "quantity:sum desc",
    }
    await service.aggregate_records("stock.quant")
    assert fake.calls[-1].params == {
        "domain": [],
        "groupby": [],
        "aggregates": [],
        "having": [],
        "offset": 0,
        "limit": 20,
        "order": None,
    }


async def test_name_search_normalizes_and_rejects_bad_shape():
    fake = FakeOdooClient(lambda c: [[1, "A"], [2, "B"]])
    service = OdooService(fake)
    assert await service.name_search_records(
        "product.product", name="A", domain=[("type", "=", "consu")], limit=5
    ) == [RecordRef(id=1, name="A"), RecordRef(id=2, name="B")]
    call = fake.calls[0]
    assert (call.model, call.method, call.ids) == (
        "product.product",
        "name_search",
        None,
    )
    assert call.params == {
        "name": "A",
        "domain": [("type", "=", "consu")],
        "operator": "ilike",
        "limit": 5,
    }
    for bad in [[1], ["a", "b"], {"id": 1}, "nope", [[1, "A"], None]]:
        with pytest.raises(OdooServerError):
            await OdooService(FakeOdooClient(lambda c, b=bad: b)).name_search_records(
                "product.product"
            )
