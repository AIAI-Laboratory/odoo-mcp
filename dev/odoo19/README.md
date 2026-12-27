# Odoo 19 development environment

Docker Compose setup with Odoo 19 + PostgreSQL 16 for developing and testing
`odoo-mcp` against realistic Inventory data (regular products, lots, serials,
services; 2 warehouses; several shelves; incoming/outgoing/internal transfers;
a custom field).

- Compose project: `odoo-mcp-dev`.
- Postgres runs only inside the Docker network and **does not publish a host
  port**; only Odoo exposes `${ODOO_PORT}`.
- Sensitive values (port, user, password, database names) live in
  `dev/odoo19/.env` (not committed). See `dev/odoo19/.env.example`.

## Prepare the environment file

```powershell
Copy-Item dev/odoo19/.env.example dev/odoo19/.env
notepad dev/odoo19/.env
```

Fill in `ODOO_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`,
`ODOO_DB`, then save.

## First-time startup

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File dev/odoo19/bootstrap.ps1
```

The script pulls the images, waits for Postgres to become healthy, initializes
the Odoo database with the `stock` and `product_expiry` modules (no demo data),
then starts Odoo at `http://localhost:<ODOO_PORT>`.

## Seed sample data

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File dev/odoo19/seed.ps1
```

The seed creates the company "Công ty TNHH Thiết bị Văn phòng Minh Phát" with:

- Warehouses `Kho Hà Nội` (`WH`) and `Kho Đà Nẵng` (`DN`), plus shelves
  `Kệ A1`, `Kệ A2`, `Kệ Điện tử`, and `Kệ C1`.
- Serial-tracked products: Dell Latitude 5440 laptop, Dell P2422H monitor,
  TP-Link Archer AX55 router.
- Lot-tracked products: HP 85A ink (with expiration dates), Cat6 network cable.
- Untracked products: A4 paper, ergonomic office chair; an installation
  service; an archived product.
- Custom field `x_warranty_months` on `product.product`.
- Completed incoming receipts, internal transfers, and a completed delivery,
  one `assigned` delivery waiting to be shipped, and one `draft` incoming
  receipt.

Running the seed again on a database that already has data skips it
(`SEED_SKIPPED`). To start over, remove the volumes with `down -v` and run
bootstrap + seed again.

## Generate an Odoo API key

Run the following from the repository root and replace the placeholders with
the values from `dev/odoo19/.env`:

```powershell
docker compose --env-file dev/odoo19/.env -f dev/odoo19/docker-compose.yml exec -T odoo odoo shell -d <ODOO_DB> --no-http --db_host=db --db_user=<POSTGRES_USER> --db_password=<POSTGRES_PASSWORD>
```

Then paste the following into the Odoo shell prompt:

```python
key = env["res.users.apikeys"].with_user(2)._generate("rpc", "odoo-mcp-dev", None)
env.cr.commit()
print(key)
```

Copy the printed key (it is only shown this way; do not commit it) into
`ODOO_API_KEY` for the MCP server. User id `2` is the default admin user.

## Stop / remove the environment

```powershell
docker compose --env-file dev/odoo19/.env -f dev/odoo19/docker-compose.yml down
```

Add `-v` to also delete the Postgres/Odoo data volumes.
