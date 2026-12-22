param(
  [Parameter(Mandatory)][string]$Name,                       # run folder under df-runs, e.g. toy-luna1
  [Parameter(Mandatory)][ValidateSet('exposure','toy')][string]$Track,
  [Parameter(Mandatory)][ValidatePattern('^[A-Z][0-9]{1,4}$')][string]$Prefix,   # stage tag = Prefix + stage number
  [ValidateRange(1,4)][int]$From = 1,
  [ValidateRange(1,4)][int]$To = 4,
  [int]$StageTimeoutMin = 240,
  [int]$StallMin = 25,
  [string]$StarterRoom = '03363a2c-e759-4759-8550-e8e951b4b976',  # a finished codex-app-server practice room (toy-luna10 s2), used only to start a stopped worker; no sandbox VMs
  [switch]$Resume                                                  # re-attach the watcher to stage $From if it was already dispatched
)
# Dark Factory stage driver. Per stage: one fresh BAND room, one dispatch posted as the human,
# passive watching until the Coordinator's HANDOVER, then the official offline checker on that exact SHA.
# The next stage is dispatched only after the checker verifies the previous one. It never posts as a seat.
$ErrorActionPreference = 'Stop'
try { [Console]::TreatControlCAsInput = $true } catch { }   # a stray Ctrl-C on the hidden console must not kill the driver (exposure-final5 died this way)
$here = $PSScriptRoot
$runs = Split-Path $here -Parent
$root = Join-Path $runs $Name; $res = Join-Path $root 'result'
$b = "$env:LOCALAPPDATA\Band\band.exe"
$specDir = Join-Path (Split-Path $runs -Parent) "starfield-buildathon-2026\challenges\$Track\spec"
$coord = 'c6b09283-c074-41ab-ab92-45621d0cfa52'
$browserPy = Join-Path $here 'tools\venv\Scripts\python.exe'
if (-not (Test-Path $browserPy)) { throw "browser Python missing: $browserPy" }
$ids = @('yash10200105/express-reviewer','yash10200105/plan-reviewer','yash10200105/architect-reviewer','yash10200105/code-reviewer')
New-Item -ItemType Directory -Force $root | Out-Null
$dlog = Join-Path $root 'driver.log'; $clog = Join-Path $root 'operator-commands.log'; $results = Join-Path $root 'results.jsonl'
function Say($m) { $l = "$(Get-Date -Format o) $m"; Add-Content $dlog $l; Write-Host $l }
function B { Add-Content $clog "$(Get-Date -Format o) band $($args -join ' ')"; $o = & $b @args 2>&1; $script:bx = $LASTEXITCODE; $o }
function Sess($id) {
  for ($i = 0; $i -lt 4; $i++) {
    $o = & $b --as $id status --json 2>&1
    try { $j = ($o | Where-Object { $_ -is [string] } | Out-String | ConvertFrom-Json); if ($j.data.peer) { return $j.data.peer.host_sessions } } catch { }
    Add-Content $dlog "$(Get-Date -Format o) status retry $id : $((($o | Out-String).Trim() -split "`n")[0])"; Start-Sleep 3
  }
}
function Running($id) { [bool]((& $b list) -match "$([regex]::Escape($id)) .*running=true") }
function StopAll { foreach ($id in $ids) { B --as $id stop | Out-Null } }
function StopOldSandboxes { foreach ($line in (sbx ls 2>$null)) { if ($line -match '^(dfe\d+-[a-z-]+)\s.*running') { sbx stop $Matches[1] 2>&1 | Out-Null; Say "stopped sandbox $($Matches[1])" } } }
function CleanLeftovers {
  # Between stages no seat is active: remove agent test servers (python stage-N/*.py) and audit containers left behind.
  foreach ($x in (Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'python(\.exe)?"?\s+(-\S+\s+)*stage-\d+[\\/][\w.-]+\.py' })) {
    Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue; Say "cleanup: stopped leftover server pid $($x.ProcessId) $($x.CommandLine)" }
  foreach ($c in @(docker ps -a --filter "name=df-audit" --format "{{.Names}}" 2>$null)) { if ($c) { docker rm -f $c 2>&1 | Out-Null; Say "cleanup: removed container $c" } }
}
function Record($h) { Add-Content $results ($h | ConvertTo-Json -Compress) }

try {
  # ---- one-time repo and seat setup
  if (-not (Test-Path $res)) {
    New-Item -ItemType Directory $res | Out-Null
    git -C $res init -q -b main; git -C $res commit -q --allow-empty -m "Start factory run $Name"
    Add-Content "$res\.git\info\exclude" "AGENTS.md`n.audit/"
    Say "seeded $res at $(git -C $res rev-parse HEAD)"
  }
  # A resumed driver only re-attaches the watch: it never touches instructions, templates or the room.
  if (-not $Resume) {
    Copy-Item "$here\mandates-codex\AGENTS.md" "$res\AGENTS.md" -Force
    # Seat templates (transport, model, effort, working folder) are set once by the owner in BAND, not by this script.
    # The binding check before each dispatch verifies them. Personal MCP servers stay out of the run (project-level Codex config).
    New-Item -ItemType Directory -Force "$res\.codex" | Out-Null
    Set-Content "$res\.codex\config.toml" "[mcp_servers.zapier]`nenabled = false`n`n[mcp_servers.node_repl]`nenabled = false`n" -NoNewline -Encoding utf8
    if (-not (Select-String -Path "$res\.git\info\exclude" -Pattern '^\.codex/' -Quiet)) { Add-Content "$res\.git\info\exclude" ".codex/" }
    Say "instructions copied; seats expected on codex-app-server gpt-6-luna medium in $res"
  }

  for ($n = $From; $n -le $To; $n++) {
    $tag = "$Prefix$n"; $op = Join-Path $root "ops\s$n"; New-Item -ItemType Directory -Force $op | Out-Null
    Say "=== stage $n tag $tag"
    $adopt = $false
    if (Test-Path "$op\room.txt") {
      if (-not ($Resume -and $n -eq $From -and (Test-Path "$op\dispatched.txt"))) { throw "stage $n already started in this run (ops\s$n\room.txt exists); refusing to dispatch twice" }
      $adopt = $true; $room = (Get-Content "$op\room.txt").Trim(); $t0 = [datetime](Get-Content "$op\dispatched.txt").Trim(); Say "resuming the watch of already-dispatched stage $n in room $room"
    }
    if (-not $adopt -and (git -C $res status --porcelain)) { throw "result tree not clean before stage $n" }
    $verified = @{}
    if (Test-Path $results) { foreach ($rec in (Get-Content $results | ForEach-Object { $_ | ConvertFrom-Json })) { if ($rec.checker -eq 'pass') { $verified[[int]$rec.stage] = $rec.sha } } }
    for ($k = 1; $k -lt $n; $k++) {
      if (-not $verified[$k]) { throw "stage $k has no verified checker pass in results.jsonl" }
      git -C $res merge-base --is-ancestor $verified[$k] HEAD; if ($LASTEXITCODE) { throw "verified stage-$k SHA is not in HEAD's history" }
    }
    if (-not $adopt) {
    Copy-Item "$here\mandates-codex\AGENTS.md" "$res\AGENTS.md" -Force   # same text all run long; git-excluded
    # ---- earlier requirement texts (operator commit, only before stage 2+)
    if ($n -gt 1) {
      if (-not (Test-Path "$res\stage-$($n-1)")) { throw "stage-$($n-1) missing" }
      New-Item -ItemType Directory -Force "$res\spec" | Out-Null
      for ($k = 1; $k -lt $n; $k++) { Copy-Item "$specDir\stage-$k.md" "$res\spec\stage-$k.md" -Force }
      git -C $res add spec | Out-Null
      if (git -C $res status --porcelain) { git -C $res commit -q -m "Add requirement texts for stages 1-$($n-1) before the stage-$n build"; Say "spec commit $(git -C $res rev-parse --short HEAD)" }
    }
    # ---- dispatch text
    $head = "$tag Stage $n build. Coordinator, assign the work immediately. Build the complete service defined below under stage-$n with its own Dockerfile, RUN.md and original black-box tests. "
    if ($n -gt 1) { $head += "stage-$n starts as a copy of stage-$($n-1); stage-$($n-1) stays unchanged. Earlier requirement texts referenced below are in the repo under spec/. " }
    $head += "Each seat follows its standing instructions and AGENTS.md at the repository root. Python 3.12 standard library only. The runtime must work offline. Do not access external products, hidden tests or other rooms, and never read, copy or edit the organizers' test suites: build to the specification, not the tests. No human input. On a true blocker, report exact evidence.`n`n"
    $head += "Spec file for this stage (the same text as below; append it to hand-offs as AGENTS.md says): $specDir\stage-$n.md`n"
    $head += "Tools on this host: browser Python with Playwright and Chromium (offline): $browserPy`n"
    $head += "Sample-check command (runs the shipped sample checks on a clean commit; it reports one line per stage, only the stage-$n line counts): pwsh -NoProfile -File `"$here\check_stage.ps1`" -ResultRepo `"$res`" -Revision <full SHA> -Stage $n -Track $Track`n"
    $head += "Code-quality command (exit code 0 and 'RESULT: 0 findings' when clean): `"$browserPy`" `"$here\tools\quality_check.py`" stage-$n`n"
    if ($Track -eq 'exposure') { $head += "Evaluation command (plays short sample quarters of this stage with the organizers' stage-$n simulator; 0 = the specification's starting policy, higher is better, BROKEN = a violation: a rule broken, a late answer or a mismatch. Reference configuration: the specification's starting policy, selected with the environment variable POLICY=baseline; the default is your improved policy. Run the reference instance on a second port): `"$browserPy`" `"$here\tools\quarter_score.py`" --stage $n --service http://127.0.0.1:<port> --baseline http://127.0.0.1:<baseline port> --seeds <three or more numbers of your choice> [--size default for a full-size quarter, about 6 minutes; the small default takes about a minute per seed; both instances play at the same time]$(if ($n -ge 3) { ' [--profile <one published profile>; without it the seeds rotate through all of them]' })`n"
      $sim = Join-Path (Split-Path $specDir -Parent) "test\world_$n.py"
      $head += "What this track needs: the shipped samples cover only a small part of the graded requirements, so implement and verify the complete specification. The loss that section 11 of stage 1 defines, over whole simulated quarters, is a main measure of the result: the starting policy counts as zero, so do better than it while keeping every rule. The graders play fresh quarters of 90 to 180 days$(if ($n -ge 3) { ' of several published profiles' }); a quarter with a broken rule, a wrong report or an answer later than 1 second counts as zero. The organizers' simulator for this stage may be read and used for experiments: $sim (with the earlier stages' files it imports; never a later stage's). The approach is entirely the band's choice.`n" }
    New-Item -ItemType Directory -Force "$res\.factory" | Out-Null
    Set-Content "$res\.factory\tools.txt" (($head -split "`n" | Where-Object { $_ -match '^(Spec file|Tools on this host|Sample-check command|Evaluation command|Code-quality command|What this track needs)' }) -join "`r`n") -Encoding utf8
    $head += "`n"
    if (-not (Select-String -Path "$res\.git\info\exclude" -Pattern '^\.factory/' -Quiet)) { Add-Content "$res\.git\info\exclude" ".factory/" }
    New-Item -ItemType Directory -Force "$res\.factory" | Out-Null
    Set-Content "$res\.factory\current-spec.txt" "$specDir\stage-$n.md" -NoNewline -Encoding utf8
    $dfile = Join-Path $op 'dispatch.txt'
    Set-Content $dfile ($head + (Get-Content "$specDir\stage-$n.md" -Raw)) -NoNewline -Encoding utf8
    # ---- fresh room, only its sessions live
    foreach ($id in $ids) {
      if (-not (Running $id)) {
        $s = Sess $id | Where-Object room -eq $StarterRoom | Select-Object -First 1
        if (-not $s) { throw "no starter session for $id" }
        B --as $id restart --host-session $s.id | Out-Null
      }
    }
    Start-Sleep 8
    $out = (B --as $ids[0] chat new --with $ids[1] --with $ids[2] --with $ids[3]) -join ' '
    if ($bx) { throw "room creation failed (exit $bx): $out" }
    $room = [regex]::Match($out, '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}').Value
    if (-not $room) { throw "room creation failed: $out" }
    Set-Content "$op\room.txt" $room -NoNewline
    $human = [regex]::Match(((& $b whoami) -join ' '), '[0-9a-f]{8}-[0-9a-f-]{27}').Value
    B --as $ids[0] chat add $room $human | Out-Null; if ($bx) { throw 'add human failed' }
    Say "room $room"
    $t = 0; do { Start-Sleep 5; $t += 5; $miss = @($ids | Where-Object { @(Sess $_ | Where-Object room -eq $room).Count -ne 1 }) } until (-not $miss -or $t -ge 120)
    if ($miss) { throw "no room session for $miss" }
    foreach ($id in $ids) { foreach ($m in @(& $b --as $id inbox --json | ConvertFrom-Json)) { if ($m.chat_id -and $m.chat_id -ne $room) { B --as $id ack $m.message_id | Out-Null; Say "acked stale $($m.message_id) for $id" } } }
    StopAll; Start-Sleep 5; CleanLeftovers
    foreach ($id in $ids) { $s = @(Sess $id | Where-Object room -eq $room)[0]; for ($try = 1; $try -le 3; $try++) { $o = B --as $id restart --host-session $s.id; if (-not $bx) { break }; Say "restart $id attempt $try failed: $((($o | Out-String).Trim() -split "`n")[0])"; Start-Sleep 5 }; if ($bx) { throw "restart $id" } }
    $t = 0; do { Start-Sleep 5; $t += 5; $st = foreach ($id in $ids) { $ss = @(Sess $id); "$(@($ss | Where-Object room -eq $room)[0].presence)/$(@($ss | Where-Object { $_.room -ne $room -and $_.presence -eq 'live' }).Count)" } } until ((@($st | Where-Object { $_ -ne 'live/0' }).Count -eq 0) -or $t -ge 150)
    if (@($st | Where-Object { $_ -ne 'live/0' }).Count) { throw "sessions not ready: $($st -join ' ')" }
    foreach ($id in $ids) {
      $j = @(Sess $id | Where-Object room -eq $room)[0].runtime | ConvertTo-Json -Depth 6 -Compress
      if ($j -notmatch '"transport":"codex-app-server"' -or $j -notmatch 'features\.memories=false' -or $j.Replace('\\','\') -notmatch [regex]::Escape($res)) { throw "wrong binding for $id" }
      if (@(& $b --as $id inbox --json | ConvertFrom-Json).Count) { throw "$id has queued messages" }
    }
    StopOldSandboxes
    Say "bindings verified, only $room live"
    # ---- the one dispatch
    python -B "$here\dispatch_send.py" $room $dfile $coord $clog
    if ($LASTEXITCODE) { throw 'dispatch failed' }
    $t0 = Get-Date; Set-Content "$op\dispatched.txt" ($t0.ToString('o')); Say "dispatched $tag"
    }
    # ---- watch passively
    $sha = $null; $fail = $null; $lastSig = ''; $lastChange = Get-Date; $lines = @(); $lastBeat = Get-Date
    while (-not $sha -and -not $fail) {
      Start-Sleep 20
      $lines = @(& $b room messages $room 2>$null | ForEach-Object { "$_" })
      $lastEvent = ($lines | Where-Object { $_ -match '^\d{4}-\d\d-\d\dT[\d:.]+Z ' } | Select-Object -Last 1)
      $lastEventTs = if ($lastEvent) { $lastEvent.Substring(0, $lastEvent.IndexOf(' ')) } else { 'none' }
      $tree = (@(git -C $res status --porcelain --untracked-files=all) -join ';')
      $sig = "$lastEventTs|$(git -C $res rev-parse HEAD)|$tree"
      if ($sig -ne $lastSig) { $lastSig = $sig; $lastChange = Get-Date }
      $idle = [math]::Round(((Get-Date) - $lastChange).TotalMinutes, 1)
      if (((Get-Date) - $lastBeat).TotalMinutes -ge 5) { $lastBeat = Get-Date; Say "watch ${tag}: last room event $lastEventTs, HEAD $(git -C $res rev-parse --short HEAD), idle $idle min" }
      $texts = @(& $b room messages $room --type text 2>$null | ForEach-Object { "$_" })
      foreach ($l in @($texts + @($lines | Where-Object { $_ -match '\[attention\]' }))) {
        if ($l -match '\[attention\]') { $fail = "a seat asked the human: $($l.Substring(0,[Math]::Min(200,$l.Length)))" }
        if ($l -match ('\[text\] Express Reviewer \(Agent\):.*\[' + $tag + ' HANDOVER\].*?\b([0-9a-f]{40})\b')) { $sha = $Matches[1] }
        elseif ($l -match ('\[text\] Express Reviewer \(Agent\):.*\[' + $tag + ' BLOCKED\]')) { $fail = "coordinator final BLOCKED: $($l.Substring(0,[Math]::Min(300,$l.Length)))" }
      }
      if (((Get-Date) - $lastChange).TotalMinutes -ge $StallMin) { $fail = "no room or repository activity for $StallMin minutes" }
      if (((Get-Date) - $t0).TotalMinutes -ge $StageTimeoutMin) { $fail = "stage timeout $StageTimeoutMin minutes" }
    }
    $mins = [math]::Round(((Get-Date) - $t0).TotalMinutes, 1)
    & $b room messages $room --json 2>&1 | Set-Content "$op\room-messages.json" -Encoding utf8
    if (-not $fail -and -not ($texts | Where-Object { $_ -match ('\[text\] Code Reviewer \(Agent\):.*\[' + $tag + ' PASS\].*' + $sha) })) { $fail = "HANDOVER $sha has no matching Auditor PASS" }
    if (-not $fail) { for ($k = 1; $k -lt $n; $k++) { if ((git -C $res rev-parse "${sha}:stage-$k") -ne (git -C $res rev-parse "$($verified[$k]):stage-$k")) { $fail = "stage-$k changed after it was verified" } } }
    if ($fail) { Record @{ stage = $n; tag = $tag; room = $room; result = 'factory-fail'; reason = $fail; minutes = $mins }; throw $fail }
    Say "HANDOVER $sha after $mins min"
    $t = 0; while (((git -C $res rev-parse HEAD) -ne $sha -or (git -C $res status --porcelain)) -and $t -lt 60) { Start-Sleep 5; $t += 5 }
    if ((git -C $res rev-parse HEAD) -ne $sha) { throw "HEAD $(git -C $res rev-parse HEAD) is not the HANDOVER SHA $sha" }
    if (git -C $res status --porcelain) { throw 'tree not clean at HANDOVER' }
    # ---- official offline checker on the exact SHA
    $chk = & pwsh -NoProfile -File "$here\check_stage.ps1" -ResultRepo $res -Revision $sha -Stage $n -Track $Track 2>&1
    $ok = ($LASTEXITCODE -eq 0) -and (($chk -join "`n") -match "Verified $Track stage $n at $sha")
    $summary = (($chk | Select-String -Pattern 'highest contiguous|claimed stage|stage \d: |Verified|harness could not' | ForEach-Object { $_.Line.Trim() }) -join ' | ')
    Record @{ stage = $n; tag = $tag; room = $room; sha = $sha; minutes = $mins; checker = $(if ($ok) { 'pass' } else { 'fail' }); summary = $summary }
    Say "checker stage ${n}: $(if ($ok) { 'PASS' } else { 'FAIL' }) :: $summary"
    if (-not $ok) { throw "official checker failed for stage $n" }
  }
  Say 'all requested stages verified'
} catch {
  Say "STOPPED: $_"
} finally {
  StopAll
  Start-Sleep 3; CleanLeftovers
  Say 'workers stopped'
}
