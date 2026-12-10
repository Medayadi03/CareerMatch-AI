<#
.SYNOPSIS
    Runs locally the same checks as the GitHub CI (.github/workflows/ci.yml) before a push.

.DESCRIPTION
    Three groups, in the CI order:
      backend   uv sync --locked, ruff check, ruff format --check, mypy app tests scripts, pytest
      frontend  npm ci (with -Clean), npm run lint, npm run build
      compose   docker compose config --quiet
    Every step runs even when an earlier one fails; a summary is printed at the end and the
    exit code is 1 if any step failed (0 otherwise).

    Without uv on the machine, the backend steps fall back to backend\.venv: same tools, but
    the lock file is not verified (uv sync --locked) - install uv to match the CI exactly.

.PARAMETER Only
    Groups to run: backend, frontend, compose (default: all three).

.PARAMETER Clean
    Reinstall the frontend dependencies with npm ci, as the CI does (slower).

.EXAMPLE
    .\scripts\check.ps1
.EXAMPLE
    .\scripts\check.ps1 -Only backend
#>
[CmdletBinding()]
param(
    [ValidateSet('backend', 'frontend', 'compose')]
    [string[]]$Only = @('backend', 'frontend', 'compose'),
    [switch]$Clean
)

$root = Split-Path -Parent $PSScriptRoot
$results = New-Object System.Collections.Generic.List[object]

function Invoke-Step {
    param([string]$Group, [string]$Name, [string]$Directory, [scriptblock]$Command)
    Write-Host ''
    Write-Host "==> [$Group] $Name" -ForegroundColor Cyan
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    Push-Location $Directory
    try {
        $global:LASTEXITCODE = 0
        & $Command
        $ok = ($LASTEXITCODE -eq 0)
    } catch {
        Write-Host $_.Exception.Message -ForegroundColor Red
        $ok = $false
    } finally {
        Pop-Location
    }
    $watch.Stop()
    $results.Add([pscustomobject]@{
        Groupe   = $Group
        Etape    = $Name
        Resultat = $(if ($ok) { 'OK' } else { 'ECHEC' })
        Duree    = '{0:N1} s' -f $watch.Elapsed.TotalSeconds
    })
}

if ($Only -contains 'backend') {
    $backend = Join-Path $root 'backend'
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        Invoke-Step 'backend' 'uv sync --locked' $backend { uv sync --locked }
        $py = { param([string[]]$Arguments) uv run --locked @Arguments }
    } else {
        $venv = Join-Path $backend '.venv\Scripts\python.exe'
        if (-not (Test-Path $venv)) {
            throw "Ni uv ni backend\.venv : installez uv (https://docs.astral.sh/uv/) puis relancez."
        }
        Write-Host 'uv introuvable : outils de backend\.venv, uv.lock non verifie (la CI le verifie).' -ForegroundColor Yellow
        $py = { param([string[]]$Arguments) & $venv -m @Arguments }
    }
    Invoke-Step 'backend' 'ruff check' $backend { & $py @('ruff', 'check', '.') }
    Invoke-Step 'backend' 'ruff format --check' $backend { & $py @('ruff', 'format', '--check', '.') }
    Invoke-Step 'backend' 'mypy app tests scripts' $backend { & $py @('mypy', 'app', 'tests', 'scripts') }
    Invoke-Step 'backend' 'pytest' $backend { & $py @('pytest', '-q') }
}

if ($Only -contains 'frontend') {
    $frontend = Join-Path $root 'frontend'
    if ($Clean -or -not (Test-Path (Join-Path $frontend 'node_modules'))) {
        Invoke-Step 'frontend' 'npm ci' $frontend { npm ci }
    }
    Invoke-Step 'frontend' 'npm run lint' $frontend { npm run lint }
    Invoke-Step 'frontend' 'npm run build' $frontend { npm run build }
}

if ($Only -contains 'compose') {
    # Same placeholder as the CI, only for this process and only when none is set.
    $placeholder = -not $env:POSTGRES_PASSWORD
    if ($placeholder) { $env:POSTGRES_PASSWORD = 'ci-placeholder-not-a-secret' }
    Invoke-Step 'compose' 'docker compose config --quiet' $root { docker compose config --quiet }
    if ($placeholder) { Remove-Item Env:POSTGRES_PASSWORD }
}

Write-Host ''
$results | Format-Table -AutoSize | Out-String | Write-Host
$failed = @($results | Where-Object { $_.Resultat -eq 'ECHEC' })
if ($failed.Count -gt 0) {
    Write-Host "$($failed.Count) etape(s) en echec : corrigez-les avant de pousser." -ForegroundColor Red
    exit 1
}
Write-Host 'Tout est vert : meme verifications que la CI.' -ForegroundColor Green
exit 0
