import json
import logging

from odoo_mcp.core.safety import audit_write


def test_audit_write_success_logs_info_record(caplog):
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    audit_write(
        "update_records",
        "model:product.product:ids=1",
        success=True,
        details={"fields": ["name"]},
    )

    records = [record for record in caplog.records if record.name == "odoo_mcp.audit"]
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    message = records[0].getMessage()
    assert message.startswith("audit ")
    assert '"tool": "update_records"' in message
    assert '"target": "model:product.product:ids=1"' in message
    assert '"success": true' in message
    assert '"fields": ["name"]' in message
    payload = json.loads(message.removeprefix("audit "))
    assert payload == {
        "tool": "update_records",
        "target": "model:product.product:ids=1",
        "success": True,
        "details": {"fields": ["name"]},
    }


def test_audit_write_failure_logs_error(caplog):
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    audit_write(
        "update_records",
        "model:product.product:ids=1",
        success=False,
        error="access denied",
    )

    records = [record for record in caplog.records if record.name == "odoo_mcp.audit"]
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    message = records[0].getMessage()
    assert '"success": false' in message
    assert '"error": "access denied"' in message
    payload = json.loads(message.removeprefix("audit "))
    assert payload == {
        "tool": "update_records",
        "target": "model:product.product:ids=1",
        "success": False,
        "error": "access denied",
    }
