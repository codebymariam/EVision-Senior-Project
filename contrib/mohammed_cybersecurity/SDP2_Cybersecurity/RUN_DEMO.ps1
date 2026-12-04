<#
.SYNOPSIS
Build a private local Python environment and run the verified HTTPS security demo.
.EXAMPLE
.\RUN_DEMO.ps1
.EXAMPLE
.\RUN_DEMO.ps1 -Python 'C:\Python312\python.exe'
#>
[CmdletBinding()]
param(
    [string]$Python,
    [string]$EnvironmentDirectory,
    [string]$RuntimeDirectory,
    [ValidateRange(1024, 65535)][int]$Port = 8443
)
$ErrorActionPreference = 'Stop'
$packageRoot = $PSScriptRoot
if (-not $EnvironmentDirectory) { $EnvironmentDirectory = Join-Path $packageRoot '.venv' }
if (-not $RuntimeDirectory) { $RuntimeDirectory = Join-Path $packageRoot 'runtime' }
$EnvironmentDirectory = [IO.Path]::GetFullPath($EnvironmentDirectory)
$RuntimeDirectory = [IO.Path]::GetFullPath($RuntimeDirectory)

function Run-PythonStep([string]$Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Python step failed (exit $LASTEXITCODE). Review the output above." }
}

if (-not $Python) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $Python = & py -3 -c 'import sys; print(sys.executable)'
        if ($LASTEXITCODE -ne 0) { throw 'Could not find Python through the Python launcher.' }
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        $Python = & python -c 'import sys; print(sys.executable)'
        if ($LASTEXITCODE -ne 0) { throw 'Could not start Python. Supply -Python with your Python executable.' }
    } else { throw 'Install Python 3.12, or supply -Python with the full path to your Python executable.' }
}
$Python = (Get-Command $Python -ErrorAction Stop).Source
Run-PythonStep $Python @('-c', 'import sys; assert sys.version_info >= (3, 12), "Use Python 3.12 or later"')

$venvPython = Join-Path $EnvironmentDirectory 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host 'Creating an isolated Python environment...'
    Run-PythonStep $Python @('-m', 'venv', $EnvironmentDirectory)
}
$requirementsPath = Join-Path $packageRoot 'requirements.txt'
$requirementsHash = (Get-FileHash -LiteralPath $requirementsPath -Algorithm SHA256).Hash
$installMarker = Join-Path $EnvironmentDirectory 'evguard-requirements.sha256'
if (-not (Test-Path -LiteralPath $installMarker) -or
    (Get-Content -LiteralPath $installMarker -Raw).Trim() -ne $requirementsHash) {
    Write-Host 'Installing the pinned project dependencies into this environment...'
    Run-PythonStep $venvPython @('-m', 'pip', 'install', '-r', $requirementsPath)
    Set-Content -LiteralPath $installMarker -Value $requirementsHash -Encoding ascii
}

if (-not (Test-Path -LiteralPath (Join-Path $RuntimeDirectory 'config.json'))) {
    Run-PythonStep $venvPython @((Join-Path $packageRoot 'scripts\setup_demo.py'), '--runtime', $RuntimeDirectory)
}
$modelPath = Join-Path $packageRoot 'results\model\isolation_forest.joblib'
if (-not (Test-Path -LiteralPath $modelPath)) {
    Write-Host 'Fitting the detector and producing the controlled experiment results...'
    Run-PythonStep $venvPython @((Join-Path $packageRoot 'scripts\run_experiments.py'))
}

# The child is hidden; its stdout/stderr contain no configuration values or tokens.
$serverOutput = Join-Path $RuntimeDirectory 'server.log'
$serverError = Join-Path $RuntimeDirectory 'server-error.log'
$demoOutput = Join-Path $RuntimeDirectory 'demo-results.jsonl'
$serverProcess = $null
try {
    $servePath = Join-Path $packageRoot 'scripts\serve.py'
    # Start-Process joins its argument list. Quote the already resolved filesystem
    # arguments for the Windows process parser, without invoking another shell.
    $serverArgs = @(('"' + $servePath + '"'), '--runtime', ('"' + $RuntimeDirectory + '"'),
                    '--port', [string]$Port, '--model', ('"' + $modelPath + '"'))
    Write-Host 'Starting the local HTTPS service and loading the fitted detector...'
    $serverProcess = Start-Process -FilePath $venvPython -ArgumentList $serverArgs -PassThru -WindowStyle Hidden `
        -WorkingDirectory $packageRoot -RedirectStandardOutput $serverOutput -RedirectStandardError $serverError
    $probe = @'
import ssl, sys, time, urllib.request, urllib.error
ctx = ssl.create_default_context(cafile=sys.argv[1])
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
deadline = time.monotonic() + 90
while time.monotonic() < deadline:
    try:
        with opener.open(sys.argv[2] + '/health', timeout=1) as response:
            if response.status == 200: sys.exit(0)
    except (OSError, urllib.error.URLError): time.sleep(0.2)
raise SystemExit('HTTPS service did not become ready; see server-error.log.')
'@
    Run-PythonStep $venvPython @('-c', $probe, (Join-Path $RuntimeDirectory 'localhost.crt'), "https://127.0.0.1:$Port")
    $serverProcess.Refresh()
    if ($serverProcess.HasExited) { throw 'The demo service exited unexpectedly. See server-error.log.' }
    Write-Host 'Running legitimate telemetry, retry, tampering, signed-invalid-data and recovery scenarios...'
    & $venvPython (Join-Path $packageRoot 'scripts\send_demo.py') --runtime $RuntimeDirectory --url "https://127.0.0.1:$Port" |
        Tee-Object -FilePath $demoOutput
    if ($LASTEXITCODE -ne 0) { throw 'The demo client failed. See the local server logs.' }
    Write-Host "Demo complete. Read the accepted/quarantined decisions at: $demoOutput"
    Write-Host "Service logs: $serverOutput"
} finally {
    if ($null -ne $serverProcess) {
        $serverProcess.Refresh()
        if (-not $serverProcess.HasExited) {
            # A Windows venv Python redirector can own the actual interpreter as a
            # child. Stop only this launched server's process tree, including it.
            & (Join-Path $env:SystemRoot 'System32\taskkill.exe') /PID $serverProcess.Id /T /F | Out-Null
        }
    }
}
