param([string]$PythonExe = 'python')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
& $PythonExe -c "import sys,struct; assert sys.version_info[:2] == (3,13) and struct.calcsize('P') == 8, 'Python 3.13 x64 required'"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 x64 required' }
$stage = Join-Path $PSScriptRoot ('build\package-' + [guid]::NewGuid().ToString('N'))
& $PythonExe -m PyInstaller --distpath $stage OriginPlotAssistant.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
$package = Join-Path $stage 'OriginPlotAssistant'
Copy-Item -LiteralPath 'assets\app-icon.ico','README.md','LICENSE','NOTICE.md','VERSION','CHANGELOG.md' -Destination $package
Copy-Item -LiteralPath 'examples','licenses' -Destination $package -Recurse
New-Item -ItemType Directory -Path 'dist' -Force | Out-Null
$zip = Join-Path $stage 'OriginPlotAssistant-Windows-x64.zip'
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($package, $zip)
Copy-Item -LiteralPath $zip -Destination 'dist' -Force
Write-Host 'dist\OriginPlotAssistant-Windows-x64.zip'

