param(
    [ValidateSet("status", "start", "stop", "restart", "logs")]
    [string]$Action = "status"
)

$ErrorActionPreference = "Stop"

$LogDir = "C:\SharkAPI\Logs"
$LauncherLog = Join-Path $LogDir "api-launcher.log"
$SupervisorScript = "C:\SharkAPI\Scripts\start-shark-api.ps1"
$SupervisorPidFile = Join-Path $LogDir "api-supervisor.pid"
$ApiPidFile = Join-Path $LogDir "api.pid"
$HealthUrl = "http://127.0.0.1:3000/api/health"
$DbHealthUrl = "http://127.0.0.1:3000/api/db-health"

function Get-ListeningApiPids {
    $conns = Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) {
        return @()
    }
    return @($conns | Select-Object -ExpandProperty OwningProcess -Unique)
}

function Get-SupervisorProcesses {
    return @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match "powershell" -and
            $_.CommandLine -like "*start-shark-api.ps1*"
        })
}

function Get-ActiveSupervisorPids {
    $pids = New-Object System.Collections.Generic.List[int]

    foreach ($proc in (Get-SupervisorProcesses)) {
        if ($proc.ProcessId -and -not $pids.Contains([int]$proc.ProcessId)) {
            $pids.Add([int]$proc.ProcessId)
        }
    }

    if (Test-Path $SupervisorPidFile) {
        $rawPid = (Get-Content $SupervisorPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($rawPid -and ($rawPid.Trim() -match '^\d+$')) {
            $savedPid = [int]$rawPid.Trim()
            $liveProc = Get-Process -Id $savedPid -ErrorAction SilentlyContinue
            if ($liveProc -and $liveProc.ProcessName -match "powershell" -and -not $pids.Contains($savedPid)) {
                $pids.Add($savedPid)
            }
        }
    }

    return @($pids.ToArray())
}

function Show-Status {
    Write-Output "=== SHARK-API: Status dos Servicos ==="

    $pg = Get-Service -Name "postgresql-x64-19" -ErrorAction SilentlyContinue
    if ($pg) {
        Write-Output "PostgreSQL (postgresql-x64-19): Status=$($pg.Status) | StartType=$($pg.StartType)"
    } else {
        Write-Output "PostgreSQL (postgresql-x64-19): NAO ENCONTRADO"
    }

    $activeSupervisorPids = Get-ActiveSupervisorPids
    if ($activeSupervisorPids.Count -gt 0) {
        Write-Output "Supervisor Shark API: ATIVO (PID: $($activeSupervisorPids -join ', '))"
    } else {
        Write-Output "Supervisor Shark API: INATIVO"
    }

    $apiPids = Get-ListeningApiPids
    if ($apiPids.Count -gt 0) {
        Write-Output "Node.js porta 3000: OUVINDO (PID: $($apiPids -join ', '))"
    } else {
        Write-Output "Node.js porta 3000: NENHUM PROCESSO OUVINDO"
    }

    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    $officialTask = Get-ScheduledTask -TaskPath "\SHARK-API\" -TaskName "SharkAPI-AutoStart" -ErrorAction SilentlyContinue
    $fallbackTask = Get-ScheduledTask -TaskName "SharkAPI-Logon" -ErrorAction SilentlyContinue
    if ($officialTask) {
        Write-Output "Tarefa Agendada: $($officialTask.TaskPath)$($officialTask.TaskName) ($($officialTask.State))"
    } elseif ($fallbackTask) {
        Write-Output "Tarefa Agendada (usuario): $($fallbackTask.TaskName) ($($fallbackTask.State))"
    } elseif (-not $isAdmin -and $activeSupervisorPids.Count -gt 0) {
        Write-Output "Tarefa Agendada: \SHARK-API\SharkAPI-AutoStart (registrada em SYSTEM - execute como Admin para detalhar)"
    } else {
        Write-Output "Tarefa Agendada: NAO REGISTRADA (execute Instalar_Automacoes_Admin.bat)"
    }

    try {
        $h = Invoke-RestMethod -Uri $HealthUrl -Method Get -TimeoutSec 3 -ErrorAction Stop
        Write-Output "GET /api/health: OK (status=$($h.status), servidor=$($h.servidor))"
    } catch {
        Write-Output "GET /api/health: FALHA ($($_.Exception.Message))"
    }

    try {
        $dbh = Invoke-RestMethod -Uri $DbHealthUrl -Method Get -TimeoutSec 3 -ErrorAction Stop
        Write-Output "GET /api/db-health: OK (status=$($dbh.status), banco=$($dbh.banco), usuario=$($dbh.usuario))"
    } catch {
        Write-Output "GET /api/db-health: FALHA ($($_.Exception.Message))"
    }
}

function Start-Api {
    $officialTask = Get-ScheduledTask -TaskPath "\SHARK-API\" -TaskName "SharkAPI-AutoStart" -ErrorAction SilentlyContinue
    if ($officialTask) {
        Write-Output "Iniciando via tarefa agendada \SHARK-API\SharkAPI-AutoStart..."
        Start-ScheduledTask -TaskPath "\SHARK-API\" -TaskName "SharkAPI-AutoStart"
    } else {
        $supervisors = Get-SupervisorProcesses
        if ($supervisors.Count -eq 0) {
            Write-Output "Iniciando supervisor em background..."
            Start-Process -FilePath "powershell.exe" `
                -ArgumentList "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", "`"$SupervisorScript`"" `
                -WindowStyle Hidden | Out-Null
        } else {
            Write-Output "Supervisor ja esta rodando."
        }
    }

    $deadline = (Get-Date).AddSeconds(15)
    $healthy = $false
    while ((Get-Date) -lt $deadline) {
        try {
            $h = Invoke-RestMethod -Uri $HealthUrl -Method Get -TimeoutSec 2 -ErrorAction Stop
            if ($h -and $h.servidor -eq "SHARK-API") {
                $healthy = $true
                break
            }
        } catch {}
        Start-Sleep -Seconds 1
    }

    if ($healthy) {
        Write-Output "Shark API online em $HealthUrl."
    } else {
        Write-Error "Shark API nao respondeu em 15 segundos. Verifique os logs em $LogDir."
        exit 1
    }
}

function Stop-Api {
    $officialTask = Get-ScheduledTask -TaskPath "\SHARK-API\" -TaskName "SharkAPI-AutoStart" -ErrorAction SilentlyContinue
    if ($officialTask) {
        Stop-ScheduledTask -TaskPath "\SHARK-API\" -TaskName "SharkAPI-AutoStart" -ErrorAction SilentlyContinue
    }

    $supervisorPids = New-Object System.Collections.Generic.List[int]
    foreach ($spid in (Get-ActiveSupervisorPids)) {
        if (-not $supervisorPids.Contains([int]$spid)) {
            $supervisorPids.Add([int]$spid)
        }
    }
    foreach ($spid in $supervisorPids) {
        Write-Output "Encerrando supervisor (PID=$spid)..."
        Stop-Process -Id $spid -Force -ErrorAction SilentlyContinue
    }

    $apiPids = Get-ListeningApiPids
    foreach ($apid in $apiPids) {
        Write-Output "Encerrando processo da API na porta 3000 (PID=$apid)..."
        Stop-Process -Id $apid -Force -ErrorAction SilentlyContinue
    }

    if (Test-Path $ApiPidFile) {
        $savedPid = (Get-Content $ApiPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($savedPid -and ($savedPid -match '^\d+$')) {
            Stop-Process -Id ([int]$savedPid) -Force -ErrorAction SilentlyContinue
        }
        Remove-Item $ApiPidFile -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path $SupervisorPidFile) {
        Remove-Item $SupervisorPidFile -Force -ErrorAction SilentlyContinue
    }

    Start-Sleep -Seconds 1
    Write-Output "Parada concluida."
}

function Show-Logs {
    Write-Output "=== Ultimas 40 linhas: api-launcher.log ==="
    if (Test-Path $LauncherLog) {
        Get-Content $LauncherLog -Tail 40
    } else {
        Write-Output "(Arquivo ainda nao existe)"
    }

    foreach ($pattern in @("api-stdout-*.log", "api-stderr-*.log")) {
        $latest = Get-ChildItem -Path $LogDir -Filter $pattern -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 1
        Write-Output ""
        Write-Output "=== Ultimas 40 linhas: $pattern ==="
        if ($latest) {
            Write-Output "Arquivo: $($latest.FullName)"
            Get-Content $latest.FullName -Tail 40
        } else {
            Write-Output "(Nenhum arquivo encontrado)"
        }
    }
}

switch ($Action) {
    "status"  { Show-Status }
    "start"   { Start-Api }
    "stop"    { Stop-Api }
    "restart" { Stop-Api; Start-Api; Show-Status }
    "logs"    { Show-Logs }
}
