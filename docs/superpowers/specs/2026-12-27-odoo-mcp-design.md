# Thiết kế: odoo-mcp — MCP server cho Odoo Inventory

Ngày: 2026-12-27
Trạng thái: chờ duyệt

## 1. Mục tiêu và lý do

Xây dựng một MCP server bằng Python để AI agent đọc và thao tác dữ liệu
**Inventory** của Odoo 19+: sản phẩm, kho, tồn kho, phiếu chuyển kho
(stock.picking). Người dùng cuối là người dùng MCP client (Claude Desktop,
IDE, agent...) cần một cầu nối an toàn giữa mô hình và Odoo.

Thành công của MVP: một agent có thể tìm sản phẩm, xem tồn kho, tạo sản
phẩm, điều chỉnh tồn kho, tạo và xác nhận phiếu chuyển kho thông qua các
tool MCP, với cấu hình tối thiểu là URL Odoo và API key.

## 2. Phạm vi

### Goals

- Chỉ domain Inventory cho MVP: products (product.product / product.template),
  warehouses/locations, stock levels (stock.quant), transfers (stock.picking).
- Chạy với Odoo 19+ qua External JSON-2 API (`/json/2/<model>/<method>`).
- Có cả thao tác đọc và ghi, ghi được bật tường minh bằng cấu hình.
- Cấu trúc mở rộng được sang domain khác (Sales, Purchase...) và sang
  transport Odoo khác (XML-RPC cho Odoo 17/18) mà không phải viết lại core.
- Chất lượng code: PEP 8 (ruff format + lint), Google-style docstrings,
  type hints đầy đủ (mypy), quản lý bằng `uv`.

### Non-goals (MVP)

- Domain ngoài Inventory.
- Odoo < 19 / XML-RPC / JSON-RPC. Chỉ chuẩn bị seam qua `OdooClient` Protocol.
- Authentication cho transport HTTP (OAuth/JWT). HTTP chỉ dùng trong mạng
  tin cậy (dev hoặc sau gateway); chưa hỗ trợ ở MVP.
- Resources, prompts, sampling, caching, subscriptions.
- Hộp thoại xác nhận tương tác (elicitation) hay dry-run cho thao tác ghi.
- Hỗ trợ wizard của Odoo (ví dụ backorder/immediate transfer wizard khi
  validate phiếu chuyển). Gặp wizard thì trả lỗi rõ ràng, không tự xử lý.
- Bật/tắt tool theo nhóm động, custom tool catalog/registry.
- Server tự viết lại các lớp Odoo (khách hàng dùng API key của user/bot
  Odoo, quyền do Odoo kiểm soát).

### Anti-goals

- Không để agent gọi bất kỳ model/method nào của Odoo một cách tùy ý
  (không có tool kiểu "execute arbitrary ORM method"). Miền thao tác là
  danh sách tool cố định, tham số có schema rõ ràng.
- Không expose traceback/debug của Odoo ra cho model.
- Không chạy được ở chế độ ghi nếu chưa bật cấu hình rõ ràng.

## 3. Ràng buộc

- **MCP SDK chính thức v2** (`mcp>=2,<3`): class `MCPServer` từ
  `mcp.server` (không dùng FastMCP cũ). Transport cấu hình ở `run()`.
- **Odoo 19 JSON-2 API**:
  - `POST {ODOO_URL}/json/2/<model>/<method>`
  - Header bắt buộc: `Authorization: bearer <API_KEY>`,
    `Content-Type: application/json`; khuyến nghị `User-Agent: odoo-mcp/<version>`;
    `X-Odoo-Database: <db>` khi có cấu hình database (cần cho server đa DB).
  - Body JSON: các tham số method theo tên (đúng chữ ký ORM: `create(vals_list)`,
    `write(vals)`, `search_read(...)`), cộng `ids` (mảng id, bỏ trống với
    method `@api.model`) và `context` (object, tùy chọn).
  - Many2one trả `[id, "display_name"]` hoặc `false`; cần chuẩn hóa.
  - Thành công: HTTP 200 + JSON là giá trị trả về (method void trả `null`).
  - Lỗi: HTTP 400 (field không tồn tại, `MissingError`...), 401/403 (xác
    thực) hoặc 5xx; body JSON `{name, message, arguments, context, debug}`.
    Không đưa `debug` ra ngoài.
  - Mỗi lời gọi là một transaction riêng; không thể gộp nhiều lời gọi vào
    một transaction. Ưu tiên method `action_*` / method làm xong việc trong
    một lần gọi.
- **Transport**: `stdio` mặc định; `streamable-http` tùy chọn bật bằng env.
  Cùng một `MCPServer`, cùng bộ tool cho cả hai.
- **Python**: quản lý bằng `uv` (`pyproject.toml` + `uv.lock`); Python 3.12+.
- **Thư viện**: `mcp`, `httpx` (async), `pydantic` v2, `pydantic-settings`.
  Dev: `pytest`, `pytest-asyncio`, `ruff`, `mypy`.
- **Logging**: tuyệt đối không ghi ra stdout (stdio dùng stdout cho giao
  thức); mọi log ghi ra stderr. Không log API key.

## 4. Các phương án đã cân nhắc

**A. Phẳng, thuần SDK** — mỗi file trong `tools/` gắn `@mcp.tool()`, gọi
thẳng HTTP client. Nhanh nhưng dễ lặp cross-cutting concerns (map lỗi,
audit, chặn ghi) và khó tách core khỏi domain khi mở rộng.

**B. Tự dựng catalog + schema + runtime** — `ToolSpec`, registry riêng, tự
sinh JSON schema, tự router/middleware. Kiểm soát tối đa nhưng viết lại thứ
SDK đã làm, mất validation/structured output sẵn có, chi phí bảo trì cao.

**C. SDK làm catalog/schema/runtime, mình thêm quy ước mỏng** (đã chọn) —
`@mcp.tool()` là nguồn sự thật duy nhất; schema từ type hints + Pydantic;
mỗi domain là một package tự đăng ký vào `MCPServer`; chỉ tự viết phần SDK
không có: client Odoo, map lỗi, chặn ghi, audit.

Lý do chọn C: đủ kỷ luật để mở rộng domain mà không dựng lại nền tảng của
SDK. Khi thực sự cần registry hay bật/tắt tool động (nhiều domain, nhiều
scope quyền) mới thêm sau.

## 5. Kiến trúc

### 5.1 Thư mục

```
odoo-mcp/
├── pyproject.toml
├── uv.lock
├── .env.example
├── README.md
├── docs/
└── src/odoo_mcp/
    ├── __init__.py
    ├── __main__.py           # entrypoint CLI: đọc config, gọi server.run()
    ├── server.py             # MCPServer, lifespan, instructions, đăng ký domain
    ├── config.py             # pydantic-settings Settings
    ├── core/
    │   ├── __init__.py
    │   ├── client.py         # OdooClient Protocol + Json2Client (httpx)
    │   ├── errors.py         # OdooError hierarchy + map sang ToolError
    │   ├── schemas.py        # Page[T], các kiểu dùng chung
    │   └── safety.py         # audit log cho thao tác ghi
    └── domains/
        ├── __init__.py
        └── inventory/
            ├── __init__.py
            ├── models.py     # Pydantic models input/output
            ├── service.py    # InventoryService: nghiệp vụ, gọi OdooClient
            └── tools.py      # register_tools(mcp, service, read_only)
└── tests/
    ├── unit/
    └── integration/
```

### 5.2 Luồng và ranh giới

```
MCP client ──stdio/http──▶ MCPServer
                              │ @mcp.tool() (tools.py)
                              ▼
                        InventoryService (service.py)
                              │ OdooClient.call(model, method, ...)
                              ▼
                        Json2Client (httpx) ──HTTP──▶ Odoo 19 /json/2
```

- `core/` và `domains/` **không import `mcp`**. Chúng không biết gì về MCP.
- `tools.py` là lớp duy nhất biết `mcp`: khai báo tool, schema, mô tả,
  annotations; bắt `OdooError` → `ToolError`.
- `service.py` chứa nghiệp vụ: chọn model/method/fields, ghép nhiều lời gọi,
  kiểm tra điều kiện (ví dụ phiếu phải ở trạng thái `assigned` mới validate).
- `client.py` chỉ là transport: gọi HTTP, parse response, ném `OdooError`.

### 5.3 `OdooClient` Protocol

```python
class OdooClient(Protocol):
    async def call(
        self,
        model: str,
        method: str,
        *,
        ids: Sequence[int] | None = None,
        context: Mapping[str, Any] | None = None,
        **params: Any,
    ) -> Any: ...
```

- `Json2Client` là implementation duy nhất ở MVP, dùng một `httpx.AsyncClient`
  dùng chung, base URL `{odoo_url}/json/2/`, timeout mặc định 30 giây.
- Không tự retry (đặc biệt không retry thao tác ghi).
- Chấp nhận `transport=httpx.MockTransport` (hoặc client inject sẵn) để
  test không cần Odoo thật.
- Tương lai: `XmlRpcClient` (Odoo 17/18) cài cùng Protocol; factory trong
  `server.py` chọn theo config. Không cần sửa `service.py`/`tools.py`.

### 5.4 Xử lý lỗi

`core/errors.py`:

- `OdooError(Exception)` — base, message an toàn cho người dùng, có `code`.
- `OdooAuthError` (401/403), `OdooValidationError` (400/422),
  `OdooNotFoundError`, `OdooServerError` (5xx), `OdooConnectionError`
  (lỗi mạng/timeout). Odoo 19 JSON-2 trả HTTP 400 cho cả field không tồn
  tại lẫn record không tồn tại, nên phân loại theo `name` trong body:
  lớp exception kết thúc bằng `MissingError` → `OdooNotFoundError`, còn lại
  → `OdooValidationError`.
- `Json2Client` parse error body, lấy `message` (bỏ `name` nội bộ, **không**
  đưa `debug` ra); log `debug` ở mức DEBUG nếu cần điều tra.
- Tool: `except OdooError as exc: raise ToolError(str(exc)) from exc` để
  model đọc được thông báo và tự sửa (SDK chỉ cho `ToolError` hiện message
  ra model). Lỗi ngoài dự kiến để SDK xử lý (log đầy đủ, model thấy thông
  báo chung).

### 5.5 Config (`config.py`)

`pydantic-settings` đọc từ biến môi trường (và `.env` nếu có, tiện cho dev;
`.env` đã nằm trong `.gitignore`).

| Biến | Bắt buộc | Mặc định | Ý nghĩa |
|---|---|---|---|
| `ODOO_URL` | có | — | Base URL Odoo, ví dụ `https://mycompany.example.com` |
| `ODOO_API_KEY` | có | — | API key, kiểu `SecretStr` |
| `ODOO_DATABASE` | không | — | Gửi thành `X-Odoo-Database` khi có |
| `ODOO_MCP_READ_ONLY` | không | `true` | `true`: không đăng ký tool ghi |
| `ODOO_MCP_TRANSPORT` | không | `stdio` | `stdio` hoặc `streamable-http` |
| `ODOO_MCP_HOST` | không | `127.0.0.1` | Chỉ dùng cho HTTP |
| `ODOO_MCP_PORT` | không | `8000` | Chỉ dùng cho HTTP |
| `ODOO_TIMEOUT` | không | `30` | Timeout (giây) cho mỗi request Odoo |
| `ODOO_MCP_LOG_LEVEL` | không | `INFO` | Mức log |

Thiếu config bắt buộc hoặc URL sai → thoát ngay khi khởi động, thông báo
rõ ra stderr, exit code khác 0.

### 5.6 Server và vòng đời

- `server.py` tạo `MCPServer("odoo-mcp", instructions=..., lifespan=...)`.
  Lifespan tạo một `Json2Client` dùng chung và đóng khi tắt; tool lấy
  service qua context của lifespan (không tạo client theo từng request).
- `instructions` ngắn gọn: dùng tool search để lấy id trước khi get/write;
  xác nhận với người dùng trước khi thay đổi tồn kho; ghi chú chế độ
  read-only.
- `server.py` gọi `register_tools(mcp, service, read_only=settings.read_only)`.
- Thêm domain sau này = thêm `domains/<ten>/` + một dòng `register_tools`.
- `__main__.py` / script console `odoo-mcp`: nạp `Settings`, gọi
  `mcp.run(transport=...)`; với `streamable-http` truyền host/port.

### 5.7 Quy ước tool và schema

- Tên tool: snake_case, động từ rõ nghĩa (`search_`, `get_`, `list_`,
  `create_`, `update_`, `adjust_`, `validate_`).
- Tham số: type hints + `Annotated[..., Field(description=..., ge=..., le=...)]`;
  tham số phức tạp gom thành Pydantic model (ví dụ một dòng phiếu chuyển).
- Docstring Google style trên hàm tool vừa là mô tả cho model, vừa là tài
  liệu code; ghi rõ `Args`/`Returns`/`Raises`.
- Trả về Pydantic model / list[model] / `Page[model]` — SDK tự sinh
  `structured_content` và text cho model.
- Annotations: tool đọc `ToolAnnotations(read_only_hint=True)`;
  tool ghi `read_only_hint=False`, `destructive_hint=True` cho
  `adjust_stock`/`validate_transfer`, `destructive_hint=False` cho
  `create_product`/`create_transfer`; `idempotent_hint` theo ngữ nghĩa;
  `open_world_hint=False`.
- Danh sách: mặc định `limit=20`, tối đa 100 (`Field(ge=1, le=100)`), có
  `offset`; trả `Page[T]` gồm `items`, `total`, `limit`, `offset`
  (`total` lấy bằng lời gọi `search_count`).
- Mọi `search_read`/`read` đều truyền `fields=[...]` cố định; Pydantic model
  `extra="ignore"` để chịu được field thêm từ customization.
- Giá trị many2one (`[id, "display_name"]` / `false`) được service chuẩn hóa
  thành `id` + `name` hoặc `None` trước khi trả model; tool không trả raw
  tuple của Odoo.

### 5.8 Tool catalog (MVP)

Đọc (luôn đăng ký):

| Tool | Input chính | Output |
|---|---|---|
| `search_products` | `query?`, `include_archived=False`, `limit`, `offset`, `extra_fields?` | `Page[ProductSummary]` (id, name, sku, type, is_storable, tracking, list_price, qty_available, free_qty, uom) |
| `get_product` | `product_id`, `extra_fields?` | `ProductDetail` |
| `get_stock_levels` | `product_id?`, `warehouse_id?`, `location_id?`, `include_zero=False`, `limit`, `offset`, `extra_fields?` | `Page[StockLevel]` (product, location, quantity, reserved_quantity, available_quantity) |
| `list_warehouses` | — | `list[Warehouse]` (id, name, code, stock location id) |
| `search_locations` | `warehouse_id?`, `usage?`, `query?`, `limit`, `offset`, `extra_fields?` | `Page[Location]` |
| `search_transfers` | `state?`, `query?`, `limit`, `offset`, `extra_fields?` | `Page[TransferSummary]` (id, name, state, origin, partner, picking type, dates) |
| `get_transfer` | `picking_id` | `TransferDetail` kèm `list[MoveLine]` |
| `describe_model` | `model` (allowlist Inventory), `query?` | metadata field từ `fields_get` (name, type, string, relation, readonly, required, store, selection) |

Ghi (chỉ đăng ký khi `ODOO_MCP_READ_ONLY=false`):

| Tool | Input chính | Hành vi |
|---|---|---|
| `create_product` | `name`, `sku?`, `product_type="consu"` (`consu`/`service`), `is_storable=True`, `list_price=0`, `uom_id?`, `extra_values?` | Tạo `product.template` một biến thể; trả `product.product` id, name |
| `update_product` | `product_id`, `name?`, `sku?`, `list_price?`, `description?`, `extra_values?` | Chỉ cập nhật field được phép, partial update |
| `adjust_stock` | `product_id`, `location_id`, `quantity` (>=0), `reason?` | Đặt số lượng kiểm kê trên `stock.quant` rồi `action_apply_inventory`; trả tồn mới |
| `create_transfer` | `transfer_type` (`incoming`/`outgoing`/`internal`), `warehouse_id`, `source_location_id?`, `destination_location_id?`, `lines: list[{product_id, quantity}]`, `origin?`, `note?` | Tạo `stock.picking` + move lines lồng trong một `create`, `action_confirm`, `action_assign`; trả id, name, state |
| `validate_transfer` | `picking_id` | Gọi `button_validate`; trả state mới |

Ghi chú nghiệp vụ:

- **ID sản phẩm**: mọi `product_id` trong tool là ID của `product.product`
  (biến thể). `create_product` tạo `product.template` một biến thể và trả
  ID của `product.product` tương ứng (`product_variant_id`).
  `search_products`/`get_product` liệt kê theo biến thể. `update_product`:
  `name`, `list_price`, `description` cập nhật ở mức template (áp dụng cho
  mọi biến thể của template đó); `sku` (`default_code`) cập nhật ở mức
  biến thể. Chỉnh riêng từng biến thể của sản phẩm nhiều biến thể ngoài MVP.
- **Loại sản phẩm Odoo 19**: `type` là `consu` (Goods), `service`, `combo`;
  `is_storable` là boolean riêng ("Track Inventory"). `create_product` chỉ
  nhận `consu`/`service`; `combo` ngoài MVP. Với `service`, `is_storable`
  luôn là false.
- **Sản phẩm có lô/serial**: MVP chỉ hỗ trợ sản phẩm không theo dõi
  (`tracking = 'none'`). `get_stock_levels` cộng tổng `quantity` theo
  product + location. `adjust_stock` chỉ chạy khi có đúng một quant cho
  product + location (không lot/package/owner); nếu không, trả `ToolError`
  giải thích. Sản phẩm có `tracking != 'none'` bị từ chối rõ ràng ở
  `adjust_stock` và `create_transfer`.
- **`reason` của `adjust_stock`**: chỉ ghi vào audit log local
  (`core/safety.py`), không lưu vào Odoo ở MVP.
- `create_transfer`: service chọn picking type theo `warehouse_id` +
  `transfer_type` (`incoming`/`outgoing`/`internal`). Địa điểm được giải
  quyết theo thứ tự: giá trị truyền tường minh (`source_location_id`/
  `destination_location_id`) > mặc định của picking type > lỗi `ToolError`
  yêu cầu truyền rõ địa điểm. Mọi loại phiếu đều cho phép override địa
  điểm của phía tương ứng. **Chặn source == destination** (picking type
  internal mặc định cả hai là `WH/Stock`). Với Odoo, move lines truyền qua
  `move_ids` lồng nhau trong một lệnh `create` (một transaction).
- `validate_transfer`: chỉ thành công khi phiếu đủ điều kiện và mọi dòng
  có `quantity` đạt demand; `button_validate` trả `True` khi thành công.
  Nếu Odoo trả về dict action wizard (ví dụ `stock.backorder.confirmation`
  khi thiếu số lượng) hoặc phiếu không ở trạng thái cho phép, trả
  `ToolError` mô tả tình huống (wizard ngoài phạm vi MVP).
- `adjust_stock`: tạo quant (nếu chưa có) với `inventory_quantity` +
  `inventory_quantity_set=true`, hoặc `write` quant có sẵn, rồi gọi
  `action_apply_inventory(ids=[quant_id])`; Odoo tự tạo quant bù tại
  location `Inventory adjustment` (usage `inventory`, không nằm trong
  internal). Nếu `action_apply_inventory` trả dict wizard
  (`stock.inventory.conflict` khi quant `is_outdated`) → `ToolError`. Đây là
  hai lời gọi JSON-2 / hai transaction; chấp nhận rủi ro race nhỏ này ở
  MVP và ghi rõ trong docstring/README. Nếu cần đảm bảo nguyên tử tuyệt
  đối, tương lai thêm một Odoo addon mỏng cung cấp method gộp — không làm
  ở MVP.
- Không có tool xóa sản phẩm/phiếu, không có tool gọi ORM tùy ý.

### 5.9 An toàn cho thao tác ghi

- Mặc định read-only: tool ghi **không được đăng ký** (model không thấy
  trong `tools/list`), không chỉ là bị chặn lúc gọi. Muốn ghi phải đặt
  `ODOO_MCP_READ_ONLY=false`.
- Annotations mô tả đúng tính chất read-only/destructive để host tự quyết
  định hỏi người dùng.
- `core/safety.py`: logger audit cho mọi thao tác ghi (tool, id/đối tượng
  tác động, kết quả thành công/thất bại) ghi ra stderr; không log API key.
- Quyền thật sự do Odoo quyết định qua user sở hữu API key (tài liệu
  khuyến nghị dùng bot user với quyền tối thiểu).

### 5.10 Tổng quát hóa cho Odoo có tùy biến (H1)

- `describe_model(model, query?)`: gọi `fields_get` qua JSON-2 với các
  thuộc tính `string`, `type`, `relation`, `readonly`, `required`, `store`,
  `selection`; chỉ cho model trong allowlist Inventory; cache theo process;
  dùng để agent tự khám phá field kể cả field custom (`x_*`).
- `extra_fields: list[str]` (tùy chọn) trên các tool đọc: service kiểm tra
  từng field với metadata `fields_get` (cache); field không tồn tại →
  `ToolError` nêu tên field. Giá trị trả trong `extra: dict[str, Any]` của
  model (many2one đã chuẩn hóa).
- `extra_values: dict[str, Any]` (tùy chọn) trên các tool ghi: chỉ chấp
  nhận field có trong `fields_get`, `readonly=False`, `store=True`, kiểu
  scalar (`char`, `text`, `integer`, `float`, `boolean`, `date`,
  `datetime`, `selection`, `many2one` với id int); từ chối field hệ
  thống/trạng thái và kiểu quan hệ phức tạp (`one2many`, `many2many`,
  `binary`) → `ToolError`. Ghi cùng lệnh create/write chính.
- Field lõi của tool đọc được giao với metadata thực tế (`fields_get`):
  field nào môi trường Odoo không có thì bỏ khỏi truy vấn, model trả
  `None`; tool đọc không sập vì thiếu field. Với ghi, field lõi thiếu →
  `ToolError` rõ ràng.
- Pydantic model `extra="ignore"`; field Odoo thêm không làm lỗi validate.
- Allowlist model Inventory: `product.product`, `product.template`,
  `stock.quant`, `stock.picking`, `stock.move`, `stock.warehouse`,
  `stock.location`, `stock.picking.type`, `uom.uom`.
- Không mở CRUD tổng quát (H2) ở MVP; kiến trúc domain tự đăng ký là seam
  để thêm sau nếu cần.

### 5.11 Kết quả kiểm chứng trên Odoo 19 (spike 2026-12-27)

Môi trường: Docker `odoo:19.0` (19.0-20261223) + `postgres:16`, module
`stock`, DB seed sản phẩm/kho/quant/phiếu (script + compose nằm ở
`spike/odoo19/`, không đưa vào sản phẩm). Các điểm xác nhận:

- Tạo sản phẩm: `product.template/create` với `vals_list` (gồm `type`,
  `is_storable`, `tracking`, `uom_id`, `list_price`, `default_code`);
  `uom.uom` không còn `category_id`; lấy UoM mặc định bằng xmlid
  `uom.product_uom_unit`; id biến thể lấy từ `product_variant_id`.
- `product.product` trả được field computed (`qty_available`, `free_qty`,
  `virtual_available`) qua `search_read`; `type` là `consu`/`service`/`combo`,
  `is_storable` là field riêng.
- Many2one trả `[id, "display_name"]` hoặc `false`.
- `stock.quant`: điều chỉnh tồn bằng cách tạo quant với
  `inventory_quantity` + `inventory_quantity_set=true` (hoặc `write` quant
  có sẵn) rồi `action_apply_inventory(ids=[...])`; thành công trả `null`,
  Odoo tự tạo quant bù tại location `Inventory adjustment` (usage
  `inventory`). Nếu quant `is_outdated`, `action_apply_inventory` trả dict
  wizard `stock.inventory.conflict` → tool phải báo lỗi.
- `stock.picking`: tạo bằng `create` với `move_ids` lồng nhau, sau đó
  `action_confirm` và `action_assign`; phiếu chuyển sang `assigned`.
- `stock.picking.type` internal mặc định source = destination = `WH/Stock`
  → phải chặn source == destination.
- `stock.move`: demand là `product_uom_qty`, thực tế là `quantity`, có
  `picked`, `state`; không có field `name`.
- `button_validate`: trả `True` và chuyển `done` khi phiếu đủ số lượng;
  nếu thiếu (quantity < demand) trả dict wizard
  `stock.backorder.confirmation` và phiếu vẫn `assigned` → tool trả
  `ToolError`, không xử lý wizard.
- `fields_get` chạy qua JSON-2 (135 field với `product.product`); field
  custom thêm qua `ir.model.fields` xuất hiện và đọc/ghi được sau khi Odoo
  reload registry → mô hình `describe_model` + `extra_fields`/`extra_values`
  khả thi.
- Lỗi: field không tồn tại và id không tồn tại đều trả HTTP 400; API key
  sai trả 401; body lỗi kèm `debug` traceback dài.

### 5.9 An toàn cho thao tác ghi

- Mặc định read-only: tool ghi **không được đăng ký** (model không thấy
  trong `tools/list`), không chỉ là bị chặn lúc gọi. Muốn ghi phải đặt
  `ODOO_MCP_READ_ONLY=false`.
- Annotations mô tả đúng tính chất read-only/destructive để host tự quyết
  định hỏi người dùng.
- `core/safety.py`: logger audit cho mọi thao tác ghi (tool, id/đối tượng
  tác động, kết quả thành công/thất bại) ghi ra stderr; không log API key.
- Quyền thật sự do Odoo quyết định qua user sở hữu API key (tài liệu
  khuyến nghị dùng bot user với quyền tối thiểu).

## 6. Kiểm thử và chất lượng

- **Unit**:
  - `Json2Client` + `httpx.MockTransport`: đúng URL/header/body (ids,
    context, params), parse 200, map các dạng lỗi 401/404/422/500, timeout.
  - `config`: biến bắt buộc, mặc định, URL sai, SecretStr không lộ.
  - Tool qua `Client(mcp)` in-memory của SDK: `tools/list` có/không có tool
    ghi theo `read_only`; gọi tool trả đúng `structured_content`; lỗi
    `OdooError` thành `is_error` kèm message; kiểm tra input bounds.
  - Service với fake `OdooClient`: đúng model/method/domain/fields, logic
    suy ra địa điểm, validate state trước khi ghi.
- **Integration** (opt-in, bỏ qua nếu thiếu env `ODOO_TEST_URL`,
  `ODOO_TEST_API_KEY`, `ODOO_TEST_DATABASE`; chạy tay với DB test):
  smoke đọc; luồng ghi tạo sản phẩm → adjust → tạo phiếu → validate.
  Không chạy trong CI mặc định.
- **Lint/format/type**: `ruff check`, `ruff format --check` (E, F, W, I, UP,
  B, D với `pydocstyle.convention = "google"`, line-length 88);
  `mypy src` strict; docstring Google style cho module/class/hàm public.
- **uv**: `uv sync`, `uv run pytest`, `uv run ruff check .`,
  `uv run mypy src`. `uv.lock` commit vào repo.

## 7. Việc để builder tự quyết

- Backend build của `pyproject.toml` (uv_build hay hatchling).
- Cách tổ chức chính xác lời gọi trong service (helpers nội bộ), danh sách
  field cụ thể cho từng model trong `fields=[...]`, cách resolve UoM mặc
  định khi `uom_id` bỏ trống (ưu tiên xmlid `uom.product_uom_unit`, lỗi rõ
  nếu không resolve được).
- Chi tiết format log audit, nội dung `instructions` cụ thể.
- Có/không GitHub Actions ở MVP (không bắt buộc).
