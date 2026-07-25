param(
  [int]$Port = 9880
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$runtimePython = Join-Path $repoRoot "runtime\pythonw.exe"
$runtimePythonConsole = Join-Path $repoRoot "runtime\python.exe"
$apiScript = Join-Path $repoRoot "api_v2.py"
$configPath = Join-Path $repoRoot "GPT_SoVITS\configs\tts_infer.yaml"
$tempRoot = Join-Path $repoRoot "TEMP"
$pidFile = Join-Path $tempRoot "api_v2_hidden.pid"
$statusFile = Join-Path $tempRoot "api_v2_hidden.status.log"
$stdoutLog = Join-Path $tempRoot "api_v2_hidden.out.log"
$stderrLog = Join-Path $tempRoot "api_v2_hidden.err.log"

function Write-LaunchStatus {
  param([string]$Message)

  $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
  Set-Content -LiteralPath $statusFile -Value "[$timestamp] $Message" -Encoding UTF8
}

try {
  if (-not (Test-Path -LiteralPath $tempRoot)) {
    New-Item -ItemType Directory -Path $tempRoot | Out-Null
  }

  $existingListener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($existingListener) {
    $existingProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$($existingListener.OwningProcess)"
    $validExecutables = @($runtimePython, $runtimePythonConsole)
    $isGPTSoVITS =
      $existingProcess -and
      $validExecutables -contains $existingProcess.ExecutablePath -and
      $existingProcess.CommandLine -like "*api_v2.py*"
    if ($isGPTSoVITS) {
      Set-Content -LiteralPath $pidFile -Value $existingListener.OwningProcess -Encoding ASCII
      Write-LaunchStatus "Already running on port $Port (PID $($existingListener.OwningProcess))."
      exit 0
    }
    Write-LaunchStatus "Port $Port is occupied by another process (PID $($existingListener.OwningProcess)). GPT-SoVITS was not started."
    exit 1
  }

  foreach ($requiredPath in @($runtimePython, $apiScript, $configPath)) {
    if (-not (Test-Path -LiteralPath $requiredPath)) {
      throw "Required file does not exist: $requiredPath"
    }
  }

  $arguments = @(
    "api_v2.py",
    "-a", "127.0.0.1",
    "-p", $Port.ToString(),
    "-c", "GPT_SoVITS/configs/tts_infer.yaml"
  )
  $process = Start-Process `
    -FilePath $runtimePython `
    -ArgumentList $arguments `
    -WorkingDirectory $repoRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdoutLog `
    -RedirectStandardError $stderrLog `
    -PassThru

  Set-Content -LiteralPath $pidFile -Value $process.Id -Encoding ASCII
  Write-LaunchStatus "Starting GPT-SoVITS API on port $Port (PID $($process.Id))."

  $deadline = (Get-Date).AddSeconds(120)
  while ((Get-Date) -lt $deadline) {
    $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
      Select-Object -First 1
    if ($listener) {
      Set-Content -LiteralPath $pidFile -Value $listener.OwningProcess -Encoding ASCII
      Write-LaunchStatus "Ready on http://127.0.0.1:$Port (PID $($listener.OwningProcess))."
      exit 0
    }
    if ($process.HasExited) {
      Write-LaunchStatus "Failed to start. Exit code: $($process.ExitCode). See $stderrLog"
      exit 1
    }
    Start-Sleep -Milliseconds 500
    $process.Refresh()
  }

  Write-LaunchStatus "Startup timed out after 120 seconds. See $stderrLog"
  exit 1
} catch {
  if (-not (Test-Path -LiteralPath $tempRoot)) {
    New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null
  }
  Write-LaunchStatus "Launcher error: $($_.Exception.Message)"
  exit 1
}
