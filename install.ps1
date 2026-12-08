& {
    $ErrorActionPreference = 'Stop'
    $arch = $env:PROCESSOR_ARCHITEW6432
    if (!$arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
    if ($arch -ne 'AMD64') {
        throw 'Windows x64 required. Use uv tool install git+https://github.com/U2yyy/MoFish.git on other architectures.'
    }

    $release = 'https://github.com/U2yyy/MoFish/releases'
    $asset = 'mofish-windows-x64.zip'
    $version = $env:MOFISH_VERSION
    $url = if (!$version -or $version -eq 'latest') { "$release/latest/download/$asset" }
           else { "$release/download/$version/$asset" }

    $installDir = Join-Path $env:LOCALAPPDATA 'MoFish\bin'
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $zip = Join-Path $tmp $asset
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
        Expand-Archive -LiteralPath $zip -DestinationPath $tmp
        if (Test-Path -LiteralPath $installDir) {
            Remove-Item -LiteralPath $installDir -Recurse -Force
        }
        New-Item -ItemType Directory -Path $installDir -Force | Out-Null
        Get-ChildItem -LiteralPath $tmp -Exclude $asset | Move-Item -Destination $installDir -Force
    } finally {
        Remove-Item -LiteralPath $tmp -Recurse -Force
    }

    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $dirs = @($userPath -split ';' | Where-Object { $_ })
    if ($dirs -notcontains $installDir) {
        [Environment]::SetEnvironmentVariable('Path', (($dirs + $installDir) -join ';'), 'User')
    }
    Write-Host 'MoFish installed. Open a new terminal and run mofish.'
}
