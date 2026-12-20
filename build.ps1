param([string]$Python = "python")
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$build = Join-Path $env:TEMP 'guanlan-build-1216'
$pack = Join-Path $build 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pack)) {
    & $Python -m venv $build
    & $pack -m pip install -r requirements.txt pyinstaller
}
& $pack -m PyInstaller --noconfirm --windowed --onefile --name "观澜投研" --icon "$PSScriptRoot\static\app.ico" --workpath "$build\work" --specpath "$build" --distpath "$PSScriptRoot\观澜投研 2.1.0" --add-data "$PSScriptRoot\static;static" --add-data "$PSScriptRoot\seeds;seeds" --hidden-import encodings.gbk --hidden-import encodings.gb18030 "$PSScriptRoot\desktop.py"
if ($LASTEXITCODE -ne 0) {throw "打包失败"}
