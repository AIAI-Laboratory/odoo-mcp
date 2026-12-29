"""Exception types shared by the Odoo client, core service and core tools."""


class OperationError(Exception):
    """Safe business or input validation error suitable for the model."""


class PolicyError(Exception):
    """Request rejected by the local security policy."""


class OdooError(Exception):
    """Base class for errors raised while communicating with Odoo.

    Attributes:
        message: Safe human-readable error message.
        code: Stable machine-readable error code.
    """

    code: str = "odoo_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        """Create an Odoo error with a safe message and optional code override.

        Args:
            message: Safe human-readable error message.
            code: Optional machine-readable code overriding the subclass default.
        """
        super().__init__(message)
        self.message = message
        self.code = code if code is not None else type(self).code


class OdooAuthError(OdooError):
    """Authentication or authorization failure (HTTP 401/403)."""

    code: str = "auth_error"


class OdooValidationError(OdooError):
    """Invalid arguments or business validation failure (HTTP 400/422)."""

    code: str = "validation_error"


class OdooNotFoundError(OdooError):
    """Requested record, model, or endpoint was not found."""

    code: str = "not_found"


class OdooServerError(OdooError):
    """Odoo server failure (HTTP 5xx) or malformed response."""

    code: str = "server_error"


class OdooConnectionError(OdooError):
    """Network failure or timeout while contacting Odoo."""

    code: str = "connection_error"
