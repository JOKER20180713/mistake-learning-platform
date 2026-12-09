param([switch]$Restart)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$dataRoot = Join-Path $repoRoot 'data/student-reference'
$config = Get-Content -LiteralPath (Join-Path $dataRoot 'runtime.json') -Raw | ConvertFrom-Json
$cluster = Join-Path $dataRoot 'postgres'
$pgBin = 'C:/Program Files/PostgreSQL/17/bin'
if ($Restart -and (Test-Path -LiteralPath (Join-Path $dataRoot 'backend.pid'))) {
  $backendProcessId = [int](Get-Content -LiteralPath (Join-Path $dataRoot 'backend.pid'))
  $backendProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $backendProcessId"
  $expectedScript = Join-Path $PSScriptRoot 'run.py'
  if ($backendProcess) {
    if (-not $backendProcess.CommandLine.Contains($expectedScript)) { throw '进程与本项目启动脚本不符，拒绝停止' }
    Stop-Process -Id $backendProcessId
    Start-Sleep -Milliseconds 500
  }
}
if (-not (Get-NetTCPConnection -LocalPort $config.pg_port -State Listen -ErrorAction SilentlyContinue)) {
  & (Join-Path $pgBin 'pg_ctl.exe') -D $cluster -l (Join-Path $dataRoot 'postgres-server.log') -o "-p $($config.pg_port) -h 127.0.0.1" -w start
  if ($LASTEXITCODE -ne 0) { throw '迁移数据库启动失败' }
}
if (Get-NetTCPConnection -LocalPort $config.backend_port -State Listen -ErrorAction SilentlyContinue) {
  Write-Output "学生端端口 $($config.backend_port) 已在监听。"
  exit
}
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$runtime = 'reference-input/school-platform/.venv_platform/Scripts/python.exe'
$launchFile = Join-Path $PSScriptRoot 'run.py'
$started = Start-Process -FilePath $runtime -ArgumentList '-X','utf8',('"' + $launchFile + '"') -WorkingDirectory $repoRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $dataRoot 'backend.out.log') -RedirectStandardError (Join-Path $dataRoot 'backend.err.log') -PassThru
$started.Id | Set-Content -LiteralPath (Join-Path $dataRoot 'backend.pid')
for ($attempt = 0; $attempt -lt 30; $attempt++) {
  try {
    $health = Invoke-RestMethod "http://127.0.0.1:$($config.backend_port)/api/health/db" -TimeoutSec 2
    if ($health.ok -and $health.database -eq 'student_demo') {
      Write-Output "学生端就绪：http://127.0.0.1:$($config.backend_port)/student/ （精简演示库，PID $($started.Id)）"
      exit
    }
  } catch {}
  if ($started.HasExited) { throw '学生端启动失败，请检查 data/student-reference/backend.err.log' }
  Start-Sleep -Milliseconds 500
}
throw '学生端未通过精简数据库健康检查，请检查日志'
