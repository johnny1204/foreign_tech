param(
    [string]$WslDistro = "Ubuntu",
    [string]$WslProjectRoot = "/home/keita/projects/foreign_contents",
    [string]$WindowsFlutterProject = "C:\work\flutter_player_clean",
    [string]$WindowsDistRoot = "C:\work\foreign_contents\dist",
    [switch]$SkipPubGet,
    [switch]$SkipBuild,
    [switch]$SkipApkCopy
)

$ErrorActionPreference = "Stop"

function Copy-TreeIfExists {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination
    )

    if (-not (Test-Path -LiteralPath $Source)) {
        Write-Host "Skip: $Source not found"
        return
    }

    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    robocopy $Source $Destination /E | Out-Null
    $exitCode = $LASTEXITCODE
    if ($exitCode -ge 8) {
        throw "robocopy failed for $Source -> $Destination (exit code $exitCode)"
    }
}

$wslFlutterRoot = "\\wsl$\$WslDistro" + ($WslProjectRoot -replace "/", "\") + "\flutter_player"
$wslLib = Join-Path $wslFlutterRoot "lib"
$wslAssets = Join-Path $wslFlutterRoot "assets"
$wslPubspec = Join-Path $wslFlutterRoot "pubspec.yaml"

$winLib = Join-Path $WindowsFlutterProject "lib"
$winAssets = Join-Path $WindowsFlutterProject "assets"
$winPubspec = Join-Path $WindowsFlutterProject "pubspec.yaml"
$releaseApk = Join-Path $WindowsFlutterProject "build\app\outputs\flutter-apk\app-release.apk"
$distApk = Join-Path $WindowsDistRoot "flutter-player.apk"

if (-not (Test-Path -LiteralPath $WindowsFlutterProject)) {
    throw "Windows Flutter project not found: $WindowsFlutterProject"
}

if (-not (Test-Path -LiteralPath $wslFlutterRoot)) {
    throw "WSL flutter_player root not found: $wslFlutterRoot"
}

Write-Host "Sync lib/"
Copy-TreeIfExists -Source $wslLib -Destination $winLib

Write-Host "Sync assets/"
Copy-TreeIfExists -Source $wslAssets -Destination $winAssets

Write-Host "Copy pubspec.yaml"
Copy-Item -LiteralPath $wslPubspec -Destination $winPubspec -Force

Push-Location $WindowsFlutterProject
try {
    if (-not $SkipPubGet) {
        Write-Host "Run flutter pub get"
        flutter pub get
    }

    if (-not $SkipBuild) {
        Write-Host "Run flutter build apk --release"
        flutter build apk --release
    }
}
finally {
    Pop-Location
}

if (-not $SkipApkCopy) {
    if (-not (Test-Path -LiteralPath $releaseApk)) {
        throw "Release APK not found: $releaseApk"
    }

    New-Item -ItemType Directory -Force -Path $WindowsDistRoot | Out-Null
    Copy-Item -LiteralPath $releaseApk -Destination $distApk -Force
    Write-Host "APK copied to $distApk"
}

Write-Host ""
Write-Host "Done."
Write-Host "Windows Flutter project: $WindowsFlutterProject"
Write-Host "Distribution folder: $WindowsDistRoot"
Write-Host "APK: $distApk"
