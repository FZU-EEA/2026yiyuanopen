# Build Jinjing/Weitou-bay vector mbtiles via planetiler.
#
# Inputs (must be co-located in this folder):
#   - planetiler.jar  (downloaded from github.com/onthegomap/planetiler)
#   - fujian-latest.osm.pbf  (Geofabrik fujian extract)
#   - JDK 21+ on PATH or under env $env:JAVA_HOME21
#
# Output:
#   - E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\jinjing.mbtiles
#
# bbox mirrors Android XRHUD tools/download_tiles.py: N24.56 S24.44 W118.58 E118.70.
$ErrorActionPreference = "Stop"
$toolDir = $PSScriptRoot
$jar = Join-Path $toolDir "planetiler.jar"
$pbf = Join-Path $toolDir "fujian-latest.osm.pbf"
$out = "E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\jinjing.mbtiles"

if (-not (Test-Path $jar)) { throw "missing $jar" }
if (-not (Test-Path $pbf)) { throw "missing $pbf" }

# Pick java 21 if available; otherwise rely on PATH java
$java = "java"
if ($env:JAVA_HOME21) { $java = Join-Path $env:JAVA_HOME21 "bin\java.exe" }
$ver = & $java --version 2>&1 | Out-String
Write-Output "java: $ver"

# Remove any stale output so planetiler does not refuse to overwrite
if (Test-Path $out) { Remove-Item $out -Force }

# bbox: west,south,east,north
$bbox = "118.58,24.44,118.70,24.56"

$schema = Join-Path $toolDir "jinjing_schema.yml"
if (-not (Test-Path $schema)) { throw "missing $schema" }

# Use planetiler's `generate-custom` sub-command with our OSM-only YAML schema.
# This skips the OpenMapTiles profile's ~1.4GB external archives (water_polygons,
# natural_earth, lake_centerlines) which are throttled to <100KB/s from CN.
$cmd = @($java,
    "-Xmx4g",
    "-jar", $jar,
    "generate-custom",
    "--schema=$schema",
    "--osm-path=$pbf",
    "--output=$out",
    "--bounds=$bbox",
    "--maxzoom=15",
    "--minzoom=10",
    "--threads=8",
    "--force"
)
Write-Output ("running: " + ($cmd -join " "))

& $cmd[0] $cmd[1..($cmd.Length-1)]
if ($LASTEXITCODE -ne 0) { throw "planetiler exited $LASTEXITCODE" }

$sz = (Get-Item $out).Length
Write-Output "OK: $out ($sz bytes)"
