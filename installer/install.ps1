# Installer pullab untuk Windows. Tidak butuh Python.
#   irm __BASE_URL__/install.ps1 | iex
$ErrorActionPreference = 'Stop'

$BaseUrl = if ($env:PULLAB_BASE_URL) { $env:PULLAB_BASE_URL } else { '__BASE_URL__' }
$Dir = if ($env:PULLAB_HOME) { $env:PULLAB_HOME } else { Join-Path $env:LOCALAPPDATA 'pullab' }

New-Item -ItemType Directory -Force -Path $Dir | Out-Null
$Stage = Join-Path $Dir '.download'
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $Stage
New-Item -ItemType Directory -Force -Path $Stage | Out-Null
Write-Host "Mengunduh pullab dari $BaseUrl ..."
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
# Windows on ARM runs the x64 build through emulation.
$ProgressPreference = 'SilentlyContinue'
Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/pullab-windows-x64.zip" -OutFile (Join-Path $Stage 'pullab.zip')
Expand-Archive -Force -Path (Join-Path $Stage 'pullab.zip') -DestinationPath $Stage
# Replace the previous version; leftovers of the Python-based installer go too.
foreach ($old in @('pullab.exe', '_internal', 'pullab.cmd', 'pullab.pyz')) {
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $Dir $old)
}
Move-Item (Join-Path $Stage 'pullab\pullab.exe'), (Join-Path $Stage 'pullab\_internal') $Dir
Remove-Item -Recurse -Force $Stage
$Target = Join-Path $Dir 'pullab.exe'

$UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not (($UserPath -split ';') -contains $Dir)) {
    [Environment]::SetEnvironmentVariable('Path', (@($UserPath, $Dir) | Where-Object { $_ }) -join ';', 'User')
    $env:Path = "$env:Path;$Dir"
    Write-Host "$Dir ditambahkan ke PATH user. Buka terminal baru kalau perintah belum dikenali."
}

$Version = & $Target --version
Write-Host "Terinstall: $Target $Version"
Write-Host 'Jalankan: pullab'
Write-Host "Uninstall: hapus folder $Dir dan entri itu dari PATH user."
