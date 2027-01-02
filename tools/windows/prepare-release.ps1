#requires -Version 7.0
# Prepare a local ZIP and release notes. No GitHub credentials or publishing.
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '../..')
try {
    function Get-ReleaseCommit {
        $sha = git rev-parse --verify HEAD
        if ($LASTEXITCODE) { throw 'Cannot identify the release commit.' }
        $changes = git status --porcelain --ignore-submodules=none
        if ($LASTEXITCODE -or $changes) { throw 'Use a clean checkout with matching submodules.' }
        return $sha
    }

    $commit = Get-ReleaseCommit
    & .\build.bat windows-x64-release
    if ($LASTEXITCODE) { throw 'Windows release build failed.' }

    $output = New-Item -ItemType Directory -Force -Path artifacts
    $stage = New-Item -ItemType Directory -Path (Join-Path $output ([guid]::NewGuid().ToString()))
    try {
        $package = Join-Path $stage 'chronicletwo-windows-x64.zip'
        & "$PSScriptRoot/package.ps1" -BuildDirectory port/build/windows-x64-release -Destination $package -SkipTextures
        if ((Get-ReleaseCommit) -ne $commit) { throw 'The checkout changed during the build.' }
        $notes = & .\.kazarov\windows\deps\python\python.exe .github/scripts/publish_windows.py prepare $package $commit
        if ($LASTEXITCODE) { throw 'Windows package verification failed.' }
        $destination = Join-Path $output 'chronicletwo-windows-x64.zip'
        [IO.File]::Move($package, $destination, $true)
        Write-Output "Attach $destination"
        $notes
    } finally {
        if (Test-Path -LiteralPath $package) { Remove-Item -LiteralPath $package -Force }
        Remove-Item -LiteralPath $stage
    }
} finally {
    Pop-Location
}
