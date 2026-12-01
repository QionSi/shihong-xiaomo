# 用 PyInstaller 打包成 exe
#
#   .\packaging\build_exe.ps1              # 单文件 exe（默认）
#   .\packaging\build_exe.ps1 -OneDir      # 文件夹版（启动更快）
#   .\packaging\build_exe.ps1 -Zip         # 打完后顺带压成 zip，方便发 Release

param(
    [switch]$OneDir,
    [switch]$Zip
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
Write-Host "项目目录: $root"

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "[提示] 没找到 .venv，改用系统 python"
    $python = "python"
}

& $python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[提示] 正在安装 PyInstaller..."
    & $python -m pip install --index-url https://pypi.org/simple pyinstaller
}

if ($OneDir) {
    $env:SHIHONG_ONEDIR = "1"
    Write-Host "打包模式: 文件夹版 (dist\诗童小墨\)"
} else {
    Remove-Item Env:\SHIHONG_ONEDIR -ErrorAction SilentlyContinue
    Write-Host "打包模式: 单文件 exe (dist\诗童小墨.exe)"
}

& $python -m PyInstaller --noconfirm --clean `
    --distpath (Join-Path $root "dist") `
    --workpath (Join-Path $root "build") `
    (Join-Path $root "shihong_xiaomo.spec")

if ($LASTEXITCODE -ne 0) {
    Write-Host "[失败] PyInstaller 返回错误，见上面的日志。"
    exit 1
}

if ($OneDir) {
    $target = Join-Path $root "dist\诗童小墨"
    $size = (Get-ChildItem -LiteralPath $target -Recurse -File | Measure-Object Length -Sum).Sum
} else {
    $target = Join-Path $root "dist\诗童小墨.exe"
    $size = (Get-Item -LiteralPath $target).Length
}
Write-Host ("[完成] {0}（{1:N1} MB）" -f $target, ($size / 1MB))

if ($Zip) {
    $zipPath = Join-Path $root "dist\诗童小墨-win64.zip"
    if (Test-Path $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    if ($OneDir) {
        Compress-Archive -Path $target -DestinationPath $zipPath
    } else {
        Compress-Archive -Path $target -DestinationPath $zipPath
    }
    Write-Host "[完成] 压缩包: $zipPath"
}

Write-Host "提示：首次运行会在 %USERPROFILE%\.shihong_xiaomo 下建库；想换位置用 --data-dir 参数。"
