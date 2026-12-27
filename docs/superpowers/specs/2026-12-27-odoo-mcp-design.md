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
  warehouses/locations, stock levels (stock.quant), lots/serials
  (stock.lot), transfers (stock.picking).
- Hỗ trợ đầy đủ sản phẩm theo dõi lô/serial trong đọc và ghi (điều chỉnh
  tồn, nhập/xuất/điều chuyển theo lot/serial), không từ chối các trường
  hợp này.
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
├── dev/
│   └── odoo19/               # Docker Compose Odoo 19 + Postgres cho dev
│       ├── docker-compose.yml
│       ├── .env.example
│       ├── bootstrap.ps1
│       ├── seed.ps1
│       ├── setup_custom_fields.py
│       ├── seed.py
│       └── README.md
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
  thành `RecordRef` (`id`, `name`) hoặc `None` trước khi trả model; tool
  không trả raw tuple của Odoo. Tham chiếu lot/serial dùng cùng kiểu
  `RecordRef` (id `stock.lot` + tên lot/serial, ví dụ `LOT-INK-2601`,
  `DL5440-2026-0001`), `None` với hàng không theo dõi.
- Input tham chiếu lot nhận `lot_id` (id `stock.lot`) hoặc `lot_name` (tên
  lot/serial); hai field loại trừ nhau (trừ trường hợp quy tắc riêng được
  ghi rõ ở từng tool).

### 5.8 Tool catalog (MVP)

Đọc (luôn đăng ký):

| Tool | Input chính | Output |
|---|---|---|
| `search_products` | `query?`, `tracking?` (`none`/`lot`/`serial`), `include_archived=False`, `limit`, `offset`, `extra_fields?` | `Page[ProductSummary]` (id, name, sku, type, is_storable, tracking, list_price, qty_available, free_qty, uom) |
| `get_product` | `product_id`, `extra_fields?` | `ProductDetail` |
| `search_lots` | `product_id?`, `query?`, `limit`, `offset`, `extra_fields?` | `Page[LotSummary]` (id, name, product, product_qty, ref) |
| `get_stock_levels` | `product_id?`, `warehouse_id?`, `location_id?`, `lot_id?`, `include_zero=False`, `limit`, `offset`, `extra_fields?` | `Page[StockLevel]` (product, location, lot, quantity, reserved_quantity, available_quantity) |
| `list_warehouses` | — | `list[Warehouse]` (id, name, code, stock location id) |
| `search_locations` | `warehouse_id?`, `usage?`, `query?`, `limit`, `offset`, `extra_fields?` | `Page[Location]` |
| `search_transfers` | `state?`, `query?`, `limit`, `offset`, `extra_fields?` | `Page[TransferSummary]` (id, name, state, origin, partner, picking type, dates) |
| `get_transfer` | `picking_id` | `TransferDetail` kèm `moves` và `move_lines` (có lot/serial) |
| `describe_model` | `model` (allowlist Inventory), `query?` | metadata field từ `fields_get` (name, type, string, relation, readonly, required, store, selection) |

Ghi (chỉ đăng ký khi `ODOO_MCP_READ_ONLY=false`):

| Tool | Input chính | Hành vi |
|---|---|---|
| `create_product` | `name`, `sku?`, `product_type="consu"` (`consu`/`service`), `is_storable=True`, `tracking="none"` (`none`/`lot`/`serial`), `list_price=0`, `uom_id?`, `extra_values?` | Tạo `product.template` một biến thể; trả `product.product` id, name, tracking |
| `update_product` | `product_id`, `name?`, `sku?`, `list_price?`, `description?`, `extra_values?` | Chỉ cập nhật field được phép, partial update |
| `adjust_stock` | `product_id`, `location_id`, `quantity` (>=0), `lot_id?`, `lot_name?`, `reason?` | Đặt số lượng kiểm kê trên `stock.quant` (theo product+location+lot) rồi `action_apply_inventory`; trả tồn mới |
| `create_transfer` | `transfer_type` (`incoming`/`outgoing`/`internal`), `warehouse_id`, `source_location_id?`, `destination_location_id?`, `lines: list[TransferLineInput]` (`product_id`, `quantity`, `lot_id?`, `lot_name?`), `origin?`, `note?` | Tạo picking + moves, `action_confirm`, thay move line cho hàng lô/serial; trả `TransferDetail` |
| `validate_transfer` | `picking_id` | Kiểm tra phiếu đủ điều kiện rồi gọi `button_validate`; trả `TransferDetail` |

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
  luôn là false. `tracking` chỉ hợp lệ với hàng storable (`type='consu'` và
  `is_storable=True`); `create_product` từ chối `tracking != 'none'` cho
  service/không storable.
- **Lô/serial**:
  - Nguồn sự thật là `product.product.tracking` (`none`/`lot`/`serial`) và
    `stock.lot` (đại diện cả lô và serial; với `serial`, mỗi lot là một
    serial và tối đa 1 đơn vị tồn).
  - `search_lots` để agent tìm `lot_id` theo product/tên; `query` tìm trong
    `name`/`ref`; `product_qty` là tồn hiện tại của lot (computed của Odoo).
  - `get_stock_levels`: mặc định chỉ lấy quant ở location `usage='internal'`;
    gom nhóm theo product + location + lot (`lot=None` với hàng không theo
    dõi); `location_id`/`warehouse_id` bao gồm location con;
    `include_zero=False` ẩn dòng có quantity = reserved = 0; `lot_id?` lọc
    theo lot. Owner/package chưa tách riêng ở MVP. Gom nhóm trong service từ
    `search_read` (tối ưu bằng `read_group` sau nếu dữ liệu lớn).
  - `get_transfer`: mỗi move line trả product, lot (`RecordRef | None`), quantity,
    picked, location, location_dest.
  - `create_product`: nhận `tracking`; trả id biến thể, name, tracking.
  - `adjust_stock`:
    - Sản phẩm phải storable (`type='consu'`, `is_storable=True`); nếu không
      (service/không storable) → `ToolError`.
    - Hàng `tracking='none'`: cấm `lot_id`/`lot_name`; cần đúng một quant
      cho product+location (không owner/package); nhiều hơn 1 hoặc có
      owner/package → `ToolError`.
    - Hàng `tracking='lot'`: bắt buộc đúng một trong `lot_id`/`lot_name`;
      `quantity >= 0`.
    - Hàng `tracking='serial'`: bắt buộc đúng một trong `lot_id`/`lot_name`;
      `quantity` chỉ được `0` hoặc `1` (0 đưa quant về 0; Odoo từ chối tồn
      > 1 cho một serial).
    - `lot_id` phải tồn tại và thuộc product; `lot_name` tìm đúng tên cho
      product, nếu chưa có thì tạo `stock.lot` mới (`name`, `product_id`,
      công ty mặc định) — có thể để lại lot mồ côi nếu bước sau lỗi. Quant
      cần duy nhất cho product+location+lot, không owner/package.
    - Tìm quant; nếu chưa có thì `create` với `inventory_quantity` +
      `inventory_quantity_set=true` (+ `lot_id`), nếu có thì `write` hai
      field đó; rồi gọi `action_apply_inventory(ids=[quant_id])`; Odoo tự
      tạo quant bù tại location `Inventory adjustment` (usage `inventory`).
      Nếu `action_apply_inventory` trả dict wizard (`stock.inventory.conflict`
      khi quant `is_outdated`) → `ToolError`. Đây là nhiều lời gọi JSON-2 /
      nhiều transaction (tạo lot nếu cần, tạo/write quant, apply, đọc lại);
      chấp nhận rủi ro race nhỏ ở MVP và ghi rõ trong docstring/README. Nếu
      cần nguyên tử tuyệt đối, tương lai thêm Odoo addon mỏng cung cấp method
      gộp — không làm ở MVP.
  - `create_transfer`:
    - Mỗi dòng `TransferLineInput`: `product_id`, `quantity > 0`, `lot_id?`,
      `lot_name?`. Product phải active và storable; service/không storable bị
      từ chối.
    - Quy tắc theo tracking: `none`: cấm `lot_id`/`lot_name`. `lot`: bắt buộc
      đúng một lot ref; quantity > 0. `serial`: bắt buộc đúng một lot ref;
      quantity phải bằng 1 (mỗi serial là một dòng riêng). Không cho trùng
      `(product_id, lot)` trong cùng một phiếu (kể cả `lot_name` chuẩn hóa)
      → `ToolError`.
    - Giải quyết lot:
      - `incoming`: `lot_name` có thể là lot mới (truyền `lot_name` xuống
        move line để Odoo tự tạo khi validate) hoặc trùng tên lot đã có của
        product (service resolve sang `lot_id`); `lot_id` phải tồn tại và
        thuộc product.
      - `outgoing`/`internal`: `lot_id` hoặc `lot_name` phải resolve tới
        `stock.lot` đã tồn tại của product; không có → `ToolError`.
    - Chọn picking type theo `warehouse_id` + `transfer_type`
      (`incoming`/`outgoing`/`internal`). Địa điểm theo thứ tự: giá trị truyền
      tường minh (`source_location_id`/`destination_location_id`) > mặc định
      của picking type > `ToolError` yêu cầu truyền rõ. Mọi loại phiếu đều
      cho phép override địa điểm của phía tương ứng. Chặn source ==
      destination (picking type internal mặc định cả hai là stock location).
    - Luồng ghi (không validate; để `validate_transfer` xử lý):
      1. Với sản phẩm tracked ở `outgoing`/`internal`: lập kế hoạch phân bổ
         tồn khả dụng **theo từng location thực tế** trong cây con của
         location nguồn, cho từng cặp (product, lot): dùng quant
         `quantity - reserved_quantity` (phiếu chưa tạo nên chưa có
         reservation của phiếu này); thiếu → `ToolError` nêu product/lot/
         khả dụng/yêu cầu. Bước này bắt buộc vì tạo move line với location
         cha khi quant chỉ nằm ở location con sẽ làm Odoo trừ âm tại cha mà
         không lấy tồn từ con.
      2. Tạo `stock.picking` bằng một lệnh `create` với `move_ids` lồng nhau:
         gom mỗi product thành một `stock.move` với `product_uom_qty` bằng
         tổng quantity của các dòng (Odoo tự gộp move cùng product khi
         confirm).
      3. Gọi `action_confirm`; nếu state còn `confirmed` thì gọi
         `action_assign` (Odoo 19 thường tự assign ngay khi confirm). Với
         từng product tracked: lấy move tương ứng, `unlink` các move line tự
         động của move đó, rồi tạo các `stock.move.line` tường minh theo
         từng dòng input:
         - `incoming`: `location_id=source`, `location_dest_id=destination`,
           `lot_id` (lot đã có) hoặc `lot_name` (lot mới).
         - `outgoing`/`internal`: tách theo phân bổ location ở bước 1
           (`location_id` = location thực có quant, `location_dest_id=
           destination`, `lot_id`).
         - Field bắt buộc của move line: `move_id`, `picking_id`,
           `product_id`, `product_uom_id`, `quantity`, `location_id`,
           `location_dest_id`, `company_id`.
         Hàng `tracking='none'` giữ move line do Odoo tự tạo.
      4. Đọc lại picking + moves + move lines, trả `TransferDetail` (thường
         state `assigned`; nếu thiếu tồn hàng untracked, Odoo có thể giữ
         `confirmed`/`partially_available`).
    - Không dùng wizard; không tạo backorder.
  - `validate_transfer`:
    - Đọc picking; chỉ chấp nhận state `assigned` (draft phải confirm trước;
      done/cancel → `ToolError`).
    - Mọi move phải có demand > 0 và `quantity == product_uom_qty` (đủ
      reservation); nếu thiếu → `ToolError` hướng dẫn kiểm tra tồn/lot
      (tránh wizard backorder).
    - Mọi move line của hàng tracked (quantity > 0) phải có `lot_id` hoặc
      `lot_name`; thiếu → `ToolError` (Odoo sẽ báo thiếu lot/serial khi
      validate).
    - Gọi `button_validate(ids=[picking_id])`; nếu trả `True` và state `done`
      → trả `TransferDetail` mới; nếu trả dict wizard
      (`stock.backorder.confirmation`, `stock.immediate.transfer`...) →
      `ToolError` mô tả; lỗi `UserError`/`ValidationError` của Odoo map qua
      `OdooError` thành `ToolError`.
    - Odoo 19 tự đánh dấu `picked` khi validate; tool không cần set trước.
- **`reason` của `adjust_stock`**: chỉ ghi vào audit log local
  (`core/safety.py`), không lưu vào Odoo ở MVP.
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
  model (many2one đã chuẩn hóa). Ví dụ thực tế: `search_lots` với
  `extra_fields=["expiration_date"]` đọc hạn sử dụng khi module
  `product_expiry` có mặt, hoặc `extra_fields=["x_warranty_months"]` trên
  `search_products`.
- `extra_values: dict[str, Any]` (tùy chọn) trên các tool ghi: chỉ chấp
  nhận field có trong `fields_get`, `readonly=False`, `store=True`, kiểu
  scalar (`char`, `text`, `integer`, `float`, `boolean`, `date`,
  `datetime`, `selection`, `many2one` với id int); từ chối field hệ thống/
  trạng thái, field lõi do tool quản lý (`type`, `is_storable`, `tracking`,
  `uom_id`, `active`, `state`, `company_id`, ...), field readonly/không
  store và kiểu quan hệ phức tạp (`one2many`, `many2many`, `binary`) →
  `ToolError`. Ghi cùng lệnh create/write chính.
- Field lõi của tool đọc được giao với metadata thực tế (`fields_get`):
  field nào môi trường Odoo không có thì bỏ khỏi truy vấn, model trả
  `None`; tool đọc không sập vì thiếu field. Với ghi, field lõi thiếu →
  `ToolError` rõ ràng.
- Pydantic model `extra="ignore"`; field Odoo thêm không làm lỗi validate.
- Allowlist model Inventory: `product.product`, `product.template`,
  `stock.quant`, `stock.picking`, `stock.move`, `stock.move.line`,
  `stock.lot`, `stock.warehouse`, `stock.location`, `stock.picking.type`,
  `uom.uom`.
- Không mở CRUD tổng quát (H2) ở MVP; kiến trúc domain tự đăng ký là seam
  để thêm sau nếu cần.

### 5.11 Kết quả kiểm chứng trên Odoo 19 (môi trường dev)

Môi trường dev nằm ở `dev/odoo19/` (Docker Compose project `odoo-mcp-dev`,
image `odoo:19.0` bản 19.0-20261223 + `postgres:16`, module `stock` và
`product_expiry`). Postgres không mở cổng ra host; chỉ Odoo mở cổng
`${ODOO_PORT}`. Các biến nhạy cảm (`ODOO_PORT`, `POSTGRES_USER`,
`POSTGRES_PASSWORD`, `POSTGRES_DB`, `ODOO_DB`) lấy từ `dev/odoo19/.env`
(mẫu `dev/odoo19/.env.example`, `.env` bị ignore). `bootstrap.ps1` khởi tạo
DB, `seed.ps1` tạo field tùy biến `x_warranty_months` và seed dữ liệu thực
tế: công ty "Công ty TNHH Thiết bị Văn phòng Minh Phát" (VND), 2 kho Hà Nội
(`WH`) / Đà Nẵng (`DN`), các kệ, nhà cung cấp/khách hàng, sản phẩm thường/
lô/serial/dịch vụ/ngừng kinh doanh, lô mực có hạn sử dụng, phiếu nhập/xuất/
điều chuyển đã xong, một giao hàng `assigned` đang giữ hàng và một phiếu
nhập `draft`.

Các điểm xác nhận:

- Tạo sản phẩm: `product.template/create` với `vals_list` (gồm `type`,
  `is_storable`, `tracking`, `uom_id`, `list_price`, `default_code`);
  `uom.uom` không còn `category_id`; lấy UoM mặc định bằng xmlid
  `uom.product_uom_unit`; id biến thể lấy từ `product_variant_id`.
  `product.product` trả được field computed (`qty_available`, `free_qty`,
  `virtual_available`); `type` là `consu`/`service`/`combo`, `is_storable`
  là field riêng.
- Odoo 19 (chỉ cài `stock`) không còn `customer_rank`/`supplier_rank` trên
  `res.partner`; category mặc định là `Goods`/`Services`/`Expenses` (xmlid
  `product.product_category_goods`, `product.product_category_services`).
- Many2one trả `[id, "display_name"]` hoặc `false`.
- `stock.quant`: điều chỉnh tồn bằng cách tạo quant với `inventory_quantity`
  + `inventory_quantity_set=true` (hoặc `write` quant có sẵn) rồi
  `action_apply_inventory(ids=[...])`; thành công trả `null`, Odoo tự tạo
  quant bù tại location `Inventory adjustment` (usage `inventory`). Nếu
  quant `is_outdated`, `action_apply_inventory` trả dict wizard
  `stock.inventory.conflict` → tool phải báo lỗi. Với serial, Odoo từ chối
  `inventory_quantity > 1` (`ValidationError` "serial number has already
  been assigned"); đặt `inventory_quantity=0` đưa quant serial về 0 thành
  công. Tạo quant có sẵn `lot_id` + `inventory_quantity` rồi apply hoạt
  động.
- `stock.picking`: tạo bằng `create` với `move_ids` lồng nhau (commands)
  qua JSON-2 hoạt động; `action_confirm` ở Odoo 19 tự assign khi có tồn
  (state thành `assigned`), vẫn gọi `action_assign` nếu state còn
  `confirmed`. `button_validate` trả JSON `true` và tự đánh dấu `picked`;
  không cần set `picked` thủ công. Nếu thiếu số lượng (quantity < demand)
  trả dict wizard `stock.backorder.confirmation` và phiếu vẫn `assigned` →
  tool trả `ToolError`, không xử lý wizard.
- `stock.picking.type` internal mặc định source = destination = `WH/Stock`
  → phải chặn source == destination.
- `stock.move`: demand là `product_uom_qty`, thực tế là `quantity`, có
  `picked`, `state`; không có field `name`. Odoo gộp nhiều dòng cùng product
  trong một picking thành một `stock.move` khi confirm → service gom move
  theo product rồi tự tạo move lines theo lot.
- Lô/serial:
  - Incoming: sau confirm Odoo tạo sẵn move line (với serial, tự tách thành
    các dòng quantity 1); set `lot_name` trên move line rồi validate thì
    Odoo tự tạo `stock.lot` và quant; move line dùng `lot_id` của lot đã
    tạo trước cũng validate thành công (seed dùng cách này để gắn
    `expiration_date`/`ref`). Nhiều serial trong một phiếu: mỗi serial một
    move line quantity 1.
  - Outgoing/internal: Odoo tự reserve một lot theo chiến lược removal mặc
    định và gắn `lot_id` vào move line; có thể `unlink` move line tự động
    rồi tạo move line tường minh với `lot_id` chỉ định và validate thành
    công. **Quan trọng:** nếu tạo move line với `location_id` là location
    cha (ví dụ `WH/Stock`) trong khi quant của lot nằm ở location con (ví
    dụ `WH/Stock/Kệ A1`), Odoo vẫn validate nhưng trừ âm quant tại location
    cha và không đụng tới tồn ở con; vì vậy outgoing/internal cho hàng
    tracked phải phân bổ theo từng location thực có quant (`quantity -
    reserved_quantity`) và tách move line theo location.
  - Field bắt buộc khi tạo `stock.move.line` qua JSON-2: `move_id`,
    `picking_id`, `product_id`, `product_uom_id`, `quantity`, `lot_id`
    hoặc `lot_name`, `location_id`, `location_dest_id`, `company_id`.
  - `fields_get` chạy qua JSON-2 (135 field với `product.product` khi có
    field custom); field custom `x_warranty_months` thêm qua
    `ir.model.fields` xuất hiện và đọc/ghi được sau khi Odoo reload registry
    (`seed.ps1` restart Odoo sau khi seed). `stock.lot` có 42 field cơ bản;
    khi cài `product_expiry` có thêm `expiration_date` và đọc được qua
    `search_read`/`extra_fields` → mô hình `describe_model` +
    `extra_fields`/`extra_values` khả thi.
- Lỗi: field không tồn tại và id không tồn tại đều trả HTTP 400; API key
  sai trả 401; body lỗi kèm `debug` traceback dài (phải bỏ đi).

## 6. Kiểm thử và chất lượng

- **Unit**:
  - `Json2Client` + `httpx.MockTransport`: đúng URL/header/body (ids,
    context, params), parse 200, map các dạng lỗi 401/404/422/500, timeout.
  - `config`: biến bắt buộc, mặc định, URL sai, SecretStr không lộ.
  - Tool qua `Client(mcp)` in-memory của SDK: `tools/list` có/không có tool
    ghi theo `read_only`; gọi tool trả đúng `structured_content`; lỗi
    `OdooError` thành `is_error` kèm message; kiểm tra input bounds.
  - Service với fake `OdooClient`: đúng model/method/domain/fields, logic
    suy ra địa điểm, quy tắc lot/serial (validate line, resolve lot mới/cũ,
    phân bổ location cho tracked outgoing/internal), validate state trước
    khi ghi.
- **Integration** (opt-in, bỏ qua nếu thiếu env `ODOO_TEST_URL`,
  `ODOO_TEST_API_KEY`, `ODOO_TEST_DATABASE`; chạy tay với môi trường dev):
  smoke đọc (products/lots/stock levels/transfers); luồng ghi:
  - tạo sản phẩm thường + `adjust_stock` + `create_transfer` (untracked) +
    `validate_transfer`;
  - sản phẩm `tracking='lot'`: nhập lot mới qua `create_transfer`
    (`lot_name`) + validate → lot xuất hiện trong `search_lots`; xuất/
    điều chuyển với `lot_id`; `adjust_stock` theo lot;
  - sản phẩm `tracking='serial'`: nhập/xuất serial; chặn quantity > 1;
  - kiểm tra `validate_transfer` từ chối phiếu thiếu tồn, phiếu draft/done;
  - kiểm tra `extra_fields` (đọc `expiration_date`, `x_warranty_months`) và
    `extra_values` (ghi field custom, từ chối field readonly/không hợp lệ).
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
