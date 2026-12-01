<#
  StageAI setup for Windows (idempotent). Run from the project folder:
    .\setup.ps1          editor + local viewer assets + pinned WorldBuilder source
    .\setup.ps1 -Dev     also test tools and the public demo test fixture
  Everything is installed inside this folder (tools\, .venv\, upstream\).
  It does not change PATH, the execution policy or other system settings.
#>
param([switch]$Dev)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$Root = $PSScriptRoot
$WbCommit = '2852e3b6a833465455d625608c9341cc5747374c'
$WbRepo = 'https://github.com/AdamRolander/WorldBuilder.git'

function Step($m) { Write-Host "==> $m" -ForegroundColor Cyan }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  throw 'Git is required. Install it from https://git-scm.com/download/win and run setup again.'
}

# uv (workspace-local unless already installed)
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) {
  $uv = Join-Path $Root 'tools\uv\uv.exe'
  if (-not (Test-Path $uv)) {
    Step 'Installing uv into tools\uv (no PATH changes)'
    $env:UV_INSTALL_DIR = Join-Path $Root 'tools\uv'
    $env:UV_NO_MODIFY_PATH = '1'
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    if (-not (Test-Path $uv)) { throw 'uv installation failed.' }
  }
}

# Workspace-local Python 3.13 and virtual environment
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Root 'tools\python'
$py = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
  Step 'Creating .venv with Python 3.13'
  & $uv venv .venv --python 3.13
  if ($LASTEXITCODE) { throw 'Could not create the virtual environment.' }
}
Step 'Installing editor dependencies'
$req = if ($Dev) { 'requirements-dev.txt' } else { 'requirements.txt' }
& $uv pip install --python $py -r $req -c constraints.txt
if ($LASTEXITCODE) { throw 'Dependency installation failed.' }
if ($Dev) {
  & $uv pip install --python $py -r requirements-upstream-tests.txt -c constraints.txt
  if ($LASTEXITCODE) { throw 'Upstream test extras failed to install.' }
}

# Pinned upstream WorldBuilder checkout (source only, no weights)
$wb = Join-Path $Root 'upstream\WorldBuilder'
if (-not (Test-Path (Join-Path $wb '.git'))) {
  Step "Cloning WorldBuilder @ $($WbCommit.Substring(0,10))"
  New-Item -ItemType Directory -Force (Join-Path $Root 'upstream') | Out-Null
  git clone --quiet $WbRepo $wb
  if ($LASTEXITCODE) { throw 'git clone failed.' }
}
$head = (git -C $wb rev-parse HEAD).Trim()
if ($head -ne $WbCommit) {
  if (git -C $wb status --porcelain) { Write-Warning 'upstream\WorldBuilder has local changes; not switching commits.' }
  else {
    git -C $wb fetch --quiet origin
    git -C $wb checkout --quiet $WbCommit
    if ($LASTEXITCODE) { throw 'Could not check out the pinned WorldBuilder commit.' }
  }
}

Step 'Vendoring Three.js r160 for offline use'
& $py scripts\fetch_assets.py
Write-Host "==> Downloading ready-made furniture models (Poly Haven, CC0, about 100 MB)"
& $py scripts\fetch_models.py
if ($LASTEXITCODE -ne 0) { Write-Warning "Some models did not download; run scripts\fetch_models.py again later" }
if ($LASTEXITCODE) { throw 'Asset download failed.' }

if ($Dev) {
  Step 'Downloading the public WorldBuilder demo fixture (tests only)'
  & $py scripts\fetch_test_scene.py
  Write-Host 'Browser tests use your installed Chrome or Edge (no browser download).'
}
if (-not (Test-Path (Join-Path $Root '.env'))) { Copy-Item (Join-Path $Root '.env.example') (Join-Path $Root '.env') }
Write-Host ''
Write-Host 'Setup complete. Start StageAI with:  .\launch.ps1   (or double-click launch.cmd)' -ForegroundColor Green
