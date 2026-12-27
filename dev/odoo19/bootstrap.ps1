param(
    [string]$EnvFile = (Join-Path $PSScriptRoot ".env"),
    [string]$ProjectName = ""
)
$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $EnvFile)) {
    throw "Missing $EnvFile. Copy .env.example to .env and fill in the values."
}

$cfg = @{}
foreach ($line in Get-Content -LiteralPath $EnvFile -Encoding UTF8) {
    $trimmed = $line.Trim()
    if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
    $idx = $trimmed.IndexOf("=")
    if ($idx -lt 1) { continue }
    $key = $trimmed.Substring(0, $idx).Trim()
    $value = $trimmed.Substring($idx + 1).Trim().Trim('"').Trim("'")
    $cfg[$key] = $value
}
foreach ($required in @("POSTGRES_USER", "POSTGRES_PASSWORD", "ODOO_DB")) {
    if (-not $cfg.ContainsKey($required) -or -not $cfg[$required]) {
        throw "Missing $required in $EnvFile"
    }
}
$odooDb = $cfg["ODOO_DB"]
$port = if ($cfg.ContainsKey("ODOO_PORT") -and $cfg["ODOO_PORT"]) { $cfg["ODOO_PORT"] } else { "8069" }

$compose = @("compose", "--env-file", $EnvFile, "-f", (Join-Path $PSScriptRoot "docker-compose.yml"))
if ($ProjectName) { $compose += @("-p", $ProjectName) }

docker @compose pull
if ($LASTEXITCODE -ne 0) { throw "docker compose pull failed" }

docker @compose up -d db
if ($LASTEXITCODE -ne 0) { throw "db start failed" }

$dbId = (docker @compose ps -q db | Select-Object -First 1).Trim()
$healthy = $false
for ($i = 0; $i -lt 60; $i++) {
    $status = docker inspect --format "{{.State.Health.Status}}" $dbId
    if ($status -eq "healthy") { $healthy = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $healthy) { throw "db did not become healthy" }

docker @compose run --rm odoo odoo -d $odooDb -i stock,product_expiry --without-demo=True --stop-after-init
if ($LASTEXITCODE -ne 0) { throw "odoo init failed" }

docker @compose up -d odoo
if ($LASTEXITCODE -ne 0) { throw "odoo start failed" }

$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        Invoke-RestMethod -Uri "http://localhost:$port/web/version" -TimeoutSec 3 | Out-Null
        $ready = $true
        break
    } catch {
        Start-Sleep -Seconds 2
    }
}
if (-not $ready) { throw "Odoo did not become ready at http://localhost:$port" }

Write-Output "ODOO_DEV_READY http://localhost:$port"
