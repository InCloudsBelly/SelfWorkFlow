[CmdletBinding()]
param(
    [string]$Repository = ".",
    [string]$Branch = "skill-dist",
    [string]$Remote = "origin",
    [int]$KeepReleases = 3,
    [switch]$Prune,
    [switch]$Push
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($KeepReleases -lt 1) {
    throw "KeepReleases must be >= 1."
}

$repoRoot = (Resolve-Path -LiteralPath $Repository).Path
$skillSrc = Join-Path $repoRoot "skills\selfworkflow"
$skillEntry = Join-Path $skillSrc "SKILL.md"
$publicEntry = Join-Path $skillSrc "references\public\WORKFLOW.md"
$releasesSrc = Join-Path $skillSrc "references\public\releases"

if (-not (Test-Path -LiteralPath $skillEntry)) { throw "Missing $skillEntry" }
if (-not (Test-Path -LiteralPath $publicEntry)) { throw "Missing $publicEntry" }
if (-not (Test-Path -LiteralPath $releasesSrc)) { throw "Missing $releasesSrc" }

function Extract-Revision([string]$Text) {
    $m = [regex]::Match($Text, "releases/([0-9a-f]{64})/WORKFLOW\.md")
    if ($m.Success) { return $m.Groups[1].Value }
    return $null
}

$currentSkillText = Get-Content -Raw -Encoding UTF8 -LiteralPath $skillEntry
$currentPublicText = Get-Content -Raw -Encoding UTF8 -LiteralPath $publicEntry
$currentRev = Extract-Revision $currentSkillText
$publicRev = Extract-Revision $currentPublicText

if (-not $currentRev) { throw "Cannot parse bound revision from $skillEntry" }
if ($currentRev -ne $publicRev) {
    throw "Revision mismatch between SKILL.md ($currentRev) and public/WORKFLOW.md ($publicRev)"
}

git -C $repoRoot show-ref --verify --quiet "refs/heads/$Branch"
$hasLocal = ($LASTEXITCODE -eq 0)
git -C $repoRoot show-ref --verify --quiet "refs/remotes/$Remote/$Branch"
$hasRemote = ($LASTEXITCODE -eq 0)
$existingRef = if ($hasLocal) { "refs/heads/$Branch" } elseif ($hasRemote) { "refs/remotes/$Remote/$Branch" } else { $null }

# Collect releases to publish:
# - Always include current bound revision.
# - By default (without -Prune), preserve EVERY release already published on $Branch
#   so in-flight tasks bound to older skill-dist revisions never break.
# - Only when -Prune is explicitly passed, trim to the latest $KeepReleases revisions.
$selected = New-Object System.Collections.Generic.List[string]
$selected.Add($currentRev)

if ($existingRef -and (-not $Prune)) {
    $distCommits = @(git -C $repoRoot log --format="%H" $existingRef 2>$null)
    foreach ($dc in $distCommits) {
        $existingEntries = @(git -C $repoRoot ls-tree --name-only $dc -- "references/public/releases/" 2>$null)
        foreach ($entry in $existingEntries) {
            $name = Split-Path -Leaf $entry
            if ($name -match '^[0-9a-f]{64}$' -and (-not $selected.Contains($name))) {
                $revDir = Join-Path $releasesSrc $name
                if (Test-Path -LiteralPath $revDir) {
                    $selected.Add($name)
                } else {
                    throw "Published revision $name from $Branch commit $dc is missing from $releasesSrc; refusing to drop an in-flight revision without -Prune."
                }
            }
        }
    }
}

$commits = @(git -C $repoRoot log -n 40 --format="%H" -- "skills/selfworkflow/SKILL.md")
foreach ($c in $commits) {
    if ($selected.Count -ge $KeepReleases) { break }
    $blob = (git -C $repoRoot show "${c}:skills/selfworkflow/SKILL.md" 2>$null) -join "`n"
    $rev = Extract-Revision $blob
    if ($rev -and (-not $selected.Contains($rev))) {
        $revDir = Join-Path $releasesSrc $rev
        if (Test-Path -LiteralPath $revDir) {
            $selected.Add($rev)
        }
    }
}

$modeLabel = if ($Prune) { "prune=$KeepReleases" } else { "additive-preserve" }
Write-Output "Selected releases ($($selected.Count), mode=$modeLabel):"
foreach ($r in $selected) { Write-Output "  - $r" }

# Validate selected releases with selfworkflow.documents
$venvPy = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPy)) { $venvPy = "python" }

$revArgs = $selected -join ","
$pyCheck = @"
import pathlib, sys
from selfworkflow.documents import _read_release, _revision, _validate_links
base = pathlib.Path(sys.argv[1])
for rev in sys.argv[2].split(','):
    rel = base / rev
    files = _read_release(rel)
    comp = _revision(files)
    if comp != rev:
        raise SystemExit(f'Revision hash mismatch: expected {rev}, got {comp}')
    _validate_links(files)
    print(f'VERIFIED {rev[:12]} ({len(files)} files)')
"@
$tmpCheck = Join-Path $env:TEMP ("sw-check-" + [guid]::NewGuid().ToString("N") + ".py")
try {
    Set-Content -LiteralPath $tmpCheck -Value $pyCheck -Encoding UTF8
    & $venvPy $tmpCheck $releasesSrc $revArgs
    if ($LASTEXITCODE -ne 0) { throw "Release validation failed with exit code $LASTEXITCODE" }
} finally {
    Remove-Item -LiteralPath $tmpCheck -Force -ErrorAction SilentlyContinue
}

# Prepare temporary worktree for skill-dist branch without touching current working tree or checking out main
$wtDir = Join-Path "C:\Windows\Temp" ("sw-dist-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
if (-not (Test-Path -LiteralPath "C:\Windows\Temp")) {
    $wtDir = Join-Path $env:TEMP ("sw-dist-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
}

try {
    if ($hasLocal) {
        git -C $repoRoot -c core.longpaths=true worktree add --no-checkout $wtDir $Branch | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Failed to add worktree for local branch $Branch" }
    } elseif ($hasRemote) {
        git -C $repoRoot -c core.longpaths=true worktree add --no-checkout -b $Branch $wtDir "$Remote/$Branch" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Failed to add worktree for remote branch $Remote/$Branch" }
    } else {
        git -C $repoRoot -c core.longpaths=true worktree add --detach --no-checkout $wtDir HEAD | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Failed to create temporary worktree" }
        git -C $wtDir symbolic-ref HEAD "refs/heads/$Branch"
        if ($LASTEXITCODE -ne 0) { throw "Failed to point HEAD to orphan branch $Branch" }
    }

    # Clear index without checking out any files from main
    git -C $wtDir read-tree --empty
    if ($LASTEXITCODE -ne 0) { throw "Failed to clear worktree index" }
    Get-ChildItem -LiteralPath $wtDir -Force | Where-Object { $_.Name -ne ".git" } | Remove-Item -Recurse -Force

    # Copy minimal self-contained skill distribution + .gitattributes to preserve exact release bytes
    Copy-Item -LiteralPath $skillEntry -Destination (Join-Path $wtDir "SKILL.md") -Force
    $distGitAttr = "* text=auto eol=lf`n`n# Preserve exact release bytes for revision hash verification.`n/references/public/releases/** -text`n"
    [System.IO.File]::WriteAllText((Join-Path $wtDir ".gitattributes"), $distGitAttr, (New-Object System.Text.UTF8Encoding($false)))
    $wtPublic = Join-Path $wtDir "references\public"
    $wtReleases = Join-Path $wtPublic "releases"
    New-Item -ItemType Directory -Path $wtReleases -Force | Out-Null
    Copy-Item -LiteralPath $publicEntry -Destination (Join-Path $wtPublic "WORKFLOW.md") -Force

    foreach ($rev in $selected) {
        Copy-Item -LiteralPath (Join-Path $releasesSrc $rev) -Destination (Join-Path $wtReleases $rev) -Recurse -Force
    }

    # Assert single SKILL.md and report entry count
    $skillFiles = @(Get-ChildItem -LiteralPath $wtDir -Recurse -Filter "SKILL.md")
    if ($skillFiles.Count -ne 1) {
        throw "Expected exactly 1 SKILL.md in $Branch, found $($skillFiles.Count)"
    }
    $totalEntries = (Get-ChildItem -LiteralPath $wtDir -Recurse | Where-Object { $_.FullName -notmatch "\\\.git(\\|$)" }).Count
    Write-Output "Staged $Branch tree: skillFiles=1, totalEntries=$totalEntries"

    git -C $wtDir add -A
    $diffCached = git -C $wtDir diff --cached --name-only
    if ($diffCached) {
        $shortRevs = ($selected | ForEach-Object { $_.Substring(0, 12) }) -join ", "
        $msg = "Publish selfworkflow skill-dist ($($currentRev.Substring(0,12)); retained: $shortRevs)"
        git -C $wtDir commit -m $msg | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "git commit on $Branch failed" }
        $newCommit = (git -C $wtDir rev-parse --short HEAD).Trim()
        Write-Output "Committed $Branch at $newCommit"
    } else {
        Write-Output "No changes to commit on $Branch"
    }

    if ($Push) {
        git -C $wtDir push $Remote $Branch
        if ($LASTEXITCODE -ne 0) { throw "git push $Remote $Branch failed" }
        Write-Output "Pushed $Remote/$Branch successfully."
    }
} finally {
    if (Test-Path -LiteralPath $wtDir) {
        git -C $repoRoot worktree remove --force $wtDir 2>$null | Out-Null
        Remove-Item -LiteralPath $wtDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
