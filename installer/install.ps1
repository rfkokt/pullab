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

function Get-PullabVersion($Exe) {
    # A blocked exe (Smart App Control / App Control policy) throws instead of returning.
    try {
        $out = & $Exe --version
        if ($LASTEXITCODE -eq 0 -and $out) { return "$out" }
    } catch {}
    return $null
}

function Find-Python {
    foreach ($candidate in @(@('py', '-3'), @('python'), @('python3'))) {
        $exe = $candidate[0]
        $pre = @($candidate | Select-Object -Skip 1)
        if (-not (Get-Command $exe -CommandType Application -ErrorAction SilentlyContinue)) { continue }
        try {
            # 2>&1 keeps the Microsoft Store "python" stub quiet; any error means unusable.
            $null = & $exe @pre -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>&1
            if ($LASTEXITCODE -eq 0) { return ,$candidate }
        } catch {}
    }
    return $null
}

$Version = Get-PullabVersion $Target
if (-not $Version) {
    # Unsigned pullab.exe cannot run here, typically because Smart App Control blocks it.
    # python.exe is signed, so run pullab.pyz through it behind a pullab.cmd shim.
    $Py = Find-Python
    if (-not $Py) {
        throw ("pullab.exe tidak bisa dijalankan di Windows ini (kemungkinan diblokir Smart App Control), " +
               "dan Python 3.9+ tidak ditemukan. Install Python dulu: winget install Python.Python.3.12 " +
               "lalu buka terminal baru dan jalankan installer ini lagi.")
    }
    $PyExe = $Py[0]
    $PyPre = @($Py | Select-Object -Skip 1)
    Write-Host "pullab.exe tidak bisa dijalankan di Windows ini (kemungkinan diblokir Smart App Control). Pakai versi Python ($($Py -join ' '))."
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $Target, (Join-Path $Dir '_internal')
    $Pyz = Join-Path $Dir 'pullab.pyz'
    $Tmp = "$Pyz.download"
    Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/pullab.pyz" -OutFile $Tmp
    & $PyExe @PyPre -c 'import sys, zipfile; sys.exit(not zipfile.is_zipfile(sys.argv[1]))' $Tmp
    if ($LASTEXITCODE -ne 0) {
        Remove-Item -Force -ErrorAction SilentlyContinue $Tmp
        throw "File yang diunduh bukan pullab.pyz yang valid."
    }
    Move-Item -Force $Tmp $Pyz
    $Target = Join-Path $Dir 'pullab.cmd'
    Set-Content -Encoding ASCII -Path $Target -Value "@$($Py -join ' ') `"%~dp0pullab.pyz`" %*"
    $Version = Get-PullabVersion $Target
    if (-not $Version) { throw "pullab versi Python juga gagal dijalankan: $Target" }
}

Write-Host "Terinstall: $Target $Version"
Write-Host 'Jalankan: pullab'
Write-Host "Uninstall: hapus folder $Dir dan entri itu dari PATH user."
