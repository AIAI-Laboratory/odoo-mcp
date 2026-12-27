import json
import logging

from odoo_mcp.core.safety import audit_write


def test_audit_write_success_logs_info_record(caplog):
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    audit_write(
        "adjust_stock",
        "product:1 location:5",
        success=True,
        details={"reason": "count"},
    )

    records = [record for record in caplog.records if record.name == "odoo_mcp.audit"]
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    message = records[0].getMessage()
    assert message.startswith("audit ")
    assert '"tool": "adjust_stock"' in message
    assert '"target": "product:1 location:5"' in message
    assert '"success": true' in message
    assert '"reason": "count"' in message
    payload = json.loads(message.removeprefix("audit "))
    assert payload == {
        "tool": "adjust_stock",
        "target": "product:1 location:5",
        "success": True,
        "details": {"reason": "count"},
    }


def test_audit_write_failure_logs_error(caplog):
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    audit_write(
        "adjust_stock",
        "product:1 location:5",
        success=False,
        error="shortage",
    )

    records = [record for record in caplog.records if record.name == "odoo_mcp.audit"]
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    message = records[0].getMessage()
    assert '"success": false' in message
    assert '"error": "shortage"' in message
    payload = json.loads(message.removeprefix("audit "))
    assert payload == {
        "tool": "adjust_stock",
        "target": "product:1 location:5",
        "success": False,
        "error": "shortage",
    }
