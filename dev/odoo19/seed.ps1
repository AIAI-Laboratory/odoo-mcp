param(
    [string]$EnvFile = (Join-Path $PSScriptRoot ".env"),
    [string]$ProjectName = ""
)
$ErrorActionPreference = "Continue"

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
$shellArgs = @(
    "exec", "-T", "odoo", "odoo", "shell",
    "-d", $odooDb, "--no-http",
    "--db_host=db",
    "--db_user=$($cfg['POSTGRES_USER'])",
    "--db_password=$($cfg['POSTGRES_PASSWORD'])"
)

$oldOutputEncoding = $OutputEncoding
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
try {
    foreach ($script in @("setup_custom_fields.py", "seed.py")) {
        $path = Join-Path $PSScriptRoot $script
        $content = Get-Content -LiteralPath $path -Raw -Encoding UTF8
        $output = $content | docker @compose @shellArgs 2>$null
        if ($LASTEXITCODE -ne 0) { throw "Odoo shell failed for $script" }
        $visible = $output | Where-Object { $_ -notmatch '^\d{4}-\d{2}-\d{2} ' }
        $visible | ForEach-Object { Write-Output $_ }
        if ($script -eq "setup_custom_fields.py" -and -not ($output -match 'CUSTOM_FIELDS_OK')) {
            throw "Custom field setup failed"
        }
        if ($script -eq "seed.py" -and -not ($output -match 'SEED_DONE|SEED_SKIPPED')) {
            throw "Seed failed"
        }
    }
} finally {
    $OutputEncoding = $oldOutputEncoding
}

docker @compose restart odoo 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "odoo restart failed" }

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

Write-Output "SEED_READY"
