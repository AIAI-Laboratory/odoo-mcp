model = env["ir.model"]._get("product.product")
field = env["ir.model.fields"].search(
    [("model_id", "=", model.id), ("name", "=", "x_warranty_months")],
    limit=1,
)
if not field:
    field = env["ir.model.fields"].create(
        {
            "name": "x_warranty_months",
            "field_description": "Số tháng bảo hành",
            "model_id": model.id,
            "ttype": "integer",
            "store": True,
        }
    )
env.cr.commit()
print("CUSTOM_FIELDS_OK", field.name)
