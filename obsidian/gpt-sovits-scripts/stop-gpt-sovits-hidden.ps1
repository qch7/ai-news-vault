$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$runtimePython = Join-Path $repoRoot "runtime\pythonw.exe"
$runtimePythonConsole = Join-Path $repoRoot "runtime\python.exe"
$tempRoot = Join-Path $repoRoot "TEMP"
$pidFile = Join-Path $tempRoot "api_v2_hidden.pid"
$statusFile = Join-Path $tempRoot "api_v2_hidden.status.log"

function Write-StopStatus {
  param([string]$Message)

  $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
  Set-Content -LiteralPath $statusFile -Value "[$timestamp] $Message" -Encoding UTF8
}

try {
  if (-not (Test-Path -LiteralPath $tempRoot)) {
    New-Item -ItemType Directory -Path $tempRoot | Out-Null
  }
  if (-not (Test-Path -LiteralPath $pidFile)) {
    Write-StopStatus "No hidden GPT-SoVITS PID file was found."
    exit 0
  }

  $processId = [int](Get-Content -Raw -LiteralPath $pidFile).Trim()
  $process = Get-CimInstance Win32_Process -Filter "ProcessId=$processId"
  if (-not $process) {
    Remove-Item -LiteralPath $pidFile -Force
    Write-StopStatus "GPT-SoVITS was not running. Removed stale PID $processId."
    exit 0
  }

  $validExecutables = @($runtimePython, $runtimePythonConsole)
  $isGPTSoVITS =
    $validExecutables -contains $process.ExecutablePath -and
    $process.CommandLine -like "*api_v2.py*"
  if (-not $isGPTSoVITS) {
    Write-StopStatus "Refused to stop PID $processId because it is not this GPT-SoVITS API process."
    exit 1
  }

  Stop-Process -Id $processId
  Wait-Process -Id $processId -Timeout 15 -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
  Write-StopStatus "Stopped hidden GPT-SoVITS API process PID $processId."
  exit 0
} catch {
  Write-StopStatus "Stop launcher error: $($_.Exception.Message)"
  exit 1
}
