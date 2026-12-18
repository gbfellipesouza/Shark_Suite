# Exemplo de build e deploy automatizado do SharkApp (PyInstaller -> Shark.exe)
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File .\build_shark.example.ps1
#      (use -NoDeploy para apenas gerar dist\SharkWS.exe)
#      (use -Profile Tecnico01 para atualizar apenas um perfil especifico)
param(
    [switch]$NoDeploy,
    [string]$Profile = "",
    [string]$ProfilesDir = ".\hd_profiles_prod"
)

$ErrorActionPreference = "Stop"
$scriptDir = $PSScriptRoot
$clientDir = Join-Path (Split-Path $scriptDir -Parent) "client"
$source = Join-Path $clientDir "shark.py"
$apiClient = Join-Path $clientDir "api_client.py"
$spec = Join-Path $clientDir "SharkWS.spec"
$logFile = Join-Path $clientDir "build_shark.log"

function Write-BuildLog {
    param([string]$Message)
    $line = "[{0}] {1}" -f (Get-Date -Format "dd/MM/yyyy HH:mm:ss"), $Message
    Write-Host $line
    Add-Content -Path $logFile -Value $line -Encoding UTF8
}

if (-not (Test-Path $source)) { Write-BuildLog "ERRO: $source nao encontrado."; exit 1 }
if (-not (Test-Path $spec))   { Write-BuildLog "ERRO: $spec nao encontrado."; exit 1 }

Set-Location $clientDir
Write-BuildLog "Iniciando build limpo a partir de $source"

# 1) Validacao de sintaxe
python -m py_compile $source $apiClient
if ($LASTEXITCODE -ne 0) {
    Write-BuildLog "ERRO: falha na verificacao de sintaxe. Build cancelado."
    exit 1
}

# 2) Build limpo com PyInstaller
$ErrorActionPreference = "Continue"
$out = python -m PyInstaller --clean --noconfirm $spec 2>&1 | ForEach-Object { "$_" }
$code = $LASTEXITCODE
$ErrorActionPreference = "Stop"
$out | Select-Object -Last 5 | ForEach-Object { Write-BuildLog "  $_" }
if ($code -ne 0) {
    Write-BuildLog "ERRO: PyInstaller falhou (codigo $code)."
    exit 1
}

$exe = Join-Path $clientDir "dist\SharkWS.exe"
if (-not (Test-Path $exe)) {
    Write-BuildLog "ERRO: executavel $exe nao foi gerado."
    exit 1
}

$hash = (Get-FileHash $exe -Algorithm SHA256).Hash
Write-BuildLog ("Build OK: {0} (SHA256 {1})" -f $exe, $hash.Substring(0, 12))

if ($NoDeploy) {
    Write-BuildLog "Deploy ignorado (-NoDeploy)."
    exit 0
}

# 3) Distribuicao opcional para pastas de perfis com validacao de hash
$profilesRoot = if ([System.IO.Path]::IsPathRooted($ProfilesDir)) { $ProfilesDir } else { Join-Path $clientDir $ProfilesDir }
$ok = 0
$fail = 0

if (Test-Path $profilesRoot) {
    $targets = if ([string]::IsNullOrWhiteSpace($Profile)) {
        @(Get-ChildItem $profilesRoot -Directory)
    } else {
        @(Get-Item (Join-Path $profilesRoot $Profile))
    }

    foreach ($dir in $targets) {
        $sharkDir = Join-Path $dir.FullName "Shark"
        if (-not (Test-Path $sharkDir)) { continue }
        $destExe = Join-Path $sharkDir "Shark.exe"
        try {
            Copy-Item $exe $destExe -Force
            if ((Get-FileHash $destExe -Algorithm SHA256).Hash -ne $hash) {
                throw "Hash SHA256 divergente apos a copia."
            }
            $ok++
        } catch {
            $fail++
            Write-BuildLog "  FALHA ao atualizar ${destExe}: $($_.Exception.Message)"
        }
    }
}

Write-BuildLog "Deploy: $ok executavel(is) atualizado(s), $fail falha(s)."
if ($fail -gt 0) { exit 2 }
exit 0
