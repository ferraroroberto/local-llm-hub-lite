# Rebuild the benchmark folder from base64 text parts (Windows PowerShell 5.1, nothing to install).
# Every part is checked against manifest.json before anything is written, each rebuilt zip is
# checked again before it is unpacked, and bench\ appears only when all of them passed.
param([string[]] $Skip = @())

$ErrorActionPreference = 'Stop'
$root = $env:REJOIN_ROOT
if (-not $root) { $root = $PSScriptRoot }

function Stop-Rejoin([string] $Message) {
    Write-Host "REJOIN FAILED: $Message"
    exit 1
}

function Get-Hex([byte[]] $Hash) {
    return ([BitConverter]::ToString($Hash) -replace '-', '').ToLower()
}

function Find-Part([string] $Name) {
    foreach ($folder in @((Join-Path $root 'parts'), $root)) {
        $path = Join-Path $folder $Name
        if (Test-Path -LiteralPath $path) { return $path }
    }
}

# The decoded bytes of one part, or $null with the reason in $script:problem.
function Read-Part($Part) {
    $script:problem = $null
    $path = Find-Part $Part.file
    if (-not $path) { $script:problem = "missing part: $($Part.file)"; return }
    try { $bytes = [Convert]::FromBase64String([IO.File]::ReadAllText($path)) }
    catch { $script:problem = "corrupted part: $($Part.file) (not readable as base64 text)"; return }
    if ($bytes.Length -ne $Part.size -or (Get-Hex $sha.ComputeHash($bytes)) -ne $Part.sha256) {
        $script:problem = "corrupted part: $($Part.file) (SHA-256 does not match)"
        return
    }
    return , $bytes
}

$manifestPath = Join-Path $root 'manifest.json'
if (-not (Test-Path -LiteralPath $manifestPath)) { Stop-Rejoin "manifest.json is missing beside rejoin.bat" }
try { $manifest = [IO.File]::ReadAllText($manifestPath) | ConvertFrom-Json }
catch { Stop-Rejoin "manifest.json is damaged; send it again" }
if (-not $manifest.components) { Stop-Rejoin "manifest.json is damaged; send it again" }

$Skip = @($Skip | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
$droppable = @($manifest.components | Where-Object { $_.droppable } | ForEach-Object { $_.name })
foreach ($name in $Skip) {
    if ($droppable -notcontains $name) {
        Stop-Rejoin "cannot skip '$name'; only these can be left out: $($droppable -join ', ')"
    }
}
$wanted = @($manifest.components | Where-Object { $Skip -notcontains $_.name })

$bench = Join-Path $root 'bench'
if (Test-Path -LiteralPath $bench) { Stop-Rejoin "the folder bench is already there; delete or rename it, then run this again" }

$sha = [Security.Cryptography.SHA256]::Create()
$total = 0
foreach ($component in $wanted) { $total += @($component.parts).Count }
Write-Host "Checking $total parts"
$problems = @()
foreach ($component in $wanted) {
    foreach ($part in $component.parts) {
        $null = Read-Part $part
        if ($script:problem) { $problems += $script:problem }
    }
}
if ($problems.Count -gt 0) {
    $problems | ForEach-Object { Write-Host "  $_" }
    Stop-Rejoin "$($problems.Count) of $total parts are missing or corrupted (listed above); send those files again. Nothing was unpacked."
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$work = Join-Path $root '.rejoin'
$staging = Join-Path $root 'bench.partial'
foreach ($old in @($work, $staging)) {
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
}
$null = New-Item -ItemType Directory -Path $work, $staging
foreach ($component in $wanted) {
    Write-Host "Rebuilding $($component.name)"
    $zip = Join-Path $work "$($component.name).zip"
    $out = [IO.File]::Create($zip)
    try {
        foreach ($part in $component.parts) {
            $bytes = Read-Part $part
            if ($script:problem) { Stop-Rejoin $script:problem }
            $out.Write($bytes, 0, $bytes.Length)
        }
    }
    finally { $out.Dispose() }
    $stream = [IO.File]::OpenRead($zip)
    try { $actual = Get-Hex $sha.ComputeHash($stream) } finally { $stream.Dispose() }
    if ($actual -ne $component.sha256) {
        Stop-Rejoin "the rebuilt $($component.name) does not match its SHA-256; manifest.json and the parts are from different builds"
    }
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $staging)
    Remove-Item -LiteralPath $zip
}
[IO.Directory]::Move($staging, $bench)
Remove-Item -LiteralPath $work -Recurse -Force
Write-Host "OK: all $total parts verified. Now run bench\run-bench.bat"
exit 0
