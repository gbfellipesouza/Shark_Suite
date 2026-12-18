$ErrorActionPreference = "Stop"

$ApiDir = "C:\SharkAPI\API"
$NodeExe = "C:\Program Files\nodejs\node.exe"
$ServerScript = Join-Path $ApiDir "server.js"
$LogDir = "C:\SharkAPI\Logs"
$LauncherLog = Join-Path $LogDir "api-launcher.log"
$SupervisorPidFile = Join-Path $LogDir "api-supervisor.pid"
$ApiPidFile = Join-Path $LogDir "api.pid"
$ApiHealthUrl = "http://127.0.0.1:3000/api/health"

if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}

function Write-LauncherLog {
    param(
        [string]$Message,
        [string]$Level = "INFO"
    )
    $ts = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    $line = "[$ts] [$Level] $Message"
    try {
        Add-Content -Path $LauncherLog -Value $line -Encoding UTF8
    } catch {
        # Evita derrubar o supervisor se o arquivo estiver momentaneamente bloqueado
    }
}

function Invoke-LogRotation {
    $maxBytes = 20MB

    if (Test-Path $LauncherLog) {
        $info = Get-Item $LauncherLog -ErrorAction SilentlyContinue
        if ($info -and $info.Length -ge $maxBytes) {
            $stamp = (Get-Date).ToString("yyyyMMdd-HHmmss")
            $rotated = Join-Path $LogDir "api-launcher-$stamp.log"
            Move-Item -Path $LauncherLog -Destination $rotated -Force -ErrorAction SilentlyContinue

            $oldLauncherLogs = Get-ChildItem -Path $LogDir -Filter "api-launcher-*.log" -File -ErrorAction SilentlyContinue |
                Sort-Object LastWriteTime -Descending |
                Select-Object -Skip 5
            foreach ($old in $oldLauncherLogs) {
                Remove-Item -Path $old.FullName -Force -ErrorAction SilentlyContinue
            }
        }
    }

    foreach ($prefix in @("api-stdout-*.log", "api-stderr-*.log")) {
        $oldFiles = Get-ChildItem -Path $LogDir -Filter $prefix -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -Skip 15
        foreach ($old in $oldFiles) {
            Remove-Item -Path $old.FullName -Force -ErrorAction SilentlyContinue
        }
    }
}

function Test-PortOpen {
    param(
        [string]$TargetHost = "127.0.0.1",
        [int]$Port = 5432,
        [int]$TimeoutMs = 1500
    )
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $Port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if (-not $connected) {
            return $false
        }
        $client.EndConnect($iar)
        return $true
    } catch {
        return $false
    } finally {
        $client.Dispose()
    }
}

function Wait-PostgreSQLReady {
    param([int]$MaxWaitSeconds = 90)

    $deadline = (Get-Date).AddSeconds($MaxWaitSeconds)
    while ((Get-Date) -lt $deadline) {
        $svc = Get-Service -Name "postgresql-x64-19" -ErrorAction SilentlyContinue
        if ($svc -and $svc.Status -ne "Running") {
            Write-LauncherLog "Servico postgresql-x64-19 esta $($svc.Status). Tentando iniciar..." "WARN"
            try {
                Start-Service -Name "postgresql-x64-19" -ErrorAction SilentlyContinue
            } catch {}
        }

        if (Test-PortOpen -TargetHost "127.0.0.1" -Port 5432 -TimeoutMs 1500) {
            return $true
        }

        Start-Sleep -Seconds 3
    }

    return $false
}

function Test-SharkApiHealthy {
    try {
        $resp = Invoke-RestMethod -Uri $ApiHealthUrl -Method Get -TimeoutSec 3 -ErrorAction Stop
        return ($resp -and $resp.servidor -eq "SHARK-API")
    } catch {
        return $false
    }
}

$mutex = $null
$hasHandle = $false
try {
    try {
        $mutex = New-Object System.Threading.Mutex($false, "Global\SHARK-API-SharkApiSupervisor")
    } catch {
        $mutex = New-Object System.Threading.Mutex($false, "Local\SHARK-API-SharkApiSupervisor")
    }

    try {
        $hasHandle = $mutex.WaitOne(0, $false)
    } catch [System.Threading.AbandonedMutexException] {
        $hasHandle = $true
    }

    if (-not $hasHandle) {
        Write-LauncherLog "Supervisor ja esta em execucao em outra instancia. Encerrando instancia duplicada."
        exit 0
    }

    Set-Content -Path $SupervisorPidFile -Value $PID -Encoding ASCII
    Write-LauncherLog "Supervisor da Shark API iniciado (PID=$PID)."

    $backoffSchedule = @(5, 10, 30, 60)
    $backoffIndex = 0
    $externalDetectedLogged = $false

    while ($true) {
        if (-not (Test-Path $NodeExe) -or -not (Test-Path $ServerScript)) {
            Write-LauncherLog "Node.js ou server.js nao encontrado ($NodeExe / $ServerScript). Nova tentativa em 30s." "ERROR"
            Start-Sleep -Seconds 30
            continue
        }

        if (Test-SharkApiHealthy) {
            if (-not $externalDetectedLogged) {
                $listenConn = Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
                $extPid = if ($listenConn) { $listenConn.OwningProcess } else { "desconhecido" }
                Write-LauncherLog "Instancia ativa da API ja detectada na porta 3000 (PID=$extPid). Monitorando em modo standby."
                $externalDetectedLogged = $true
            }
            $backoffIndex = 0
            Start-Sleep -Seconds 15
            continue
        }

        $externalDetectedLogged = $false

        $pgReady = Wait-PostgreSQLReady -MaxWaitSeconds 90
        if (-not $pgReady) {
            Write-LauncherLog "PostgreSQL nao respondeu em 127.0.0.1:5432 dentro de 90s; iniciando API mesmo assim para preservar disponibilidade." "WARN"
        } else {
            Write-LauncherLog "PostgreSQL verificado em 127.0.0.1:5432."
        }

        Invoke-LogRotation

        $stamp = (Get-Date).ToString("yyyyMMdd-HHmmss")
        $stdoutLog = Join-Path $LogDir "api-stdout-$stamp.log"
        $stderrLog = Join-Path $LogDir "api-stderr-$stamp.log"

        $startTime = Get-Date
        Write-LauncherLog "Iniciando Shark API: $NodeExe server.js (logs: api-stdout-$stamp.log / api-stderr-$stamp.log)"

        $proc = $null
        try {
            $proc = Start-Process `
                -FilePath $NodeExe `
                -ArgumentList "server.js" `
                -WorkingDirectory $ApiDir `
                -RedirectStandardOutput $stdoutLog `
                -RedirectStandardError $stderrLog `
                -WindowStyle Hidden `
                -PassThru

            Set-Content -Path $ApiPidFile -Value $proc.Id -Encoding ASCII
            Write-LauncherLog "Shark API iniciada (PID=$($proc.Id))."

            $proc.WaitForExit()
            $exitCode = $proc.ExitCode
            $uptimeSeconds = [int]((Get-Date) - $startTime).TotalSeconds

            if ($uptimeSeconds -ge 60) {
                $backoffIndex = 0
            }

            $delay = $backoffSchedule[$backoffIndex]
            if ($backoffIndex -lt ($backoffSchedule.Count - 1)) {
                $backoffIndex++
            }

            Write-LauncherLog "Shark API encerrou (PID=$($proc.Id), ExitCode=$exitCode, Uptime=${uptimeSeconds}s). Reiniciando em ${delay}s..." "WARN"
            Start-Sleep -Seconds $delay
        } catch {
            $delay = $backoffSchedule[$backoffIndex]
            if ($backoffIndex -lt ($backoffSchedule.Count - 1)) {
                $backoffIndex++
            }
            Write-LauncherLog "Falha ao iniciar/aguardar Shark API: $($_.Exception.Message). Nova tentativa em ${delay}s..." "ERROR"
            Start-Sleep -Seconds $delay
        } finally {
            if ($proc) {
                $proc.Dispose()
            }
        }
    }
}
finally {
    if ($hasHandle -and $mutex) {
        try { $mutex.ReleaseMutex() } catch {}
    }
    if ($mutex) {
        $mutex.Dispose()
    }
    if (Test-Path $SupervisorPidFile) {
        Remove-Item $SupervisorPidFile -Force -ErrorAction SilentlyContinue
    }
}
