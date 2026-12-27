# Môi trường Odoo 19 dev

Docker Compose dựng Odoo 19 + PostgreSQL 16 để phát triển và kiểm thử
`odoo-mcp` với dữ liệu Inventory thực tế (sản phẩm thường, lô, serial, dịch
vụ; 2 kho; nhiều kệ; phiếu nhập/xuất/điều chuyển; field tùy biến).

- Compose project: `odoo-mcp-dev`.
- Postgres chỉ nằm trong Docker network, **không mở cổng ra host**; chỉ Odoo
  mở cổng `${ODOO_PORT}`.
- Thông tin nhạy cảm (cổng, user, password, tên DB) nằm trong
  `dev/odoo19/.env` (không commit). Mẫu ở `dev/odoo19/.env.example`.

## Chuẩn bị

```powershell
Copy-Item dev/odoo19/.env.example dev/odoo19/.env
notepad dev/odoo19/.env
```

Điền `ODOO_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`,
`ODOO_DB` rồi lưu lại.

## Khởi động lần đầu

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File dev/odoo19/bootstrap.ps1
```

Script pull image, chờ Postgres healthy, khởi tạo DB Odoo với module
`stock` và `product_expiry` (không demo data), rồi chạy Odoo tại
`http://localhost:<ODOO_PORT>`.

## Seed dữ liệu mẫu

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File dev/odoo19/seed.ps1
```

Seed tạo công ty "Công ty TNHH Thiết bị Văn phòng Minh Phát" với dữ liệu:

- Kho Hà Nội (`WH`) và Kho Đà Nẵng (`DN`), các kệ `Kệ A1`, `Kệ A2`,
  `Kệ Điện tử`, `Kệ C1`.
- Sản phẩm serial: laptop Dell Latitude 5440, màn hình Dell P2422H,
  router TP-Link Archer AX55.
- Sản phẩm theo lô: mực in HP 85A (có hạn sử dụng), cáp mạng Cat6.
- Sản phẩm thường: giấy A4, ghế văn phòng; dịch vụ cài đặt; một sản phẩm
  đã ngừng kinh doanh.
- Field tùy biến `x_warranty_months` trên `product.product`.
- Phiếu nhập đã xong, điều chuyển nội bộ đã xong, giao hàng đã xong, một
  giao hàng đang chờ xuất (`assigned`) và một phiếu nhập nháp (`draft`).

Chạy lại seed trên DB đã có dữ liệu sẽ bỏ qua (`SEED_SKIPPED`). Muốn làm
lại từ đầu, xóa volume bằng `down -v` rồi chạy lại bootstrap + seed.

## Dừng / xóa môi trường

```powershell
docker compose --env-file dev/odoo19/.env -f dev/odoo19/docker-compose.yml down
```

Thêm `-v` để xóa luôn dữ liệu Postgres/Odoo.
