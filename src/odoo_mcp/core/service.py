"""Generic read/write service operations over an Odoo client."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from odoo_mcp.core.client import OdooClient
from odoo_mcp.core.errors import OdooServerError, OperationError
from odoo_mcp.core.policy import (
    DENIED_MODEL_PREFIXES,
    DENIED_MODELS,
    RESERVED_ACTION_PARAM_KEYS,
    check_action_method,
    check_model,
)
from odoo_mcp.core.schemas import (
    DEFAULT_PAGE_SIZE,
    MAX_BATCH_SIZE,
    MAX_PAGE_SIZE,
    ModelInfo,
    Page,
    RecordRef,
)


def _validate_page(limit: int, offset: int) -> None:
    """Validate common pagination bounds.

    Args:
        limit: Maximum number of records to return.
        offset: Number of records to skip.

    Raises:
        OperationError: If bounds are invalid.
    """
    if limit < 1 or limit > MAX_PAGE_SIZE:
        raise OperationError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
    if offset < 0:
        raise OperationError("offset must be >= 0")


def _validate_ids(ids: list[int]) -> None:
    """Validate a batch of record ids.

    Args:
        ids: Record identifiers.

    Raises:
        OperationError: If ids is empty, too large, or contains invalid elements.
    """
    if not ids:
        raise OperationError("ids must not be empty")
    if len(ids) > MAX_BATCH_SIZE:
        raise OperationError(f"ids must contain at most {MAX_BATCH_SIZE} values")
    for record_id in ids:
        if (
            isinstance(record_id, bool)
            or not isinstance(record_id, int)
            or record_id < 1
        ):
            raise OperationError("ids must contain only positive integers")


class OdooService:
    """High-level Odoo operations with policy checks and input validation."""

    def __init__(self, client: OdooClient) -> None:
        """Store the Odoo client used for all operations.

        Args:
            client: Odoo client implementation.
        """
        self._client = client

    def _allowed_model_domain(self, query: str | None) -> list[Any]:
        """Build an ir.model domain excluding denied models.

        Args:
            query: Optional search term matched against model technical/name.

        Returns:
            A domain list suitable for ir.model calls.
        """
        domain: list[Any] = [
            ("model", "not =like", f"{prefix}%") for prefix in DENIED_MODEL_PREFIXES
        ]
        domain.append(("model", "not in", sorted(DENIED_MODELS)))
        if query is not None:
            domain = ["|", ("model", "ilike", query), ("name", "ilike", query), *domain]
        return domain

    async def list_models(
        self,
        *,
        query: str | None = None,
        offset: int = 0,
        limit: int = DEFAULT_PAGE_SIZE,
    ) -> Page[ModelInfo]:
        """List Odoo models visible to the current user, excluding denied models.

        Args:
            query: Optional term matched against model technical name or label.
            offset: Number of records to skip.
            limit: Maximum number of records to return.

        Returns:
            A page of model information.
        """
        _validate_page(limit, offset)
        domain = self._allowed_model_domain(query)
        total = await self._client.call("ir.model", "search_count", domain=domain)
        items = await self._client.call(
            "ir.model",
            "search_read",
            domain=domain,
            fields=["model", "name"],
            offset=offset,
            limit=limit,
        )
        return Page(
            items=[ModelInfo(model=item["model"], name=item["name"]) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_model_schema(
        self,
        model: str,
        *,
        allfields: list[str] | None = None,
        attributes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Return field metadata for a model.

        Args:
            model: Odoo model name.
            allfields: Optional field names to restrict the response.
            attributes: Optional field attributes to include.

        Returns:
            The raw fields_get mapping.
        """
        check_model(model)
        params: dict[str, Any] = {}
        if allfields is not None:
            params["allfields"] = allfields
        if attributes is not None:
            params["attributes"] = attributes
        result = await self._client.call(model, "fields_get", **params)
        return dict(result)

    async def search_records(
        self,
        model: str,
        *,
        domain: list[Any] | None = None,
        fields: list[str] | None = None,
        offset: int = 0,
        limit: int = DEFAULT_PAGE_SIZE,
        order: str | None = None,
    ) -> Page[dict[str, Any]]:
        """Search records and return a paginated result.

        Args:
            model: Odoo model name.
            domain: Optional Odoo domain.
            fields: Optional field names to return.
            offset: Number of records to skip.
            limit: Maximum number of records to return.
            order: Optional Odoo order clause.

        Returns:
            A page of record dictionaries.
        """
        check_model(model)
        _validate_page(limit, offset)
        domain_or_empty = domain or []
        total = await self._client.call(model, "search_count", domain=domain_or_empty)
        items = await self._client.call(
            model,
            "search_read",
            domain=domain_or_empty,
            fields=fields or ["display_name"],
            offset=offset,
            limit=limit,
            order=order,
        )
        return Page(items=list(items), total=total, limit=limit, offset=offset)

    async def get_records(
        self,
        model: str,
        ids: list[int],
        *,
        fields: list[str] | None = None,
        load: str | None = None,
    ) -> list[dict[str, Any]]:
        """Read records by id.

        Args:
            model: Odoo model name.
            ids: Record ids to read.
            fields: Optional field names to return.
            load: Optional Odoo read load mode.

        Returns:
            The raw read result.
        """
        check_model(model)
        _validate_ids(ids)
        params: dict[str, Any] = {"fields": fields or ["display_name"]}
        if load is not None:
            params["load"] = load
        result = await self._client.call(model, "read", ids=ids, **params)
        return list(result)

    async def count_records(
        self,
        model: str,
        *,
        domain: list[Any] | None = None,
        limit: int | None = None,
    ) -> int:
        """Count records matching a domain.

        Args:
            model: Odoo model name.
            domain: Optional Odoo domain.
            limit: Optional maximum count.

        Returns:
            The record count.
        """
        check_model(model)
        if limit is not None and limit < 1:
            raise OperationError("limit must be >= 1")
        params: dict[str, Any] = {"domain": domain or []}
        if limit is not None:
            params["limit"] = limit
        result = await self._client.call(model, "search_count", **params)
        return int(result)

    async def aggregate_records(
        self,
        model: str,
        *,
        domain: list[Any] | None = None,
        groupby: list[str] | None = None,
        aggregates: list[str] | None = None,
        having: list[Any] | None = None,
        offset: int = 0,
        limit: int = DEFAULT_PAGE_SIZE,
        order: str | None = None,
    ) -> list[dict[str, Any]]:
        """Aggregate records using formatted_read_group.

        Args:
            model: Odoo model name.
            domain: Optional Odoo domain.
            groupby: Optional group-by fields.
            aggregates: Optional aggregate specs.
            having: Optional having clauses.
            offset: Number of groups to skip.
            limit: Maximum number of groups to return.
            order: Optional order clause.

        Returns:
            The raw formatted_read_group result.
        """
        check_model(model)
        _validate_page(limit, offset)
        result = await self._client.call(
            model,
            "formatted_read_group",
            domain=domain or [],
            groupby=groupby or [],
            aggregates=aggregates or [],
            having=having or [],
            offset=offset,
            limit=limit,
            order=order,
        )
        return list(result)

    async def name_search_records(
        self,
        model: str,
        *,
        name: str = "",
        domain: list[Any] | None = None,
        operator: str = "ilike",
        limit: int = DEFAULT_PAGE_SIZE,
    ) -> list[RecordRef]:
        """Search records by name and normalize to record refs.

        Args:
            model: Odoo model name.
            name: Search string.
            domain: Optional Odoo domain.
            operator: Match operator.
            limit: Maximum number of records to return.

        Returns:
            Matching records as RecordRef values.

        Raises:
            OdooServerError: If the Odoo response shape is unexpected.
        """
        check_model(model)
        _validate_page(limit, offset=0)
        result = await self._client.call(
            model,
            "name_search",
            name=name,
            domain=domain or [],
            operator=operator,
            limit=limit,
        )
        if not isinstance(result, list):
            raise OdooServerError("Unexpected name_search response from Odoo")
        refs: list[RecordRef] = []
        for item in result:
            if (
                not isinstance(item, (list, tuple))
                or len(item) != 2
                or not isinstance(item[0], int)
                or not isinstance(item[1], str)
            ):
                raise OdooServerError("Unexpected name_search response from Odoo")
            refs.append(RecordRef(id=item[0], name=item[1]))
        return refs

    async def create_records(
        self, model: str, vals_list: list[dict[str, Any]]
    ) -> list[int]:
        """Create records and return the new record ids.

        Args:
            model: Odoo model name.
            vals_list: Field value mappings, one per record to create.

        Returns:
            The list of created record ids.

        Raises:
            OperationError: If ``vals_list`` is empty, too large, or malformed.
            OdooServerError: If the Odoo response shape is unexpected.
        """
        check_model(model)
        if not isinstance(vals_list, list):
            raise OperationError("vals_list must be a list of dicts")
        if not vals_list or len(vals_list) > MAX_BATCH_SIZE:
            raise OperationError(
                f"vals_list must contain between 1 and {MAX_BATCH_SIZE} values"
            )
        if any(not isinstance(vals, dict) for vals in vals_list):
            raise OperationError("vals_list must contain only dicts")
        result = await self._client.call(model, "create", vals_list=vals_list)
        if isinstance(result, bool):
            raise OdooServerError("Unexpected create response from Odoo")
        if isinstance(result, int):
            return [result]
        if isinstance(result, list) and all(
            isinstance(item, int) and not isinstance(item, bool) for item in result
        ):
            return list(result)
        raise OdooServerError("Unexpected create response from Odoo")

    async def update_records(
        self, model: str, ids: list[int], vals: dict[str, Any]
    ) -> bool:
        """Update records by id.

        Args:
            model: Odoo model name.
            ids: Record ids to update.
            vals: Field values to write.

        Returns:
            Whether Odoo reported success.
        """
        check_model(model)
        if not isinstance(vals, dict):
            raise OperationError("vals must be a dict")
        _validate_ids(ids)
        result = await self._client.call(model, "write", ids=ids, vals=vals)
        return bool(result)

    async def delete_records(self, model: str, ids: list[int]) -> bool:
        """Delete records by id.

        Args:
            model: Odoo model name.
            ids: Record ids to delete.

        Returns:
            Whether Odoo reported success.
        """
        check_model(model)
        _validate_ids(ids)
        result = await self._client.call(model, "unlink", ids=ids)
        return bool(result)

    async def execute_action(
        self,
        model: str,
        method: str,
        *,
        ids: list[int] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Call a public model action method.

        Args:
            model: Odoo model name.
            method: Public model method name.
            ids: Optional record ids to target.
            params: Optional named arguments forwarded to the client.

        Returns:
            The raw decoded JSON-2 result.

        Raises:
            PolicyError: If the model or action method is denied.
            OperationError: If ids or params are invalid.
        """
        check_model(model)
        check_action_method(method)
        if ids is not None:
            _validate_ids(ids)
        call_params = {} if params is None else params
        if not isinstance(call_params, Mapping):
            raise OperationError("params must be a dict")
        reserved = sorted(RESERVED_ACTION_PARAM_KEYS.intersection(call_params))
        if reserved:
            keys = ", ".join(f"'{key}'" for key in reserved)
            raise OperationError(f"params must not contain {keys}")
        if "context" in call_params and not isinstance(call_params["context"], Mapping):
            raise OperationError("params 'context' must be a mapping")
        return await self._client.call(model, method, ids=ids, **call_params)
