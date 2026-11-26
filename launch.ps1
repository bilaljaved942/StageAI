<#
  Start StageAI and open the browser when the server is ready.
    .\launch.ps1
    .\launch.ps1 -NoBrowser -Port 5175
  Stop with Ctrl+C in this window.
#>
param([switch]$NoBrowser, [int]$Port = 5174)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw 'StageAI is not set up yet. Run .\setup.ps1 first.' }
$argsList = @('scripts\serve.py', '--port', $Port)
if ($NoBrowser) { $argsList += '--no-browser' }
& $py @argsList
