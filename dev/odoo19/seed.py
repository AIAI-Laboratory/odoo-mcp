from datetime import datetime


def seed(env):
    if env["product.product"].search([("default_code", "=", "LAP-DELL-5440")], limit=1):
        print("SEED_SKIPPED")
        return

    company = env.company
    company.write({"name": "Công ty TNHH Thiết bị Văn phòng Minh Phát"})
    vnd = env.ref("base.VND", raise_if_not_found=False)
    if vnd:
        company.write({"currency_id": vnd.id})
    uom = env.ref("uom.product_uom_unit")

    def mk_partner(name, city):
        partner = env["res.partner"].search([("name", "=", name)], limit=1)
        if not partner:
            partner = env["res.partner"].create(
                {"name": name, "city": city, "is_company": True}
            )
        return partner

    vendor_computer = mk_partner("Công ty CP Máy tính An Khang", "Hà Nội")
    vendor_office = mk_partner("Nhà phân phối Văn phòng phẩm Hồng Hà", "Hà Nội")
    customer_law = mk_partner("Công ty TNHH Luật Minh Khang", "Hà Nội")
    customer_school = mk_partner("Trường Quốc tế Sao Mai", "Đà Nẵng")

    goods_category = env.ref("product.product_category_goods")

    def mk_category(name):
        category = env["product.category"].search(
            [("name", "=", name), ("parent_id", "=", goods_category.id)], limit=1
        )
        if not category:
            category = env["product.category"].create(
                {"name": name, "parent_id": goods_category.id}
            )
        return category

    cat_electronics = mk_category("Thiết bị điện tử")
    cat_office = mk_category("Văn phòng phẩm")
    cat_service = env.ref("product.product_category_services")

    wh = env["stock.warehouse"].search([("code", "=", "WH")], limit=1)
    assert wh, "Default warehouse WH not found"
    wh.write({"name": "Kho Hà Nội"})
    wh2 = env["stock.warehouse"].search([("code", "=", "DN")], limit=1)
    if not wh2:
        wh2 = env["stock.warehouse"].create({"name": "Kho Đà Nẵng", "code": "DN"})

    def mk_location(name, parent):
        location = env["stock.location"].search(
            [("name", "=", name), ("location_id", "=", parent.id)], limit=1
        )
        if not location:
            location = env["stock.location"].create(
                {"name": name, "usage": "internal", "location_id": parent.id}
            )
        return location

    stock_wh = wh.lot_stock_id
    stock_dn = wh2.lot_stock_id
    shelf_a1 = mk_location("Kệ A1", stock_wh)
    shelf_a2 = mk_location("Kệ A2", stock_wh)
    shelf_electronics = mk_location("Kệ Điện tử", stock_wh)
    mk_location("Kệ C1", stock_dn)

    has_warranty = "x_warranty_months" in env["product.product"]._fields

    def mk_product(
        name,
        code,
        category,
        tracking="none",
        storable=True,
        ptype="consu",
        price=0.0,
        description=None,
        active=True,
        warranty=None,
    ):
        template = env["product.template"].create(
            {
                "name": name,
                "default_code": code,
                "categ_id": category.id,
                "type": ptype,
                "is_storable": storable,
                "tracking": tracking,
                "uom_id": uom.id,
                "list_price": price,
                "description": description or False,
                "active": active,
            }
        )
        variant = template.product_variant_id
        if warranty is not None and has_warranty:
            variant.write({"x_warranty_months": warranty})
        return variant

    laptop = mk_product(
        "Laptop Dell Latitude 5440",
        "LAP-DELL-5440",
        cat_electronics,
        tracking="serial",
        price=18_500_000,
        description="<p>Laptop doanh nghiệp 14 inch, Core i5, 16GB RAM, 512GB SSD.</p>",
        warranty=24,
    )
    monitor = mk_product(
        "Màn hình Dell P2422H 24 inch",
        "MON-DELL-P2422H",
        cat_electronics,
        tracking="serial",
        price=4_200_000,
        warranty=36,
    )
    router = mk_product(
        "Router Wi-Fi 6 TP-Link Archer AX55",
        "RTR-TPL-AX55",
        cat_electronics,
        tracking="serial",
        price=2_350_000,
        warranty=24,
    )
    ink = mk_product(
        "Mực in HP 85A (CC285A)",
        "INK-HP-85A",
        cat_office,
        tracking="lot",
        price=1_450_000,
    )
    cable = mk_product(
        "Cáp mạng Cat6 UTP 3m",
        "CBL-CAT6-3M",
        cat_office,
        tracking="lot",
        price=45_000,
    )
    paper = mk_product(
        "Giấy in A4 Double A 80gsm (ram 500 tờ)",
        "PAP-A4-DA80",
        cat_office,
        price=85_000,
    )
    chair = mk_product(
        "Ghế văn phòng lưới Ergonomic",
        "CHR-ERG-MESH",
        cat_office,
        price=2_950_000,
    )
    mk_product(
        "Dịch vụ cài đặt & triển khai",
        "SRV-INSTALL",
        cat_service,
        ptype="service",
        storable=False,
        price=500_000,
    )
    mk_product(
        "Màn hình Dell 19 inch (ngừng kinh doanh)",
        "MON-DELL-19-OLD",
        cat_electronics,
        price=1_200_000,
        active=False,
    )

    has_expiry = "expiration_date" in env["stock.lot"]._fields

    def mk_lot(name, product, ref=None, expiration=None):
        lot = env["stock.lot"].search(
            [("name", "=", name), ("product_id", "=", product.id)], limit=1
        )
        if lot:
            return lot
        vals = {"name": name, "product_id": product.id, "company_id": company.id}
        if ref:
            vals["ref"] = ref
        if expiration and has_expiry:
            vals["expiration_date"] = expiration
        return env["stock.lot"].create(vals)

    sn_laptop = [
        mk_lot(name, laptop, ref="HĐ-2026-0012")
        for name in [
            "DL5440-2026-0001",
            "DL5440-2026-0002",
            "DL5440-2026-0003",
            "DL5440-2026-0004",
        ]
    ]
    sn_monitor = [
        mk_lot(name, monitor, ref="HĐ-2026-0012")
        for name in ["P2422H-2026-0001", "P2422H-2026-0002"]
    ]
    sn_router = [
        mk_lot(name, router, ref="HĐ-2026-0012")
        for name in ["AX55-2026-0001", "AX55-2026-0002"]
    ]
    lot_ink_2601 = mk_lot(
        "LOT-INK-2601", ink, ref="HĐ-2026-0015", expiration=datetime(2028, 6, 30)
    )
    lot_ink_2512 = mk_lot(
        "LOT-INK-2512", ink, ref="HĐ-2025-0912", expiration=datetime(2027, 12, 31)
    )
    lot_cat6_2601 = mk_lot("LOT-CAT6-2601", cable, ref="HĐ-2026-0015")
    lot_cat6_2602 = mk_lot("LOT-CAT6-2602", cable, ref="HĐ-2026-0015")

    def make_transfer(
        picking_type,
        source,
        destination,
        partner,
        origin,
        lines,
        note=None,
        confirm=True,
        validate=False,
    ):
        demand_by_product = {}
        for product, quantity, _lot in lines:
            demand_by_product[product] = (
                demand_by_product.get(product, 0) + quantity
            )
        picking = env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": source.id,
                "location_dest_id": destination.id,
                "partner_id": partner.id if partner else False,
                "origin": origin,
                "note": note or False,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "product_uom_qty": quantity,
                            "location_id": source.id,
                            "location_dest_id": destination.id,
                        },
                    )
                    for product, quantity in demand_by_product.items()
                ],
            }
        )
        if not confirm:
            return picking

        picking.action_confirm()
        picking.invalidate_recordset()
        if picking.state == "confirmed":
            picking.action_assign()
        picking.invalidate_recordset()

        tracked_products = {
            product for product, _quantity, _lot in lines if product.tracking != "none"
        }
        for product in tracked_products:
            moves = picking.move_ids.filtered(lambda m: m.product_id == product)
            assert moves, (picking.name, product.default_code, "move missing")
            move = moves[0]
            move.move_line_ids.unlink()
            for line_product, quantity, lot in lines:
                if line_product != product:
                    continue
                assert lot, (picking.name, product.default_code, "lot missing")
                line_location = source
                if picking_type.code != "incoming":
                    quant = env["stock.quant"].search(
                        [
                            ("product_id", "=", product.id),
                            ("lot_id", "=", lot.id),
                            ("location_id", "child_of", source.id),
                            ("quantity", ">", 0),
                        ],
                        order="quantity desc",
                        limit=1,
                    )
                    if quant:
                        line_location = quant.location_id
                env["stock.move.line"].create(
                    {
                        "move_id": move.id,
                        "picking_id": picking.id,
                        "product_id": product.id,
                        "product_uom_id": product.uom_id.id,
                        "quantity": quantity,
                        "lot_id": lot.id,
                        "location_id": line_location.id,
                        "location_dest_id": destination.id,
                        "company_id": picking.company_id.id,
                    }
                )

        picking.invalidate_recordset()
        if validate:
            result = picking.button_validate()
            picking.invalidate_recordset()
            assert result is True, (picking.name, result)
            assert picking.state == "done", (picking.name, picking.state)
        return picking

    make_transfer(
        wh.in_type_id,
        wh.in_type_id.default_location_src_id,
        stock_wh,
        vendor_computer,
        "PO-2026-0012",
        [
            (laptop, 1, sn_laptop[0]),
            (laptop, 1, sn_laptop[1]),
            (laptop, 1, sn_laptop[2]),
            (laptop, 1, sn_laptop[3]),
            (monitor, 1, sn_monitor[0]),
            (monitor, 1, sn_monitor[1]),
            (router, 1, sn_router[0]),
            (router, 1, sn_router[1]),
        ],
        note="<p>Nhập thiết bị điện tử theo đơn mua PO-2026-0012.</p>",
        validate=True,
    )

    make_transfer(
        wh.in_type_id,
        wh.in_type_id.default_location_src_id,
        stock_wh,
        vendor_office,
        "PO-2026-0015",
        [
            (ink, 30, lot_ink_2601),
            (ink, 12, lot_ink_2512),
            (cable, 100, lot_cat6_2601),
            (cable, 60, lot_cat6_2602),
            (paper, 150, None),
            (chair, 25, None),
        ],
        note="<p>Nhập văn phòng phẩm theo đơn mua PO-2026-0015.</p>",
        validate=True,
    )

    make_transfer(
        wh.int_type_id,
        stock_wh,
        shelf_electronics,
        None,
        "INT-2026-0001",
        [
            (laptop, 1, sn_laptop[0]),
            (laptop, 1, sn_laptop[1]),
            (laptop, 1, sn_laptop[2]),
            (monitor, 1, sn_monitor[0]),
            (monitor, 1, sn_monitor[1]),
            (router, 1, sn_router[0]),
        ],
        note="<p>Chuyển thiết bị ra kệ trưng bày.</p>",
        validate=True,
    )

    make_transfer(
        wh.int_type_id,
        stock_wh,
        shelf_a1,
        None,
        "INT-2026-0002",
        [
            (ink, 20, lot_ink_2601),
            (ink, 12, lot_ink_2512),
            (cable, 60, lot_cat6_2601),
            (cable, 40, lot_cat6_2602),
        ],
        note="<p>Chuyển hàng tiêu hao ra Kệ A1.</p>",
        validate=True,
    )

    make_transfer(
        wh.int_type_id,
        stock_wh,
        shelf_a2,
        None,
        "INT-2026-0003",
        [(paper, 100, None), (chair, 15, None)],
        note="<p>Chuyển văn phòng phẩm ra Kệ A2.</p>",
        validate=True,
    )

    make_transfer(
        wh.int_type_id,
        stock_wh,
        stock_dn,
        None,
        "INT-2026-0004",
        [
            (laptop, 1, sn_laptop[3]),
            (router, 1, sn_router[1]),
            (ink, 5, lot_ink_2601),
            (cable, 20, lot_cat6_2601),
            (paper, 20, None),
        ],
        note="<p>Điều chuyển hàng bổ sung cho Kho Đà Nẵng.</p>",
        validate=True,
    )

    make_transfer(
        wh.out_type_id,
        stock_wh,
        wh.out_type_id.default_location_dest_id,
        customer_law,
        "SO-2026-0042",
        [
            (laptop, 1, sn_laptop[1]),
            (ink, 2, lot_ink_2601),
            (paper, 10, None),
        ],
        note="<p>Giao hàng theo đơn bán SO-2026-0042.</p>",
        validate=True,
    )

    make_transfer(
        wh.out_type_id,
        stock_wh,
        wh.out_type_id.default_location_dest_id,
        customer_school,
        "SO-2026-0051",
        [
            (laptop, 1, sn_laptop[2]),
            (ink, 4, lot_ink_2601),
            (cable, 5, lot_cat6_2602),
            (paper, 10, None),
            (chair, 4, None),
        ],
        note="<p>Đơn bán SO-2026-0051 đang chờ xuất kho.</p>",
        validate=False,
    )

    make_transfer(
        wh.in_type_id,
        wh.in_type_id.default_location_src_id,
        stock_wh,
        vendor_office,
        "PO-2026-0018",
        [(ink, 20, None)],
        note="<p>Đơn mua PO-2026-0018 dự kiến hàng về tuần sau.</p>",
        confirm=False,
    )

    env.cr.commit()
    print("SEED_DONE")


seed(env)
