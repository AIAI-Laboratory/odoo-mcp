import pytest

from odoo_mcp.core.errors import PolicyError
from odoo_mcp.core.policy import (
    CORE_WRITE_TOOL_NAMES,
    DENIED_MODEL_PREFIXES,
    DENIED_MODELS,
    RESERVED_ACTION_METHODS,
    check_action_method,
    check_model,
    check_tool_call,
    is_model_denied,
)


@pytest.mark.parametrize(
    "model",
    [
        "ir.model",
        "ir.rule",
        "base.document.layout",
        "base_import.import",
        "res.users",
        "res.users.apikeys",
        "res.users.log",
        "res.groups",
        "res.groups.privilege",
        "res.config.settings",
    ],
)
def test_denied_models(model):
    assert is_model_denied(model) is True
    with pytest.raises(PolicyError, match="is not allowed"):
        check_model(model)


@pytest.mark.parametrize(
    "model",
    ["stock.picking", "res.partner", "product.product", "x_custom.model"],
)
def test_allowed_models(model):
    assert is_model_denied(model) is False
    assert check_model(model) == model


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "Stock.Picking",
        "stock.picking ",
        " stock.picking",
        "stock..picking",
        "stock/picking",
        "stock.picking/../ir.model",
        "stock.picking\n",
        123,
        None,
    ],
)
def test_non_canonical_model_rejected(bad):
    with pytest.raises(PolicyError):
        check_model(bad)


@pytest.mark.parametrize(
    "method",
    [
        "search_read",
        "search",
        "search_count",
        "read",
        "create",
        "write",
        "unlink",
        "fields_get",
        "formatted_read_group",
        "name_search",
    ],
)
def test_reserved_action_methods_rejected(method):
    with pytest.raises(PolicyError, match="is not allowed in execute_action"):
        check_action_method(method)


@pytest.mark.parametrize(
    "method", ["_private", "__dunder", "1bad", "bad-method", "", None, 3]
)
def test_invalid_action_methods_rejected(method):
    with pytest.raises(PolicyError, match="is not allowed in execute_action"):
        check_action_method(method)


@pytest.mark.parametrize("method", ["action_confirm", "button_validate", "default_get"])
def test_valid_action_methods_allowed(method):
    assert check_action_method(method) == method


def test_check_tool_call_read_only_denies_write_tools():
    with pytest.raises(PolicyError, match="read-only"):
        check_tool_call(
            "create_records",
            {"model": "product.product"},
            read_only=True,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )


def test_check_tool_call_blocks_denied_model_and_bad_types():
    with pytest.raises(PolicyError, match="is not allowed"):
        check_tool_call(
            "search_records",
            {"model": "ir.model"},
            read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )
    with pytest.raises(PolicyError, match="Model int is not allowed"):
        check_tool_call(
            "search_records",
            {"model": 123},
            read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )


def test_check_tool_call_blocks_execute_action_methods():
    with pytest.raises(PolicyError, match="execute_action"):
        check_tool_call(
            "execute_action",
            {"model": "product.product", "method": "write"},
            read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )
    with pytest.raises(PolicyError, match="execute_action"):
        check_tool_call(
            "execute_action",
            {"model": "product.product", "method": 7},
            read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )


def test_check_tool_call_allows_reads_on_domain_mode_and_valid_action():
    check_tool_call(
        "search_records",
        {"model": "stock.picking"},
        read_only=True,
        write_tools=CORE_WRITE_TOOL_NAMES,
    )
    check_tool_call(
        "list_models", {}, read_only=True, write_tools=CORE_WRITE_TOOL_NAMES
    )
    check_tool_call(
        "execute_action",
        {"model": "stock.picking", "method": "action_confirm"},
        read_only=False,
        write_tools=CORE_WRITE_TOOL_NAMES,
    )


def test_policy_constants_match_fixed_denylist_contract():
    assert DENIED_MODEL_PREFIXES == ("ir.", "base.", "base_import.")
    assert DENIED_MODELS == frozenset(
        {
            "res.users",
            "res.users.apikeys",
            "res.users.log",
            "res.groups",
            "res.groups.privilege",
            "res.config.settings",
        }
    )
    assert RESERVED_ACTION_METHODS == frozenset(
        {
            "search_read",
            "search",
            "search_count",
            "read",
            "create",
            "write",
            "unlink",
            "fields_get",
            "formatted_read_group",
            "name_search",
        }
    )
    assert CORE_WRITE_TOOL_NAMES == frozenset(
        {"create_records", "update_records", "delete_records", "execute_action"}
    )
    assert isinstance(DENIED_MODELS, frozenset)
    assert isinstance(RESERVED_ACTION_METHODS, frozenset)
    assert isinstance(CORE_WRITE_TOOL_NAMES, frozenset)


def test_check_model_exact_denial_messages():
    with pytest.raises(PolicyError) as exc_info:
        check_model("ir.model")
    assert str(exc_info.value) == "Model 'ir.model' is not allowed"

    with pytest.raises(PolicyError) as exc_info:
        check_model("Stock.Picking")
    assert str(exc_info.value) == "Model 'Stock.Picking' is not allowed"

    with pytest.raises(PolicyError) as exc_info:
        check_model(None)
    assert str(exc_info.value) == "Model NoneType is not allowed"

    with pytest.raises(PolicyError) as exc_info:
        check_model(123)
    assert str(exc_info.value) == "Model int is not allowed"


def test_check_action_method_exact_denial_messages():
    with pytest.raises(PolicyError) as exc_info:
        check_action_method("write")
    assert str(exc_info.value) == "Method 'write' is not allowed in execute_action"

    with pytest.raises(PolicyError) as exc_info:
        check_action_method("_private")
    assert str(exc_info.value) == "Method '_private' is not allowed in execute_action"

    with pytest.raises(PolicyError) as exc_info:
        check_action_method(None)
    assert str(exc_info.value) == "Method NoneType is not allowed in execute_action"

    with pytest.raises(PolicyError) as exc_info:
        check_action_method(7)
    assert str(exc_info.value) == "Method int is not allowed in execute_action"


def test_check_tool_call_check_order_and_missing_arguments():
    with pytest.raises(PolicyError) as exc_info:
        check_tool_call(
            "execute_action",
            {"model": "ir.model", "method": "write"},
            read_only=True,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )
    assert (
        str(exc_info.value)
        == "Tool 'execute_action' is not available in read-only mode"
    )

    with pytest.raises(PolicyError) as exc_info:
        check_tool_call(
            "execute_action",
            None,
            read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )
    assert str(exc_info.value) == "Method NoneType is not allowed in execute_action"

    check_tool_call(
        "create_records",
        {"model": "product.product"},
        read_only=False,
        write_tools=CORE_WRITE_TOOL_NAMES,
    )
    check_tool_call(
        "search_records",
        None,
        read_only=True,
        write_tools=CORE_WRITE_TOOL_NAMES,
    )
