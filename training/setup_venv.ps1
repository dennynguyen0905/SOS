# Tạo venv và cài thư viện (Windows PowerShell):
#   powershell -ExecutionPolicy Bypass -File setup_venv.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$py = 'py'; $pyArgs = @('-3.11')
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { $py = 'python'; $pyArgs = @() }
if (-not (Test-Path .venv)) { & $py @pyArgs -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -c "import torch, ultralytics; print('torch', torch.__version__, '| cuda', torch.cuda.is_available(), '| ultralytics', ultralytics.__version__)"
Write-Host 'Xong. Kich hoat: .\.venv\Scripts\Activate.ps1'
