param(
    [string]$Output = "competition-offline-kit.zip",
    [switch]$AllowMissingAssets
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Repo = Split-Path -Parent $Root
$OutPath = Join-Path $Repo $Output
$Stage = Join-Path $env:TEMP ("uniknect-offline-kit-" + [guid]::NewGuid().ToString("N"))
$Assets = Join-Path $Root "offline-assets"

$required = @(
    @{ Name = "MicroPython firmware"; Pattern = "*.hex" },
    @{ Name = "ST-LINK driver"; Pattern = "*stsw-link*.zip" },
    @{ Name = "STM32CubeProgrammer"; Pattern = "*CubeProgrammer*.zip" },
    @{ Name = "CP210x driver"; Pattern = "*CP210*.zip" }
)
$missing = @()
foreach ($item in $required) {
    if (-not (Get-ChildItem -LiteralPath $Assets -File -Filter $item.Pattern -ErrorAction SilentlyContinue)) {
        $missing += $item.Name
    }
}
if ($missing.Count -gt 0 -and -not $AllowMissingAssets) {
    throw "Missing required offline assets: $($missing -join ', '). Use -AllowMissingAssets only for development verification."
}

New-Item -ItemType Directory -Path $Stage | Out-Null
try {
    $KitStage = Join-Path $Stage "competition-offline-kit"
    Copy-Item -LiteralPath $Root -Destination $KitStage -Recurse
    Copy-Item -LiteralPath (Join-Path $Repo "docs") -Destination (Join-Path $KitStage "reference-docs") -Recurse
    Copy-Item -LiteralPath (Join-Path $Repo "modules") -Destination (Join-Path $KitStage "reference-modules") -Recurse
    Copy-Item -LiteralPath (Join-Path $Repo "tools\Thonny-4.1.7.zip") -Destination (Join-Path $KitStage "offline-assets\Thonny-4.1.7.zip")
    $gitDirs = Get-ChildItem -LiteralPath $Stage -Force -Recurse -Directory -Filter ".git" -ErrorAction SilentlyContinue
    foreach ($dir in $gitDirs) { Remove-Item -LiteralPath $dir.FullName -Recurse -Force }
    $cacheDirs = Get-ChildItem -LiteralPath $Stage -Force -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue
    foreach ($dir in $cacheDirs) { Remove-Item -LiteralPath $dir.FullName -Recurse -Force }
    Get-ChildItem -LiteralPath $Stage -Force -Recurse -File -Filter "*.pyc" -ErrorAction SilentlyContinue |
        Remove-Item -Force
    if (Test-Path -LiteralPath $OutPath) { Remove-Item -LiteralPath $OutPath -Force }
    Compress-Archive -LiteralPath (Join-Path $Stage "competition-offline-kit") -DestinationPath $OutPath
    Get-FileHash -LiteralPath $OutPath -Algorithm SHA256 | Format-List
}
finally {
    if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
}
