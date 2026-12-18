# SharkApp — Suíte de Diagnóstico, Inventário e Gestão de Relatórios

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-Express%205-339933?logo=nodedotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Storage%20%26%20Auth-4169E1?logo=postgresql&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

**Idioma:** Português (BR) | [English](README.en.md)

**SharkApp** é uma suíte corporativa desktop e cliente-servidor desenvolvida para equipes técnicas de TI em campo executarem **manutenção automatizada**, **diagnóstico e inventário completo de hardware**, **envio resiliente para API central** (com fila offline e roteamento temporário de rede) e **gerenciamento remoto de relatórios**.

> **Nota sobre esta versão pública:** este repositório contém o código sanitizado para fins de portfólio e estudo arquitetural. Chaves, arquivos de credenciais, perfis de produção, IPs internos e utilitários restritos ao ambiente interno foram removidos ou substituídos por exemplos genéricos.

---

## Interface

### Menu Principal (`SharkApp`)
![Menu Principal do SharkApp](docs/images/01-main-menu.png)

### Gerenciador de Relatórios
![Gerenciador de Relatórios](docs/images/02-report-manager.png)

### Painel Gráfico do Servidor (`SHARK-API`)
![Painel de Controle da API](docs/images/03-server-panel.png)

---

## Principais Funcionalidades

### Cliente Desktop (`client/`)
- **Ferramentas de campo em 1 clique:** leitura de chave OEM na BIOS, atualização de pacotes via `winget`, reparo de imagem/sistema (`DISM` + `sfc /scannow`), verificação de disco (`chkdsk`), diagnóstico/reset de rede e abertura de utilitários avançados.
- **Inventário de hardware automatizado:** coleta detalhada de CPU, memória, armazenamento, placa-mãe, rede e identificadores do sistema com exportação e envio direto para a API.
- **Controle de duplicidade (`IATR`):** identifica automaticamente quando um código de ativo já existe nos relatórios diários ou permanentes e solicita confirmação explícita para registro como clone.
- **Resiliência Offline-First (`Pendentes/`):** quando o servidor não está acessível, o inventário é salvo localmente em fila criptografada/estruturada e sincronizado automaticamente ao detectar conexão (com banner de alerta na tela inicial e botão de sincronização manual).
- **Conectividade automática em redes com IP estático:** quando a estação está em outra sub-rede com Ethernet estática, a `ApiConnectivitySession` adiciona um IPv4 secundário temporário em `ActiveStore` (`SkipAsSource`), realiza as requisições autenticadas via `source_address` e remove a rota automaticamente ao encerrar — sem alterar a configuração persistente do cliente.
- **Gerenciador de Relatórios assíncrono:** interface dark mode responsiva com abertura não-bloqueante em background, busca global por IATR/nome, acesso direto às raízes `Relatorios`, `Relatorios Permanentes` e `Legado`, visualização/edição de `.txt`, além de renomear, mover (arquivos e pastas) e remover itens.

### Servidor REST & Banco (`server/`)
- **API REST em Express 5 + Helmet:** endpoints para saúde da API/banco, ingestão de inventários, provisionamento de dispositivos e operações no gerenciador de arquivos com atualização transacional no PostgreSQL.
- **Arquivamento diário automático:** script `archive-daily-reports.js` com lock lógico para consolidar relatórios diários no repositório permanente.

### Operação & Build (`ops/`)
- **Painel gráfico do servidor (`painel-shark-api.ps1`):** interface WinForms em tema escuro para acompanhar status de API/PostgreSQL, PIDs e logs em tempo real, com botões de `Ligar`, `Reiniciar`, `Desligar` e `Atualizar`.
- **Supervisor resiliente (`start-shark-api.ps1`):** mantém o processo Node.js ativo com rotação de logs, PID file e backoff progressivo em caso de falha.

---

## Arquitetura

```mermaid
flowchart LR
    Client["SharkApp Desktop (Python / Tkinter)"]
    Diag["IT Diagnostic Tool (Coleta Hardware)"]
    Queue["Fila Offline (Pendentes/)"]
    API["Shark Inventory API (Node.js / Express 5)"]
    DB[("PostgreSQL (inventory schema)")]
    Files[("Storage (Relatorios / Permanentes / Legado)")]
    Panel["Painel & Supervisor (PowerShell / WinForms)"]

    Client --> Diag
    Client <--> Queue
    Client <-->|"HTTP REST + x-api-key + x-device-id"| API
    API <--> DB
    API <--> Files
    Panel -->|"Start / Stop / Health / Logs"| API
```

---

## Segurança e Controle Anti-Clonagem

- **Credenciais no Windows Credential Manager:** segredos por dispositivo armazenados localmente via `keyring` (sem API keys hardcoded no código).
- **Provisionamento individual por HD (`device.auth`):** envelope criptográfico selado (`authEnvelope.js`) e tokens com hash armazenado no PostgreSQL.
- **Hardware Binding (TOFU):** vinculação automática no primeiro uso ao `volume_serial` (via `GetVolumeInformationW`, com cache em memória) e `disk_serial_hash` (WMI) da unidade externa, bloqueando cópias não autorizadas do executável entre HDs.
- **Administração por CLI (`manage-devices.js`):** emissão/revogação de códigos permanentes, revogação de credenciais por máquina e reset de hardware binding.
- **Hardening HTTP:** cabeçalhos de segurança com `helmet`, validação estrita de caminhos (prevenção de path traversal) e limites de payload.

---

## Stack Tecnológica

- **Desktop / Coleta:** Python 3, Tkinter / CustomTkinter, `keyring`, `psutil`, `WMI`, `pywin32`, `ctypes`, PyInstaller.
- **Backend:** Node.js, Express 5, PostgreSQL (`pg`), Helmet, Dotenv.
- **Operação Windows:** PowerShell 5.1, Windows Forms, `Get-NetAdapter` / `New-NetIPAddress` (`ActiveStore`).

---

## Estrutura do Repositório

```text
shark-ws-github/
├── client/
│   ├── IT Diagnostic Tool/     # Módulos coletores, diagnóstico, testes e exportadores
│   ├── api_client.py           # Cliente HTTP, fila offline, conectividade temporária e serial
│   ├── configure_api_credential.py
│   ├── employee.example.json   # Modelo de configuração do dispositivo/HD
│   ├── requirements.txt
│   ├── shark.py                # Aplicação principal Tkinter + Gerenciador de Relatórios
│   └── SharkWS.spec            # Configuração de empacotamento PyInstaller
├── server/
│   ├── migrations/             # SQL de criação das tabelas de dispositivos e seeds de exemplo
│   ├── scripts/                # CLI de gestão de dispositivos, migrations e arquivamento diário
│   ├── .env.example            # Variáveis de ambiente de exemplo
│   ├── authEnvelope.js
│   ├── db.js
│   ├── deviceAuth.js
│   ├── package.json
│   ├── provisioningRoutes.js
│   ├── reportManagerRoutes.js
│   └── server.js
├── ops/
│   ├── build_shark.example.ps1 # Script exemplo de validação, build e deploy com hash SHA256
│   ├── manage-shark-api.ps1    # CLI de status/start/stop/restart/logs
│   ├── painel-shark-api.ps1    # Painel visual WinForms em dark mode
│   └── start-shark-api.ps1     # Supervisor de execução do servidor Node.js
├── docs/
│   └── images/                 # Capturas ilustrativas da interface (dados fictícios)
├── .gitignore
└── LICENSE
```

---

## Como Configurar e Rodar (Ambiente de Desenvolvimento)

### 1. Banco de dados e API (`server/`)
1. Crie um banco PostgreSQL (por exemplo, `shark_inventory`) e o schema `inventory`.
2. Copie o arquivo de exemplo e ajuste suas variáveis:
   ```powershell
   cd server
   Copy-Item .env.example .env
   npm install
   npm run migrate
   npm start
   ```
3. Para cadastrar um dispositivo de teste ou gerar envelope de provisionamento, utilize `node scripts/manage-devices.js` (consulte as opções executando o script sem argumentos).

### 2. Cliente Desktop (`client/`)
1. Crie um ambiente virtual Python, instale as dependências e configure o arquivo de perfil local:
   ```powershell
   cd client
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   Copy-Item employee.example.json employee.json
   ```
2. Execute a aplicação com privilégios de administrador (necessários para comandos de sistema e diagnóstico):
   ```powershell
   python shark.py
   ```
3. Para gerar o executável único (`dist\SharkWS.exe`), utilize o exemplo em `ops/build_shark.example.ps1 -NoDeploy`.

### 3. Painel do Servidor (`ops/`)
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\painel-shark-api.ps1
```

---

## Autores e Licença

Desenvolvido por **Ryan Moore** e **Gabriel Fellipe**.  
Distribuído sob a licença [MIT](LICENSE).
