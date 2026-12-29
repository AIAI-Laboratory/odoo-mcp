# Thiết kế: odoo-mcp - Core tools tổng quát + middleware kiểm soát

Ngày: 2026-12-29
Trạng thái: thay thế phần tool catalog của
`2026-12-27-odoo-mcp-design.md` (spec cũ vẫn giữ làm lịch sử).

## 1. Mục tiêu và lý do

Hiện tại server chỉ có 14 tool riêng cho Inventory (`search_products`,
`create_transfer`, ...). Mỗi domain mới sẽ phải viết lại một bộ tool tương tự.
Mục tiêu là thay thế chúng bằng một bộ **core tools tổng quát**, ánh xạ trực
tiếp các method phổ biến của Odoo ORM, để dùng được cho mọi model Odoo; tool
riêng của domain chỉ được thêm vào `domains/<tên>/` khi thật sự cần hành vi
nghiệp vụ đặc thù.

## 2. Phạm vi

### Goals

- 11 core tools: 7 read (luôn đăng ký) + 4 write/operation (chỉ đăng ký khi
  `ODOO_MCP_READ_ONLY=false`).
- `model` truyền vào tool là **tên ORM model** (vd `stock.picking`).
- Mapping Odoo method rõ ràng: `search_read`, `search_count`, `read`,
  `fields_get`, `formatted_read_group`, `name_search`, `create`, `write`,
  `unlink`; `execute_action` gọi method nghiệp vụ khác.
- Middleware kiểm tra quyền + bảo mật trước mọi `tools/call`, đặc biệt là ghi.
- Loại bỏ 14 tool Inventory hiện tại và code domain Inventory đi kèm; giữ
  khung `domains/` trống cho domain tương lai.
- Cập nhật README, test unit/integration và thêm spec này.

### Non-goals

- Không có allowlist model/method cấu hình qua env (đã chốt: thêm domain không
  cần sửa config).
- Không tự xoá/ghi đè domain cũ ngoài Inventory; không giữ tool Inventory cũ.
- Không thêm cơ chế elicitation/confirmation; không thêm transport mới.
- Không phân quyền theo từng MCP client/user (một API key Odoo duy nhất như
  hiện tại).

### Anti-goals

- Không để `execute_action` gọi lại các method đã có tool riêng hoặc method
  private (`_...`).
- Không để middleware tin vào việc tool ghi "đã bị ẩn" khi read-only: middleware
  phải tự từ chối (defense in depth).
- Không để lỗi policy rò rỉ giá trị nhạy cảm/API key.

## 3. Ràng buộc

- Python 3.12+, `uv`, MCP Python SDK v2, `mcp>=2,<3`, Odoo 19+ JSON-2 API.
- Middleware dùng `mcp.server._method_middleware.MethodMiddleware` với hook
  `on_call_tool`, truyền qua `MCPServer(..., middleware=[...])`. API này được
  SDK đánh dấu *provisional* trong 2.x; chấp nhận vì pin `mcp>=2,<3` và sẽ có
  test tích hợp với SDK.
- Read-only mặc định `ODOO_MCP_READ_ONLY=true`.
- Logs chỉ ra stderr, không log API key; audit hiện có (`audit_write`) được giữ
  và mở rộng cho core write tools.
- Code comments/docstrings/tool descriptions/README bằng tiếng Anh; design spec
  bằng tiếng Việt.
- PEP 8, ruff, mypy strict, pytest; `Page[T]` mặc định limit 20, tối đa 100.

## 4. Các phương án đã cân nhắc

1. **Thin pass-through**: core tools gọi Odoo, chỉ audit + redact, tin Odoo ACL.
   Đơn giản nhưng không có lớp bảo vệ phía server trước `delete_records` trên
   model hệ thống.
2. **Policy allowlist cấu hình env** (`ODOO_MCP_ALLOWED_MODELS`,
   `ODOO_MCP_ALLOWED_METHODS`): chặt nhưng phải sửa env mỗi khi thêm domain.
3. **Allowlist khai báo theo domain trong code**: thêm domain mới phải khai báo
   model/method trong package; core tools chỉ chạm model đã đăng ký.
4. **Denylist cố định + SDK middleware + Odoo ACL (đã chọn)**: core tools gọi
   được mọi model Odoo trừ denylist hệ thống cố định trong code; read-only ẩn
   tool ghi; middleware chặn trước khi tới handler; Odoo ACL là lớp cuối.
   Thêm domain mới không cần sửa config. Đánh đổi: phạm vi ghi rộng, phụ thuộc
   chất lượng API key/ACL của Odoo.

## 5. Kiến trúc

### 5.1 Thư mục

```
src/odoo_mcp/
  core/
    client.py      # Json2Client (giữ nguyên) + OdooClient Protocol
    errors.py      # thêm PolicyError
    policy.py      # NEW: denylist, method guard, ToolPolicyMiddleware
    safety.py      # audit_write (giữ nguyên)
    schemas.py     # RecordRef, Page + thêm ModelInfo
    service.py     # NEW: OdooService (11 thao tác tổng quát)
    tools.py       # NEW: register_core_tools + run_tool_call
  domains/         # chỉ còn __init__.py; domain tương lai thêm package tại đây
  runtime.py       # AppState(service: OdooService)
  server.py        # lifespan + middleware + register_core_tools
  config.py        # giữ nguyên (không thêm biến env)
```

- Xoá `src/odoo_mcp/domains/inventory/` (models, service, tools, `__init__`).
- Mọi domain tương lai dùng chung `OdooClient` trong lifespan; nếu cần service
  riêng thì thêm field vào `AppState` và gọi `register_*_tools` trong
  `server.py`.

### 5.2 Policy (`core/policy.py`)

- `DENIED_MODEL_PREFIXES = ("ir.", "base.", "base_import.")`.
- `DENIED_MODELS = frozenset({"res.users", "res.users.apikeys", "res.users.log",
  "res.groups", "res.groups.privilege", "res.config.settings"})`.
  `res.partner` được phép.
- `is_model_denied(model: str) -> bool`: true nếu khớp prefix hoặc exact set.
- `RESERVED_ACTION_METHODS = frozenset({"search_read", "search",
  "search_count", "read", "create", "write", "unlink", "fields_get",
  "formatted_read_group", "name_search"})`.
- Quy tắc canonical (dùng chung cho middleware, service, audit và tham số gửi
  Odoo; **không** tự strip/lowercase, input không đúng canonical bị từ chối):
  - model: chuỗi khớp `^[a-z0-9_]+(\.[a-z0-9_]+)*$` (không khoảng trắng, không
    `/`, `..`, ký tự lạ, không chữ hoa).
  - method: chuỗi khớp `^[A-Za-z][A-Za-z0-9_]*$` (không bắt đầu bằng `_`).
  - Giá trị đã validate được giữ nguyên và dùng thống nhất cho policy check,
    audit và URL `/json/2/{model}/{method}`.
- `check_action_method(method)`: từ chối method không đúng regex, nằm trong
  reserved set, hoặc bắt đầu bằng `_` (kể cả rỗng/không phải chuỗi), raise
  `PolicyError`.
- `check_model(model)`: từ chối model không phải `str`, không đúng regex, hoặc
  bị deny, raise `PolicyError`.
- `check_tool_call(tool, arguments, *, read_only, write_tools) -> None`:
  hàm thuần dùng chung cho middleware và test. Thứ tự kiểm tra:
  1. Nếu `read_only` và `tool` thuộc `write_tools` -> từ chối.
  2. Nếu `arguments.get("model")` có mặt: phải là `str` và không bị deny.
  3. Nếu `tool == "execute_action"`: `method` phải là `str` và `check_action_method`.
  Lỗi trả về thông điệp cố định, không chứa giá trị nhạy cảm.
- `ToolPolicyMiddleware(MethodMiddleware)`: override `on_call_tool(ctx, params,
  call_next)`. Nếu `check_tool_call` raise `PolicyError`:
  - ghi audit thất bại cho write tool (`audit_write(tool, target, success=False,
    error="policy denied: ...")`), log warning;
  - trả `CallToolResult(content=[TextContent(type="text", text=...)], is_error=True)`
    (tool error theo MCP, không phải protocol error);
  - không gọi `call_next`.
- `write_tools` được truyền từ `server.py` dựa trên catalog tool; domain tool
  ghi trong tương lai phải được thêm vào set này.

### 5.3 Service (`core/service.py`)

`OdooService(client: OdooClient)` — mọi method async, gọi `client.call`.
Service tự kiểm tra lại policy (`check_model`, `check_action_method`) để
defense in depth cho domain tool gọi trực tiếp và test; middleware vẫn là lớp
chặn chính của MCP. Ngoại lệ duy nhất: các truy vấn metadata nội bộ của
`list_models` trên `ir.model` gọi thẳng `client.call("ir.model", ...)` trong
helper private, không đi qua `check_model` (vì `ir.*` bị deny với input người
dùng); `list_models` không có tham số `model`. `get_model_schema` vẫn
`check_model` như mọi tool khác.

Quy ước chung:

- Domain mặc định `[]`; `fields` `None` -> `["display_name"]` (payload an toàn;
  muốn mọi field thì truyền danh sách field từ `get_model_schema`).
- `limit` mặc định 20, `1..100`; `offset >= 0`; `ids`/`vals_list` tối đa 100
  phần tử, `ids` tối thiểu 1 khi bắt buộc.
- Trả về nguyên giá trị JSON-2 đã decode (không chuẩn hoá many2one), trừ:
  - `create_records` chuẩn hoá kết quả thành `list[int]` (int -> `[int]`,
    list -> list int; dạng khác -> `OdooServerError`).
  - `name_search_records` chuẩn hoá list cặp `[id, display_name]` thành
    `list[RecordRef]`; response sai dạng -> `OdooServerError`.
- Lỗi Odoo dùng nguyên mapping của `Json2Client`; policy raise `PolicyError`.

### 5.4 Tool catalog (`core/tools.py`)

Ký hiệu: R = read (luôn đăng ký), W = write/operation (chỉ khi read-only=false).
Tất cả tool dùng `ctx: Context[AppState]` (hidden, không nằm trong description
model-facing), docstring Google style, trả lỗi qua `ToolError`.

| Tool | Loại | Odoo method | Tham số (mặc định / ràng buộc) | Trả về | Annotations |
|---|---|---|---|---|---|
| `list_models` | R | `ir.model` `search_read`/`search_count` | `query: str \| None=None`, `offset=0`, `limit=20` | `Page[ModelInfo]` | `_READ` |
| `get_model_schema` | R | `fields_get` | `model: str`, `allfields: list[str] \| None=None`, `attributes: list[str] \| None=None` | `dict[str, Any]` | `_READ` |
| `search_records` | R | `search_read` (+ `search_count`) | `model`, `domain: list[Any] \| None=None`, `fields: list[str] \| None=None`, `offset=0`, `limit=20`, `order: str \| None=None` | `Page[dict[str, Any]]` | `_READ` |
| `get_records` | R | `read` | `model`, `ids: list[int]` (1..100), `fields: list[str] \| None=None`, `load: str \| None=None` | `list[dict[str, Any]]` | `_READ` |
| `count_records` | R | `search_count` | `model`, `domain: list[Any] \| None=None`, `limit: int \| None=None` (`>=1`) | `int` | `_READ` |
| `aggregate_records` | R | `formatted_read_group` | `model`, `domain`, `groupby: list[str] \| None=None`, `aggregates: list[str] \| None=None`, `having: list[Any] \| None=None`, `offset=0`, `limit=20` (1..100), `order: str \| None=None` | `list[dict[str, Any]]` | `_READ` |
| `name_search_records` | R | `name_search` | `model`, `name: str=""`, `domain`, `operator: str="ilike"`, `limit=20` (1..100) | `list[RecordRef]` | `_READ` |
| `create_records` | W | `create` | `model`, `vals_list: list[dict[str, Any]]` (1..100) | `list[int]` | `_CREATE` |
| `update_records` | W | `write` | `model`, `ids: list[int]` (1..100), `vals: dict[str, Any]` | `bool` | `_UPDATE` |
| `delete_records` | W | `unlink` | `model`, `ids: list[int]` (1..100) | `bool` | `_DESTRUCTIVE` |
| `execute_action` | W | method bất kỳ (không reserved/private) | `model`, `method: str`, `ids: list[int] \| None=None` (nếu có 1..100), `params: dict[str, Any] \| None=None` | `Any` | `_DESTRUCTIVE` |

Chi tiết từng tool:

- `list_models`: domain gồm điều kiện loại trừ denylist (`is_model_denied` viết
  thành domain `model not like ...` / `not in ...`) kết hợp `ilike` trên
  `model` hoặc `name` khi có `query`; `total` từ `search_count` cùng domain.
  `ModelInfo {model: str, name: str}`. Không lộ model bị deny.
- `get_model_schema`: trả raw `fields_get`; `allfields` là danh sách tên field
  cần giới hạn (đúng ngữ nghĩa Odoo 19, không phải bool), `None` = tất cả.
- `search_records`: gọi `search_read(domain, fields, offset, limit, order)`;
  `total` từ `search_count(domain)` không limit. `fields=["id"]` là cách lấy ids
  (không có tool `search` riêng).
- `get_records`: gọi `read(fields, load)`; chỉ truyền `load` khi khác `None`
  (mặc định Odoo `_classic_read`).
- `count_records`: gọi `search_count(domain, limit)`; bỏ `limit` khi `None`.
- `aggregate_records`: gọi `formatted_read_group(domain, groupby, aggregates,
  having, offset, limit, order)` đúng signature Odoo 19.
- `name_search_records`: gọi `name_search(name, domain, operator, limit)`.
- `create_records`: gọi `create(vals_list=...)`; trả `list[int]`.
- `update_records`: gọi `write(ids=..., vals=...)`; trả `bool`.
- `delete_records`: gọi `unlink(ids=...)`; trả `bool`.
- `execute_action`: `params` là kwargs truyền cho method Odoo; cấm key `"ids"`
  trong `params` (ids truyền qua tham số riêng); `context` trong `params` được
  `Json2Client.call` xử lý như context Odoo. `ids=None` thì không gửi `ids`.
  Method bị chặn: reserved set + bắt đầu bằng `_`.

Ghi chú mapping: `search` của Odoo không có tool riêng — dùng
`search_records(fields=["id"])`.

### 5.5 Audit

- Audit giữ trong tầng tool (`run_tool_call`), chỉ cho write tools; read tools
  không audit (tránh log nhiều).
- Target: `model:<model>` hoặc `model:<model>:ids=a,b` hoặc
  `model:<model>:<method>` cho `execute_action`; nếu thiếu/sai model thì
  `unknown`.
- Details chỉ chứa metadata: `model`, `ids`, `count`, `fields` (tên field,
  **không log value**), `method`. Không log `vals`/`params`.
- Khi middleware từ chối: ghi audit thất bại nếu tool là write; mọi lần từ chối
  đều log warning (không log giá trị arguments).
- Lỗi từ Odoo: `str(exc)` đã được client redact API key.

### 5.6 Server & runtime

- `AppState(service: OdooService)`.
- `create_server(settings, *, client=None)`:
  - lifespan tạo `Json2Client` (nếu không inject) và `OdooService(active)`.
  - `MCPServer("odoo-mcp", instructions=..., lifespan=lifespan,
    middleware=[ToolPolicyMiddleware(read_only=settings.odoo_mcp_read_only,
    write_tools=CORE_WRITE_TOOL_NAMES)])`.
  - `register_core_tools(mcp, read_only=settings.odoo_mcp_read_only)`.
- Instructions cập nhật: dùng `list_models`/`get_model_schema` để khám phá,
  `search_records`/`get_records` để đọc, hỏi người dùng trước khi ghi; nêu rõ
  read-only mode.

## 6. Kiểm thử

- Xoá test Inventory (`tests/unit/test_inventory_*.py`); viết lại integration
  tests cho core tools (opt-in như cũ: `ODOO_TEST_URL`, `ODOO_TEST_API_KEY`,
  `ODOO_TEST_DATABASE`, skip nếu thiếu; dùng dữ liệu seed hiện có, test có thể
  mutate DB dev).
- Unit test mới:
  - `test_policy.py`: denylist prefix/exact, `res.partner` allowed,
    reserved/private method bị chặn, `check_tool_call` read-only/write/model/
    execute_action, middleware trả `isError` + audit + không gọi handler.
  - `test_core_service.py`: mọi method gọi đúng Odoo method/params; default
    fields/limit; chuẩn hoá `create_records`, `name_search_records`; response
    sai dạng; policy re-check.
  - `test_core_tools.py`: đăng ký đúng 7 read / 4 write theo read-only; schema
    (bounds, mô tả không chứa `ctx:`); annotations + `idempotent_hint`; audit
    write fields/không lộ value; lỗi Odoo/policy -> `ToolError`; gọi tool qua
    MCP `Client` in-memory.
  - Cập nhật `test_server.py`: middleware gắn vào server, read-only ẩn 4 tool
    ghi, instructions.
- Giữ nguyên `test_client.py`, `test_config.py`, `test_safety.py` (trừ khi cần
  chỉnh import).

## 7. Việc builder tự quyết

- Chi tiết message lỗi policy/audit tiếng Anh.
- Cấu trúc file test, fixture, tên helper nội bộ.
- Cách viết domain filter loại trừ denylist trong `list_models` (miễn là kết
  quả và `total` nhất quán, không lộ model bị deny).
- Có thể gom hằng số catalog tool vào một chỗ để middleware và `server.py`
  dùng chung.
