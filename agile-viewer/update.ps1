# update.ps1 - one-command refresh of the FixMyHome agile viewer (Windows PowerShell 5.1 compatible).
#   1. node sync-github.js   (live GitHub Project + merged PRs -> data\github-project.json, data\github-prs.json)
#   2. node build.js         (-> dist\index.html)
# Usage:  powershell -ExecutionPolicy Bypass -File .\update.ps1
#         powershell -ExecutionPolicy Bypass -File .\update.ps1 -SkipSync     (rebuild only, no network)
param(
    [switch]$SkipSync
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

$node = 'node'
if (-not (Get-Command $node -ErrorAction SilentlyContinue)) {
    $fallback = 'C:\Program Files\nodejs\node.exe'
    if (Test-Path $fallback) { $node = $fallback } else { Write-Host 'Node.js was not found.'; exit 1 }
}

if (-not $SkipSync) {
    if (-not (Get-Command 'gh' -ErrorAction SilentlyContinue)) {
        Write-Host 'GitHub CLI (gh) was not found. Install it and run: gh auth login'
        exit 1
    }
    Write-Host '== 1/2 node sync-github.js'
    & $node sync-github.js
    if ($LASTEXITCODE -ne 0) { Write-Host "sync-github.js failed (exit $LASTEXITCODE). The viewer was not rebuilt."; exit $LASTEXITCODE }
} else {
    Write-Host '== 1/2 sync skipped (-SkipSync)'
}

Write-Host '== 2/2 node build.js'
& $node build.js
if ($LASTEXITCODE -ne 0) { Write-Host "build.js failed (exit $LASTEXITCODE)."; exit $LASTEXITCODE }

$dist = Join-Path $here 'dist\index.html'
Write-Host ''
Write-Host "Done. Viewer: $dist"
Write-Host 'This is a local preview. The public page (https://umbra-tech04.github.io/FixMyHome/) is rebuilt by the Agile viewer GitHub workflow every 3 hours, or run it by hand under Actions.'
