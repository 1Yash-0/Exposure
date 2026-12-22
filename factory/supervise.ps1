param(
  [Parameter(Mandatory)][string]$Name,
  [Parameter(Mandatory)][string]$Track,
  [Parameter(Mandatory)][string]$Prefix,
  [int]$From = 1, [int]$To = 4, [int]$StageTimeoutMin = 240, [int]$StallMin = 25
)
# Keeps the machine awake and the stage driver alive. If the driver process dies, it is started again
# with -Resume, which only re-attaches the watch. It never posts, never dispatches a stage twice.
$here = $PSScriptRoot; $root = Join-Path (Split-Path $here -Parent) $Name
New-Item -ItemType Directory -Force $root | Out-Null
$log = Join-Path $root 'driver.log'; $slog = Join-Path $root 'supervisor.log'
function Note($m) { Add-Content $slog "$(Get-Date -Format o) $m" }
try { [Console]::TreatControlCAsInput = $true } catch { }
Add-Type -Namespace W -Name P -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'
function Driver { @(Get-CimInstance Win32_Process -Filter "Name='pwsh.exe'" | Where-Object { $_.CommandLine -match 'run_stages\.ps1' -and $_.CommandLine -match "-Name $Name(\s|$)" }) }
function Finished { (Test-Path $log) -and ((Get-Content $log -Tail 1) -match 'workers stopped$') }
function Launch($stage, $resume) {
  $r = if ($resume) { ' -Resume' } else { '' }
  $cmd = "cmd.exe /c `"pwsh -NoProfile -File `"$here\run_stages.ps1`" -Name $Name -Track $Track -Prefix $Prefix -From $stage -To $To -StageTimeoutMin $StageTimeoutMin -StallMin $StallMin$r >> `"$root\driver.out`" 2>&1`""
  $p = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd; CurrentDirectory = $here }
  Note "launched driver from stage $stage resume=$resume pid=$($p.ProcessId)"
}
Note "supervisor pid $PID"
if (-not (Driver) -and -not (Test-Path $log)) { Launch $From $false; Start-Sleep 20 }
$relaunch = 0
while ($true) {
  [void][W.P]::SetThreadExecutionState([uint32]"0x80000001")   # system required, until this process ends
  if (Finished) { Note 'driver finished'; break }
  if (-not (Driver)) {
    Start-Sleep 5
    if (-not (Driver) -and -not (Finished)) {
      if ($relaunch -ge 6) { Note 'GIVING UP after 6 relaunches'; break }
      $relaunch++; $stage = $From
      $rf = Join-Path $root 'results.jsonl'
      if (Test-Path $rf) { foreach ($l in Get-Content $rf) { $j = $l | ConvertFrom-Json; if ($j.checker -eq 'pass' -and $j.stage -ge $stage) { $stage = $j.stage + 1 } } }
      if ($stage -gt $To) { Note 'all stages recorded as passed'; break }
      Note "driver missing: relaunch $relaunch"; Launch $stage $true; Start-Sleep 20
    }
  }
  Start-Sleep 30
}
