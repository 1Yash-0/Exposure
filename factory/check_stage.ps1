param(
    [Parameter(Mandatory = $true)][string]$ResultRepo,
    [Parameter(Mandatory = $true)][ValidatePattern('^[0-9a-f]{40}$')][string]$Revision,
    [ValidateRange(1,4)][int]$Stage = 1,
    [ValidateSet('exposure','toy')][string]$Track = 'exposure'
)

$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$runs = (Resolve-Path -LiteralPath (Join-Path $workspace 'df-runs')).Path
$repo = (Resolve-Path -LiteralPath $ResultRepo).Path
$prefix = $runs.TrimEnd('\') + '\'
if (-not $repo.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -or
    (Split-Path -Leaf $repo) -ne 'result') {
    throw 'ResultRepo must be a result directory beneath df-runs.'
}

# Reject junctions and symlinks in the selected run path rather than follow them.
$current = Get-Item -LiteralPath $repo -Force
while ($current.FullName -ne $runs) {
    if (($current.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "Reparse point in result path: $($current.FullName)"
    }
    $current = $current.Parent
    if ($null -eq $current) { throw 'Result path escaped df-runs.' }
}

function Assert-Checkout {
    $top = (& git -C $repo rev-parse --show-toplevel 2>$null)
    if ($LASTEXITCODE -ne 0 -or -not $top -or
        [IO.Path]::GetFullPath($top).TrimEnd('\', '/') -ine $repo.TrimEnd('\', '/')) {
        throw 'ResultRepo is not the Git worktree root.'
    }
    $head = (& git -C $repo rev-parse --verify 'HEAD^{commit}' 2>$null)
    if ($LASTEXITCODE -ne 0 -or $head -cne $Revision) { throw 'HEAD does not match the supplied full SHA.' }
    $dirty = (& git -C $repo status --porcelain --untracked-files=all 2>$null)
    if ($LASTEXITCODE -ne 0 -or $dirty) { throw 'Result checkout is not clean or status failed.' }
}

Assert-Checkout
$checks = Join-Path (Split-Path -Parent $repo) 'checks'
New-Item -ItemType Directory -Force -Path $checks | Out-Null
$log = Join-Path $checks ("stage$Stage-wrapper-{0}.log" -f [guid]::NewGuid().ToString('N'))
$script = @'
set -eu
workspace=$(wslpath -u "$1")
repo=$(wslpath -u "$2")
export PATH="/mnt/c/Program Files/Docker/Docker/resources/bin:$PATH"
cd "$workspace"
exec python3 darkfactory/tools/offline_check.py "$5" "$4" "$3" --repo "$repo"
'@
try {
    & wsl.exe --exec bash -c $script -- $workspace $repo $Revision $Stage $Track 2>&1 | Tee-Object -FilePath $log
    $checkExit = $LASTEXITCODE
    Assert-Checkout
    if ($checkExit -ne 0) { throw "Offline checker failed (exit $checkExit); evidence log: $log" }
    Write-Host "Verified $Revision. Evidence log: $log"
} catch {
    Write-Error "Stage $Stage verification failed. Evidence log: $log. $_"
    exit 1
}
