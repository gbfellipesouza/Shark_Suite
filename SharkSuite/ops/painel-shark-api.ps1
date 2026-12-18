# Painel grafico de controle da Shark API no SHARK-API
# Uso: powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "C:\SharkAPI\Scripts\painel-shark-api.ps1"

$ErrorActionPreference = "SilentlyContinue"

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$mutexCreated = $false
$panelMutex = New-Object System.Threading.Mutex($true, "Local\SHARK-API-SharkApiPanel", [ref]$mutexCreated)
if (-not $mutexCreated) {
    if ($panelMutex) { $panelMutex.Dispose() }
    exit 0
}

$ManageScript = "C:\SharkAPI\Scripts\manage-shark-api.ps1"
$LogDir = "C:\SharkAPI\Logs"
$LauncherLog = Join-Path $LogDir "api-launcher.log"
$SupervisorPidFile = Join-Path $LogDir "api-supervisor.pid"
$IconPath = Join-Path $PSScriptRoot "..\client\icon3.ico"
$HealthUrl = "http://127.0.0.1:3000/api/health"
$DbHealthUrl = "http://127.0.0.1:3000/api/db-health"

function Test-IsAdmin {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-ListeningApiPidText {
    $conns = Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) { return "-" }
    $pids = @($conns | Select-Object -ExpandProperty OwningProcess -Unique)
    if ($pids.Count -gt 0) { return ($pids -join ", ") }
    return "-"
}

function Get-SupervisorPidText {
    if (Test-Path $SupervisorPidFile) {
        $raw = (Get-Content $SupervisorPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($raw -and ($raw.Trim() -match '^\d+$')) {
            $spid = [int]$raw.Trim()
            $proc = Get-Process -Id $spid -ErrorAction SilentlyContinue
            if ($proc -and $proc.ProcessName -match "powershell") {
                return "$spid (Ativo)"
            }
        }
    }
    $procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -match "powershell" -and $_.CommandLine -like "*start-shark-api.ps1*"
    })
    if ($procs.Count -gt 0) {
        return (($procs | ForEach-Object { $_.ProcessId }) -join ", ") + " (Ativo)"
    }
    return "Inativo"
}

$script:IsBusy = $false

$form = New-Object System.Windows.Forms.Form
$form.Text = "SHARK-API - Painel do Servidor Shark API"
$form.Size = New-Object System.Drawing.Size(470, 445)
$form.StartPosition = "CenterScreen"
$form.FormBorderStyle = "FixedSingle"
$form.MaximizeBox = $false
$form.BackColor = [System.Drawing.Color]::FromArgb(13, 17, 23)
$form.ForeColor = [System.Drawing.Color]::FromArgb(230, 237, 243)
if (Test-Path $IconPath) {
    try { $form.Icon = New-Object System.Drawing.Icon($IconPath) } catch {}
}

# Cabecalho
$headerPanel = New-Object System.Windows.Forms.Panel
$headerPanel.Location = New-Object System.Drawing.Point(0, 0)
$headerPanel.Size = New-Object System.Drawing.Size(470, 44)
$headerPanel.BackColor = [System.Drawing.Color]::FromArgb(20, 25, 32)
$form.Controls.Add($headerPanel)

$titleLbl = New-Object System.Windows.Forms.Label
$titleLbl.Text = "SERVIDOR SHARK API  -  SHARK-API"
$titleLbl.Font = New-Object System.Drawing.Font("Segoe UI", 10.5, [System.Drawing.FontStyle]::Bold)
$titleLbl.ForeColor = [System.Drawing.Color]::FromArgb(243, 244, 246)
$titleLbl.Location = New-Object System.Drawing.Point(14, 11)
$titleLbl.AutoSize = $true
$headerPanel.Controls.Add($titleLbl)

# Faixa de status
$statusBanner = New-Object System.Windows.Forms.Panel
$statusBanner.Location = New-Object System.Drawing.Point(14, 54)
$statusBanner.Size = New-Object System.Drawing.Size(426, 36)
$statusBanner.BackColor = [System.Drawing.Color]::FromArgb(66, 32, 6)
$form.Controls.Add($statusBanner)

$statusBannerLbl = New-Object System.Windows.Forms.Label
$statusBannerLbl.Text = "Verificando status do servidor..."
$statusBannerLbl.Font = New-Object System.Drawing.Font("Segoe UI", 10, [System.Drawing.FontStyle]::Bold)
$statusBannerLbl.ForeColor = [System.Drawing.Color]::FromArgb(250, 204, 21)
$statusBannerLbl.Dock = "Fill"
$statusBannerLbl.TextAlign = "MiddleCenter"
$statusBanner.Controls.Add($statusBannerLbl)

# Cartao de informacoes
$infoBox = New-Object System.Windows.Forms.Panel
$infoBox.Location = New-Object System.Drawing.Point(14, 98)
$infoBox.Size = New-Object System.Drawing.Size(426, 128)
$infoBox.BackColor = [System.Drawing.Color]::FromArgb(22, 27, 34)
$infoBox.BorderStyle = "FixedSingle"
$form.Controls.Add($infoBox)

function Add-InfoRow {
    param([int]$Y, [string]$LabelText)
    $k = New-Object System.Windows.Forms.Label
    $k.Text = $LabelText
    $k.Font = New-Object System.Drawing.Font("Segoe UI", 8.5, [System.Drawing.FontStyle]::Bold)
    $k.ForeColor = [System.Drawing.Color]::FromArgb(139, 148, 158)
    $k.Location = New-Object System.Drawing.Point(10, $Y)
    $k.Size = New-Object System.Drawing.Size(120, 20)
    $infoBox.Controls.Add($k)

    $v = New-Object System.Windows.Forms.Label
    $v.Text = "-"
    $v.Font = New-Object System.Drawing.Font("Segoe UI", 8.5)
    $v.ForeColor = [System.Drawing.Color]::FromArgb(230, 237, 243)
    $v.Location = New-Object System.Drawing.Point(132, $Y)
    $v.Size = New-Object System.Drawing.Size(280, 20)
    $infoBox.Controls.Add($v)
    return $v
}

$valUrl = Add-InfoRow -Y 8   -LabelText "Endereco:"
$valUrl.Text = "http://127.0.0.1:3000"
$valApi = Add-InfoRow -Y 31  -LabelText "API (/api/health):"
$valDb  = Add-InfoRow -Y 54  -LabelText "Banco de dados:"
$valPg  = Add-InfoRow -Y 77  -LabelText "PostgreSQL:"
$valPid = Add-InfoRow -Y 100 -LabelText "PIDs (Node / Sup):"

# Botoes de acao
function New-ActionButton {
    param([int]$X, [int]$Y, [int]$W, [string]$Text, [System.Drawing.Color]$Bg)
    $b = New-Object System.Windows.Forms.Button
    $b.Location = New-Object System.Drawing.Point($X, $Y)
    $b.Size = New-Object System.Drawing.Size($W, 30)
    $b.Text = $Text
    $b.FlatStyle = "Flat"
    $b.FlatAppearance.BorderSize = 0
    $b.BackColor = $Bg
    $b.ForeColor = [System.Drawing.Color]::White
    $b.Font = New-Object System.Drawing.Font("Segoe UI", 8.5, [System.Drawing.FontStyle]::Bold)
    $b.Cursor = [System.Windows.Forms.Cursors]::Hand
    $form.Controls.Add($b)
    return $b
}

$btnStart   = New-ActionButton -X 14  -Y 234 -W 78 -Text "Ligar"     -Bg ([System.Drawing.Color]::FromArgb(22, 163, 74))
$btnRestart = New-ActionButton -X 98  -Y 234 -W 84 -Text "Reiniciar" -Bg ([System.Drawing.Color]::FromArgb(37, 99, 235))
$btnStop    = New-ActionButton -X 188 -Y 234 -W 82 -Text "Desligar"  -Bg ([System.Drawing.Color]::FromArgb(220, 38, 38))
$btnRefresh = New-ActionButton -X 276 -Y 234 -W 82 -Text "Atualizar" -Bg ([System.Drawing.Color]::FromArgb(51, 65, 85))
$btnLogs    = New-ActionButton -X 364 -Y 234 -W 76 -Text "Logs"      -Bg ([System.Drawing.Color]::FromArgb(51, 65, 85))

# Caixa de log
$logLbl = New-Object System.Windows.Forms.Label
$logLbl.Text = "Ultimos eventos (api-launcher.log):"
$logLbl.Font = New-Object System.Drawing.Font("Segoe UI", 8)
$logLbl.ForeColor = [System.Drawing.Color]::FromArgb(139, 148, 158)
$logLbl.Location = New-Object System.Drawing.Point(14, 272)
$logLbl.AutoSize = $true
$form.Controls.Add($logLbl)

$logBox = New-Object System.Windows.Forms.TextBox
$logBox.Location = New-Object System.Drawing.Point(14, 290)
$logBox.Size = New-Object System.Drawing.Size(426, 98)
$logBox.Multiline = $true
$logBox.ReadOnly = $true
$logBox.ScrollBars = "Vertical"
$logBox.WordWrap = $false
$logBox.BackColor = [System.Drawing.Color]::FromArgb(22, 27, 34)
$logBox.ForeColor = [System.Drawing.Color]::FromArgb(156, 163, 175)
$logBox.BorderStyle = "FixedSingle"
$logBox.Font = New-Object System.Drawing.Font("Consolas", 8)
$form.Controls.Add($logBox)

function Set-ButtonsEnabled([bool]$Enabled) {
    $btnStart.Enabled   = $Enabled
    $btnRestart.Enabled = $Enabled
    $btnStop.Enabled    = $Enabled
    $btnRefresh.Enabled = $Enabled
}

function Refresh-PanelStatus {
    if ($script:IsBusy) { return }

    $apiOk = $false
    $apiText = "OFFLINE"
    try {
        $h = Invoke-RestMethod -Uri $HealthUrl -Method Get -TimeoutSec 1 -ErrorAction Stop
        if ($h -and $h.servidor -eq "SHARK-API") {
            $apiOk = $true
            $apiText = "OK ($($h.servidor) - $($h.status))"
        }
    } catch {}

    $dbOk = $false
    $dbText = "Indisponivel"
    if ($apiOk) {
        try {
            $dbh = Invoke-RestMethod -Uri $DbHealthUrl -Method Get -TimeoutSec 1 -ErrorAction Stop
            if ($dbh -and $dbh.status -eq "conectado") {
                $dbOk = $true
                $dbText = "Conectado ($($dbh.banco))"
            }
        } catch {}
    }

    $pgSvc = Get-Service -Name "postgresql-x64-19" -ErrorAction SilentlyContinue
    $pgText = if ($pgSvc) { "$($pgSvc.Status) ($($pgSvc.StartType))" } else { "Nao encontrado" }

    $nodePid = Get-ListeningApiPidText
    $supText = Get-SupervisorPidText

    if ($apiOk) {
        $statusBanner.BackColor = [System.Drawing.Color]::FromArgb(20, 83, 45)
        $statusBannerLbl.ForeColor = [System.Drawing.Color]::FromArgb(74, 222, 128)
        $statusBannerLbl.Text = "SERVIDOR INICIADO  -  ONLINE"
        $valApi.ForeColor = [System.Drawing.Color]::FromArgb(74, 222, 128)
    } else {
        $statusBanner.BackColor = [System.Drawing.Color]::FromArgb(69, 10, 10)
        $statusBannerLbl.ForeColor = [System.Drawing.Color]::FromArgb(248, 113, 113)
        $statusBannerLbl.Text = "SERVIDOR PARADO  -  OFFLINE"
        $valApi.ForeColor = [System.Drawing.Color]::FromArgb(248, 113, 113)
    }

    $valApi.Text = $apiText
    $valDb.Text = $dbText
    $valDb.ForeColor = if ($dbOk) { [System.Drawing.Color]::FromArgb(74, 222, 128) } else { [System.Drawing.Color]::FromArgb(248, 113, 113) }
    $valPg.Text = $pgText
    $valPid.Text = "Node: $nodePid  |  Sup: $supText"

    if (Test-Path $LauncherLog) {
        $lines = @(Get-Content $LauncherLog -Tail 12 -ErrorAction SilentlyContinue)
        $newText = $lines -join "`r`n"
        if ($logBox.Text -ne $newText) {
            $logBox.Text = $newText
            $logBox.SelectionStart = $logBox.TextLength
            $logBox.ScrollToCaret()
        }
    } else {
        $logBox.Text = "(Sem logs em $LauncherLog)"
    }
}

function Invoke-ServerAction {
    param(
        [string]$Action,
        [string]$BannerMessage
    )

    if ($script:IsBusy) { return }
    $script:IsBusy = $true
    $timer.Stop()
    Set-ButtonsEnabled $false

    $statusBanner.BackColor = [System.Drawing.Color]::FromArgb(66, 32, 6)
    $statusBannerLbl.ForeColor = [System.Drawing.Color]::FromArgb(250, 204, 21)
    $statusBannerLbl.Text = $BannerMessage
    [System.Windows.Forms.Application]::DoEvents()

    $argList = @(
        "-NoProfile",
        "-WindowStyle", "Hidden",
        "-ExecutionPolicy", "Bypass",
        "-File", "`"$ManageScript`"",
        "-Action", $Action
    )

    $proc = $null
    try {
        $startParams = @{
            FilePath     = "powershell.exe"
            ArgumentList = $argList
            WindowStyle  = "Hidden"
            PassThru     = $true
        }
        if (-not (Test-IsAdmin)) {
            $startParams["Verb"] = "RunAs"
        }

        $proc = Start-Process @startParams
        $deadline = (Get-Date).AddSeconds(40)
        while (-not $proc.HasExited -and (Get-Date) -lt $deadline) {
            Start-Sleep -Milliseconds 150
            [System.Windows.Forms.Application]::DoEvents()
        }
        if (-not $proc.HasExited) {
            [System.Windows.Forms.MessageBox]::Show(
                "A acao '$Action' demorou mais de 40s para responder. Verifique os logs em $LogDir.",
                "Aviso",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Warning
            ) | Out-Null
        } elseif ($proc.ExitCode -ne 0) {
            [System.Windows.Forms.MessageBox]::Show(
                "Nao foi possivel concluir a acao '$Action' (codigo $($proc.ExitCode)). Verifique os logs em $LogDir.",
                "Erro",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Error
            ) | Out-Null
        }
    } catch [System.ComponentModel.Win32Exception] {
        # Usuario cancelou o prompt de UAC
    } catch {
        [System.Windows.Forms.MessageBox]::Show(
            "Falha ao executar '$Action': $($_.Exception.Message)",
            "Erro",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error
        ) | Out-Null
    } finally {
        if ($proc) { $proc.Dispose() }
        $script:IsBusy = $false
        Set-ButtonsEnabled $true
        Refresh-PanelStatus
        $timer.Start()
    }
}

$btnStart.Add_Click({
    Invoke-ServerAction -Action "start" -BannerMessage "Iniciando servidor Shark API..."
})

$btnRestart.Add_Click({
    Invoke-ServerAction -Action "restart" -BannerMessage "Reiniciando servidor Shark API..."
})

$btnStop.Add_Click({
    $ans = [System.Windows.Forms.MessageBox]::Show(
        "Deseja realmente desligar o servidor Shark API?`r`n`r`nOs tecnicos nao conseguirao enviar inventarios enquanto estiver desligado.",
        "Confirmar desligamento",
        [System.Windows.Forms.MessageBoxButtons]::YesNo,
        [System.Windows.Forms.MessageBoxIcon]::Warning,
        [System.Windows.Forms.MessageBoxDefaultButton]::Button2
    )
    if ($ans -eq [System.Windows.Forms.DialogResult]::Yes) {
        Invoke-ServerAction -Action "stop" -BannerMessage "Desligando servidor Shark API..."
    }
})

$btnRefresh.Add_Click({
    Refresh-PanelStatus
})

$btnLogs.Add_Click({
    if (Test-Path $LogDir) {
        Start-Process explorer.exe $LogDir | Out-Null
    }
})

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 4000
$timer.Add_Tick({ Refresh-PanelStatus })

$form.Add_Shown({
    Refresh-PanelStatus
    $timer.Start()
})

$form.Add_FormClosed({
    $timer.Stop()
    $timer.Dispose()
    if ($panelMutex) {
        try { $panelMutex.ReleaseMutex() } catch {}
        $panelMutex.Dispose()
    }
})

[void]$form.ShowDialog()
