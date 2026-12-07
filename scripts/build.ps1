param([switch]$SkipFrontend, [switch]$Incremental, [string]$OutputRoot = "dist")
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not [System.IO.Path]::IsPathRooted($OutputRoot)) { $OutputRoot = Join-Path (Get-Location) $OutputRoot }
$OutputRoot = [System.IO.Path]::GetFullPath($OutputRoot)
$env:LOCALVOICE_BUILD_ROOT = $OutputRoot
$TaskPython = Join-Path (Get-Location) '.venv/Scripts/python.exe'
$TaskClean = @('--clean')
if ($Incremental) { $TaskClean = @() }
if (-not (Test-Path $TaskPython)) { throw 'Create .venv using Python 3.12 and install requirements.lock first.' }
function Invoke-Checked([scriptblock]$Command) { & $Command; if ($LASTEXITCODE -ne 0) { throw 'Build command failed' } }
if (-not $SkipFrontend) {
Push-Location frontend
Invoke-Checked { npm.cmd ci }
Invoke-Checked { npm.cmd run build }
Pop-Location
Push-Location extension
Invoke-Checked { npm.cmd ci }
Invoke-Checked { npm.cmd run build }
Pop-Location
}
Invoke-Checked { & $TaskPython -m pytest -q }
Invoke-Checked { & $TaskPython scripts/licenses.py }
Invoke-Checked { & $TaskPython scripts/prepare_phonemizer.py }
Invoke-Checked { & $TaskPython -m PyInstaller --noconfirm @TaskClean --distpath "$OutputRoot" --onedir --name LocalVoice.Host --icon assets/lovox.ico --paths . --collect-binaries onnxruntime --collect-data onnxruntime --exclude-module huggingface_hub --exclude-module sentencepiece --exclude-module tokenizers --exclude-module torch --exclude-module transformers --collect-all soundfile --collect-all imageio_ffmpeg --collect-data tiny_voca_ru --hidden-import tiny_voca_ru.infer --hidden-import tiny_voca_ru.frontend --hidden-import backend.app.engines.russian --hidden-import backend.app.engines.alternative --hidden-import backend.app.windows_identity --hidden-import backend.app.desktop --hidden-import webview.platforms.winforms --hidden-import webview.platforms.edgechromium --collect-data webview --collect-all pythonnet --collect-all clr_loader --hidden-import uvicorn.protocols.websockets.wsproto_impl --collect-all wsproto --hidden-import wave --hidden-import httpx --hidden-import winreg --hidden-import backend.app.main --hidden-import updater.main --add-data 'assets/lovox.ico;assets' --add-data 'brand.json;.' --add-data 'VERSION;.' --add-data 'models.lock.json;.' --add-data 'vendor/kokoro;vendor/kokoro' --add-data 'frontend/dist;frontend/dist' --add-data 'native-host;native-host' --add-data 'scripts/register_host.py;scripts' scripts/entry.py }
$TaskDist = Join-Path $OutputRoot 'LocalVoice.Host'
foreach ($TaskName in @('Backend','Register')) { Copy-Item -LiteralPath (Join-Path $TaskDist 'LocalVoice.Host.exe') -Destination (Join-Path $TaskDist "LocalVoice.$TaskName.exe") -Force }
Copy-Item -LiteralPath (Join-Path $TaskDist 'LocalVoice.Host.exe') -Destination (Join-Path $TaskDist 'Lovox.exe') -Force
Invoke-Checked { & $TaskPython scripts/make_launcher.py }
# Updates replace app/extension only, so new runtime notices must travel inside app too.
New-Item -ItemType Directory -Force "$TaskDist/_internal/licenses" | Out-Null
Copy-Item 'assets/licenses/*' "$TaskDist/_internal/licenses" -Recurse -Force
Copy-Item THIRD_PARTY_NOTICES.md "$TaskDist/_internal" -Force
New-Item -ItemType Directory -Force "$TaskDist/_internal/components/espeak" | Out-Null
Copy-Item 'components/espeak/*' "$TaskDist/_internal/components/espeak" -Force
Get-ChildItem -LiteralPath "$TaskDist/_internal" -Filter 'vcruntime*.dll' | ForEach-Object { Copy-Item -LiteralPath $_.FullName "$TaskDist/_internal/components/espeak" -Force }
Invoke-Checked { & $TaskPython -m PyInstaller --noconfirm --distpath "$OutputRoot" --onedir --name LocalVoice.Updater --icon assets/lovox.ico --paths . --add-data 'assets/lovox.ico;assets' --add-data 'brand.json;.' --add-data 'VERSION;.' updater/main.py }
New-Item -ItemType Directory -Force "$OutputRoot/portable/app","$OutputRoot/portable/extension" | Out-Null
Copy-Item "$TaskDist/*" "$OutputRoot/portable/app" -Recurse -Force
if (Test-Path -LiteralPath "$OutputRoot/portable/app/native-host.json") { Remove-Item -LiteralPath "$OutputRoot/portable/app/native-host.json" }
# Public artifacts fetch this optional third-party executable directly from its distributor.
$TaskAudioBinaries = Join-Path $OutputRoot 'portable/app/_internal/imageio_ffmpeg/binaries'
if (Test-Path -LiteralPath $TaskAudioBinaries) {
    Get-ChildItem -LiteralPath $TaskAudioBinaries -Filter 'ffmpeg*.exe' | ForEach-Object { Remove-Item -LiteralPath $_.FullName }
}
if (Test-Path -LiteralPath "$OutputRoot/portable/app/LocalVoice.Updater.exe") { Remove-Item -LiteralPath "$OutputRoot/portable/app/LocalVoice.Updater.exe" }
New-Item -ItemType Directory -Force "$OutputRoot/portable/updater" | Out-Null
Copy-Item "$OutputRoot/LocalVoice.Updater/*" "$OutputRoot/portable/updater" -Recurse -Force
Copy-Item 'extension/dist/*' "$OutputRoot/portable/extension" -Recurse -Force
Compress-Archive -Path 'extension/dist/*' -DestinationPath "$OutputRoot/LocalVoice-Extension.zip" -Force
Copy-Item "$OutputRoot/LocalVoice-Extension.zip" "$OutputRoot/portable" -Force
Copy-Item 'installer/guide/*' "$OutputRoot/portable" -Force
Invoke-Checked { & $TaskPython scripts/check_icons.py --distribution "$OutputRoot" }
Invoke-Checked { & $TaskPython scripts/smoke_frozen.py }
Copy-Item README.md,README_EN.md,DEVELOPMENT_STATUS.md,NEXT_SESSION.md,CHANGELOG.md,SECURITY.md,THIRD_PARTY_NOTICES.md,LICENSE "$OutputRoot/portable" -Force
New-Item -ItemType Directory -Force "$OutputRoot/portable/docs/screenshots" | Out-Null
Copy-Item 'docs/*.md' "$OutputRoot/portable/docs" -Force
foreach ($TaskImage in @('studio.png')) {
    Copy-Item "docs/screenshots/$TaskImage" "$OutputRoot/portable/docs/screenshots" -Force
}
Copy-Item 'assets/licenses' "$OutputRoot/portable/licenses" -Recurse -Force
Compress-Archive -Path "$OutputRoot/portable/*" -DestinationPath "$OutputRoot/LocalVoice-Portable-x64.zip" -Force
Write-Output 'Portable build complete. Run ISCC.exe installer/LocalVoice.iss to create the installer.'
