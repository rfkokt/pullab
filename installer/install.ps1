# Installer pullab untuk Windows.
#   irm __BASE_URL__/install.ps1 | iex
$ErrorActionPreference = 'Stop'

$BaseUrl = if ($env:PULLAB_BASE_URL) { $env:PULLAB_BASE_URL } else { '__BASE_URL__' }
$Dir = if ($env:PULLAB_HOME) { $env:PULLAB_HOME } else { Join-Path $env:LOCALAPPDATA 'pullab' }

# The "python" Store stub fails the version check, so it is skipped.
$Python = $null
foreach ($candidate in @(@('py', '-3'), @('python'), @('python3'))) {
    $exe = $candidate[0]
    $pyArgs = @($candidate | Select-Object -Skip 1)
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    & $exe @pyArgs -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>$null
    if ($LASTEXITCODE -eq 0) { $Python = ($candidate -join ' '); break }
}
if (-not $Python) {
    Write-Host 'pullab: butuh Python 3.9+. Install dulu: https://www.python.org/downloads/ (centang "Add python.exe to PATH")' -ForegroundColor Red
    return
}

New-Item -ItemType Directory -Force -Path $Dir | Out-Null
$Target = Join-Path $Dir 'pullab.pyz'
$Temp = "$Target.download"
Write-Host "Mengunduh pullab dari $BaseUrl ..."
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/pullab.pyz" -OutFile $Temp
Move-Item -Force $Temp $Target

Set-Content -Encoding ASCII -Path (Join-Path $Dir 'pullab.cmd') -Value "@$Python `"%~dp0pullab.pyz`" %*"

$UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not (($UserPath -split ';') -contains $Dir)) {
    [Environment]::SetEnvironmentVariable('Path', (@($UserPath, $Dir) | Where-Object { $_ }) -join ';', 'User')
    $env:Path = "$env:Path;$Dir"
    Write-Host "$Dir ditambahkan ke PATH user. Buka terminal baru kalau perintah belum dikenali."
}

Write-Host "Terinstall: $(Join-Path $Dir 'pullab.cmd')"
Write-Host 'Jalankan: pullab'
Write-Host "Uninstall: hapus folder $Dir dan entri itu dari PATH user."
