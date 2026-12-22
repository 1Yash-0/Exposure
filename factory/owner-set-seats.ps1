# For the owner to run by hand, in a normal PowerShell window (not from an agent session).
# Points the four BAND seats at the folder of the next run. It changes nothing else and sends no message.
param([string]$Name = 'exposure-final6')
$band = "$env:LOCALAPPDATA\Band\band.exe"
$res = Join-Path (Split-Path $PSScriptRoot -Parent) "$Name\result"
$iso = @()
foreach ($c in 'features.memories=false', 'mcp_servers.zapier.enabled=false', 'mcp_servers.node_repl.enabled=false') {
  $iso += @('--spawn-arg=--config', "--spawn-arg=$c")
}
foreach ($h in 'express-reviewer', 'plan-reviewer', 'architect-reviewer', 'code-reviewer') {
  & $band --as "yash10200105/$h" runtime template set --transport codex-app-server --runtime-model gpt-6-luna --runtime-effort medium --runtime-sandbox danger-full-access --runtime-approval never --spawn-cwd $res --no-spawn-sandbox @iso | Out-Null
  if ($LASTEXITCODE) { "FAILED  $h" } else { "ok      $h" }
}
