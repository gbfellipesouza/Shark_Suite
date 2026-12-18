[README.en.md](https://github.com/user-attachments/files/36548438/README.en.md)
# SharkApp — IT Diagnostics, Hardware Inventory & Report Management Suite

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-Express%205-339933?logo=nodedotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Storage%20%26%20Auth-4169E1?logo=postgresql&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

**Language:** [Português (BR)](README.md) | English

**SharkApp** is a desktop and client-server enterprise suite built for field IT teams to perform **automated workstation maintenance**, **comprehensive hardware diagnostics and inventory collection**, **resilient submission to a central REST API** (with an offline queue and temporary network routing), and **remote report management**.

> **Note about this public release:** this repository contains sanitized source code for portfolio and architectural reference. Secrets, credential files, production profiles, internal IPs, and internal-only utilities have been removed or replaced with generic examples.

---

## Interface

### Main Menu (`SharkApp`)
![SharkApp Main Menu](docs/images/01-main-menu.png)

### Report Manager
![Report Manager](docs/images/02-report-manager.png)

### Server Control Panel (`SHARK-API`)
![API Server Control Panel](docs/images/03-server-panel.png)

---

## Key Features

### Desktop Client (`client/`)
- **One-click field utilities:** OEM BIOS product key retrieval, `winget` package updates, OS image and system file repair (`DISM` + `sfc /scannow`), disk health check (`chkdsk`), network reset/diagnostics, and advanced system tweaks.
- **Automated hardware inventory:** detailed collection of CPU, RAM, storage, motherboard, network adapters, and system identifiers with local export and direct API submission.
- **Duplicate asset detection (`IATR`):** automatically checks whether an asset tag already exists across daily and permanent report repositories and prompts for explicit confirmation before registering a clone.
- **Offline-First resilience (`Pendentes/`):** when the API server is unreachable, inventories are safely queued locally on the external drive and automatically synced once connectivity is restored (with a main-screen warning banner and manual sync trigger).
- **Automatic connectivity on static-IP networks:** when a workstation uses a manual static IP on a different subnet, `ApiConnectivitySession` provisions a temporary secondary IPv4 address in `ActiveStore` (`SkipAsSource`), binds API requests via `source_address`, and removes the temporary route on exit — leaving the client's persistent network settings untouched.
- **Responsive async Report Manager:** dark-mode interface with non-blocking background initialization, global search by asset tag/name, quick root switching (`Relatorios`, `Relatorios Permanentes`, and `Legado`), `.txt` viewer/editor, plus rename, move (files and folders), and delete operations.

### REST Server & Database (`server/`)
- **Express 5 + Helmet REST API:** endpoints for API/DB health checks, inventory ingestion, device provisioning, and remote file-manager actions backed by transactional PostgreSQL updates.
- **Automated daily archiving:** `archive-daily-reports.js` script using logical locking to consolidate daily reports into permanent storage.

### Operations & Build (`ops/`)
- **Server GUI Control Panel (`painel-shark-api.ps1`):** dark-themed WinForms utility to monitor API/PostgreSQL health, PIDs, and live logs, with `Start`, `Restart`, `Stop`, and `Refresh` controls.
- **Resilient supervisor (`start-shark-api.ps1`):** keeps the Node.js process alive with log rotation, PID tracking, and progressive failure backoff.

---

## Architecture

```mermaid
flowchart LR
    Client["SharkApp Desktop (Python / Tkinter)"]
    Diag["IT Diagnostic Tool (Hardware Collector)"]
    Queue["Offline Queue (Pendentes/)"]
    API["Shark Inventory API (Node.js / Express 5)"]
    DB[("PostgreSQL (inventory schema)")]
    Files[("Storage (Daily / Permanent / Legacy)")]
    Panel["Server Panel & Supervisor (PowerShell / WinForms)"]

    Client --> Diag
    Client <--> Queue
    Client <-->|"HTTP REST + x-api-key + x-device-id"| API
    API <--> DB
    API <--> Files
    Panel -->|"Start / Stop / Health / Logs"| API
```

---

## Security & Anti-Cloning Protection

- **Windows Credential Manager storage:** per-device credentials stored locally via `keyring` (no hardcoded API keys in client code).
- **Per-drive provisioning (`device.auth`):** sealed cryptographic envelope (`authEnvelope.js`) paired with hashed credentials in PostgreSQL.
- **TOFU Hardware Binding:** Trust-On-First-Use binding to the external drive's `volume_serial` (via `GetVolumeInformationW`, cached in memory) and `disk_serial_hash` (WMI), preventing unauthorized copying of executables across drives.
- **CLI Administration (`manage-devices.js`):** issue/revoke permanent activation codes, revoke per-machine credentials, and reset hardware bindings.
- **HTTP Hardening:** security headers via `helmet`, strict path traversal validation, and request payload limits.

---

## Tech Stack

- **Desktop / Diagnostics:** Python 3, Tkinter / CustomTkinter, `keyring`, `psutil`, `WMI`, `pywin32`, `ctypes`, PyInstaller.
- **Backend:** Node.js, Express 5, PostgreSQL (`pg`), Helmet, Dotenv.
- **Windows Operations:** PowerShell 5.1, Windows Forms, `Get-NetAdapter` / `New-NetIPAddress` (`ActiveStore`).

---

## Repository Structure

```text
shark-ws-github/
├── client/
│   ├── IT Diagnostic Tool/     # Hardware collectors, diagnostic engine, tests, and exporters
│   ├── api_client.py           # HTTP client, offline queue, temporary routing, and serial lookup
│   ├── configure_api_credential.py
│   ├── employee.example.json   # Sample technician/drive configuration
│   ├── requirements.txt
│   ├── shark.py                # Main Tkinter application + Report Manager
│   └── SharkWS.spec            # PyInstaller build specification
├── server/
│   ├── migrations/             # PostgreSQL schema migrations and example device seed
│   ├── scripts/                # Device management CLI, migration runner, and daily archiver
│   ├── .env.example            # Sample environment configuration
│   ├── authEnvelope.js
│   ├── db.js
│   ├── deviceAuth.js
│   ├── package.json
│   ├── provisioningRoutes.js
│   ├── reportManagerRoutes.js
│   └── server.js
├── ops/
│   ├── build_shark.example.ps1 # Sample build and SHA256-verified deployment script
│   ├── manage-shark-api.ps1    # Service status/start/stop/restart/logs CLI
│   ├── painel-shark-api.ps1    # Dark-mode WinForms server control panel
│   └── start-shark-api.ps1     # Node.js process supervisor
├── docs/
│   └── images/                 # Interface screenshots with sample data
├── .gitignore
└── LICENSE
```

---

## Getting Started (Development Environment)

### 1. Database & API (`server/`)
1. Create a PostgreSQL database (e.g. `shark_inventory`) and the `inventory` schema.
2. Copy the example environment file and configure your credentials:
   ```powershell
   cd server
   Copy-Item .env.example .env
   npm install
   npm run migrate
   npm start
   ```
3. To register a test device or generate a provisioning envelope, run `node scripts/manage-devices.js` without arguments to view available commands.

### 2. Desktop Client (`client/`)
1. Create a Python virtual environment, install dependencies, and create your local profile file:
   ```powershell
   cd client
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   Copy-Item employee.example.json employee.json
   ```
2. Launch the application with administrator privileges (required for system diagnostics and maintenance tasks):
   ```powershell
   python shark.py
   ```
3. To package a standalone executable (`dist\SharkWS.exe`), use `ops/build_shark.example.ps1 -NoDeploy`.

### 3. Server Panel (`ops/`)
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\painel-shark-api.ps1
```

---

## Authors and License

Developed by **Ryan Moore** and **Gabriel Fellipe**.  
Licensed under the [MIT](LICENSE) License.
