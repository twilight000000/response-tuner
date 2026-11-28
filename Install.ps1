param(
    [string]$Python = 'python',
    [string]$DataDirectory,
    [switch]$RuntimeOnly
)
$ErrorActionPreference = 'Stop'
$pluginRoot = [IO.Path]::GetFullPath($PSScriptRoot)
$codexRoot = if ($env:CODEX_HOME) { [IO.Path]::GetFullPath($env:CODEX_HOME) } else { Join-Path ([Environment]::GetFolderPath('UserProfile')) '.codex' }
$configFile = Join-Path $codexRoot 'response-tuner.json'
$utf8 = New-Object System.Text.UTF8Encoding($false)

if (-not $RuntimeOnly -and -not (Get-Command codex -ErrorAction SilentlyContinue)) {
    throw 'Codex CLI was not found. Use -RuntimeOnly to prepare an existing desktop installation.'
}
& $Python -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11 or newer is required"'
if ($LASTEXITCODE -ne 0) { throw 'Python check failed.' }
if (-not $DataDirectory) {
    if ($env:RESPONSE_TUNER_DATA_DIR) {
        $DataDirectory = $env:RESPONSE_TUNER_DATA_DIR
    } elseif (Test-Path -LiteralPath $configFile) {
        $saved = Get-Content -LiteralPath $configFile -Raw | ConvertFrom-Json
        $DataDirectory = $saved.data_directory
        if (-not $DataDirectory) { throw 'Saved response-tuner.json has no data_directory.' }
    } else {
        $selected = & $Python (Join-Path $pluginRoot 'install_location.py')
        if ($LASTEXITCODE -ne 0) { throw 'Automatic data directory selection failed. No installation settings were changed.' }
        $DataDirectory = $selected | ConvertFrom-Json
    }
}
$dataRoot = [IO.Path]::GetFullPath($DataDirectory)
if ($env:RESPONSE_TUNER_DATA_DIR -and [IO.Path]::GetFullPath($env:RESPONSE_TUNER_DATA_DIR) -ne $dataRoot) {
    throw 'RESPONSE_TUNER_DATA_DIR points elsewhere and takes priority at runtime. Clear that override or select the same directory.'
}
if (Test-Path -LiteralPath $configFile) {
    $existing = (Get-Content -LiteralPath $configFile -Raw | ConvertFrom-Json).data_directory
    if ($existing -and [IO.Path]::GetFullPath($existing) -ne $dataRoot -and (Test-Path -LiteralPath (Join-Path $existing 'state.sqlite3'))) {
        throw 'Existing data was found in a different directory. This installer does not migrate or discard data; keep the existing directory or migrate it explicitly.'
    }
}
$runtime = Join-Path $dataRoot 'runtime'
$runtimePython = Join-Path $runtime 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $runtimePython)) {
    & $Python -m venv $runtime
    if ($LASTEXITCODE -ne 0) { throw 'Runtime creation failed.' }
}
& $runtimePython -m pip install --disable-pip-version-check -r (Join-Path $pluginRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. No Codex plugin was registered.' }
& $runtimePython -c 'import mcp'
if ($LASTEXITCODE -ne 0) { throw 'MCP runtime verification failed.' }

# Keep machine-specific paths outside the distributable plugin and its cache.
[void](New-Item -ItemType Directory -Path $codexRoot -Force)
$temporaryConfig = $configFile + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
[IO.File]::WriteAllText($temporaryConfig, (@{ data_directory = $dataRoot } | ConvertTo-Json), $utf8)
Move-Item -LiteralPath $temporaryConfig -Destination $configFile -Force
Write-Output "Runtime ready. Data directory: $dataRoot"
Write-Output "Local installation config: $configFile"
if ($RuntimeOnly) { return }

& codex plugin marketplace add 'https://github.com/twilight000000/response-tuner.git' --json
if ($LASTEXITCODE -ne 0) { throw 'Marketplace registration failed. The prepared runtime can be reused.' }
& codex plugin add 'response-tuner@response-tuner' --json
if ($LASTEXITCODE -ne 0) { throw 'Plugin installation failed. The prepared runtime can be reused.' }
Write-Output 'Installed response-tuner. Restart Codex, then review and trust only its SessionStart and UserPromptSubmit hooks in Settings > Hooks (or CLI /hooks).'
