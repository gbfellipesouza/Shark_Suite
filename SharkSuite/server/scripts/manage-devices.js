"use strict";

require("dotenv").config({ path: require("path").join(__dirname, "..", ".env") });

const fs = require("fs/promises");
const path = require("path");
const pool = require("../db");
const { sealDeviceAuthEnvelope } = require("../authEnvelope");

const DEFAULT_API_BASE_URL = "http://127.0.0.1:3000";

function getBaseUrl() {
    const port = Number(process.env.PORT) || 3000;
    return process.env.SHARK_ADMIN_API_URL || `http://127.0.0.1:${port}`;
}

function getAdminKey() {
    if (!process.env.API_KEY) {
        throw new Error("API_KEY nao definida no .env do servidor.");
    }
    return process.env.API_KEY;
}

async function apiRequest(method, route, body = null) {
    const url = `${getBaseUrl()}${route}`;
    const headers = {
        Accept: "application/json",
        "x-api-key": getAdminKey()
    };
    const options = { method, headers };
    if (body !== null) {
        headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(body);
    }

    const res = await fetch(url, options);
    const text = await res.text();
    let data = {};
    try {
        data = text ? JSON.parse(text) : {};
    } catch {
        data = { raw: text };
    }

    if (!res.ok) {
        const msg = data.erro || data.mensagem || `HTTP ${res.status}`;
        const code = data.codigo ? `[${data.codigo}] ` : "";
        throw new Error(`${code}${msg} (HTTP ${res.status})`);
    }
    return data;
}

function parseFlags(args) {
    const positional = [];
    const flags = {};
    const booleanFlags = new Set([
        "--revoke-previous",
        "--replace",
        "--revoke-credentials",
        "--reset-binding",
        "--show-code"
    ]);
    for (let i = 0; i < args.length; i += 1) {
        const arg = args[i];
        if (booleanFlags.has(arg)) {
            flags[arg.slice(2)] = true;
        } else if (arg.startsWith("--")) {
            const key = arg.slice(2);
            const val = args[i + 1];
            if (val === undefined) {
                throw new Error(`Argumento faltando para ${arg}`);
            }
            flags[key] = val;
            i += 1;
        } else {
            positional.push(arg);
        }
    }
    return { positional, flags };
}

function printUsage() {
    console.log(`Uso: node scripts/manage-devices.js <comando> [opcoes]

Comandos de codigo permanente (padrao para os 12 HDs):
  issue-permanent-code <device_id> [--replace] [--revoke-credentials] [--reset-binding] [--notes "..."] [--write-auth-dir <pasta_Shark>] [--show-code]
  issue-all-permanent-codes <pasta_saida> [--api-url http://127.0.0.1:3000] [--replace]
  revoke-code <device_id> [--revoke-credentials] [--reason "..."]
  revoke-credentials <device_id> [--reason "..."]
  revoke-old-codes <device_id>
  deactivate <device_id> [--reason "..."]
  reset-hardware-binding <device_id> [--mode tofu|strict|off]
  activations <device_id>

Comandos gerais:
  list
  status <device_id>
  revoke <device_id> [--reason "..."]
  revoke-credential <device_id> <credential_id> [--reason "..."]
  reactivate <device_id>
  create-code <device_id> [--ttl <minutos>] [--revoke-previous] [--notes "..."] [--write-file <caminho/provisioning.json>]
  generate-hd-configs <pasta_saida> [--api-url http://127.0.0.1:3000]
`);
}

async function cmdList() {
    const data = await apiRequest("GET", "/api/devices");
    console.log(`Total de dispositivos: ${data.total}`);
    for (const d of data.dispositivos) {
        console.log(
            `- ${d.device_id} | func=${d.employee_name} | status=${d.status} | perm=${d.has_permanent_code ? "sim" : "nao"} | ativacoes=${d.permanent_code_activations} | maq_ativas=${d.active_credentials} | hw_bound=${d.hardware_bound ? "sim" : "nao"} (${d.hardware_binding_mode})`
        );
    }
}

async function cmdStatus(deviceId) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest("GET", `/api/devices/${encodeURIComponent(deviceId)}/status`);
    console.log(JSON.stringify(data, null, 2));
}

async function cmdActivations(deviceId) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest("GET", `/api/devices/${encodeURIComponent(deviceId)}/activations`);
    console.log(JSON.stringify(data, null, 2));
}

async function cmdIssuePermanentCode(deviceId, flags) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const payload = {
        replace_existing: Boolean(flags.replace),
        revoke_credentials: Boolean(flags["revoke-credentials"]),
        reset_hardware_binding: Boolean(flags["reset-binding"])
    };
    if (flags.notes) {
        payload.notes = flags.notes;
    }

    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/permanent-code`,
        payload
    );

    console.log("Codigo permanente emitido:");
    console.log(`  Dispositivo : ${data.device_id}`);
    console.log(`  Funcionario : ${data.employee_name}`);
    console.log(`  Prefixo     : ${data.code_prefix}`);
    console.log(`  ID Codigo   : ${data.code_id}`);

    if (flags["write-auth-dir"]) {
        const targetDir = path.resolve(flags["write-auth-dir"]);
        await fs.mkdir(targetDir, { recursive: true });
        const envelope = sealDeviceAuthEnvelope(
            data.device_id,
            data.employee_name,
            data.permanent_code
        );
        const outFile = path.join(targetDir, "device.auth");
        await fs.writeFile(outFile, envelope);
        console.log(`  Envelope selado gravado em: ${outFile}`);
    }

    if (flags["show-code"]) {
        console.log(`  Codigo      : ${data.permanent_code}`);
    } else if (!flags["write-auth-dir"]) {
        console.log("  Aviso: use --write-auth-dir <pasta_Shark> para gravar device.auth sem expor o codigo ou --show-code para exibi-lo.");
    }
}

async function cmdIssueAllPermanentCodes(outputDir, flags) {
    if (!outputDir) throw new Error("Informe a pasta de saida.");
    const apiBaseUrl = (flags["api-url"] || DEFAULT_API_BASE_URL).replace(/\/+$/, "");
    const resolvedDir = path.resolve(outputDir);
    const listData = await apiRequest("GET", "/api/devices");

    for (const dev of listData.dispositivos) {
        if (dev.status !== "active") {
            console.log(`Ignorado (status=${dev.status}): ${dev.device_id}`);
            continue;
        }

        const sharkDir = path.join(resolvedDir, dev.employee_name, "Shark");
        const relatoriosDir = path.join(resolvedDir, dev.employee_name, "Relatorios");
        await fs.mkdir(sharkDir, { recursive: true });
        await fs.mkdir(relatoriosDir, { recursive: true });

        await fs.writeFile(
            path.join(sharkDir, "employee.json"),
            JSON.stringify(
                {
                    employee_name: dev.employee_name,
                    device_id: dev.device_id,
                    api_base_url: apiBaseUrl
                },
                null,
                2
            ) + "\n",
            "utf8"
        );

        const issued = await apiRequest(
            "POST",
            `/api/devices/${encodeURIComponent(dev.device_id)}/permanent-code`,
            {
                replace_existing: Boolean(flags.replace),
                notes: "Emissao em lote para os 12 HDs"
            }
        );

        const envelope = sealDeviceAuthEnvelope(
            issued.device_id,
            issued.employee_name,
            issued.permanent_code
        );
        await fs.writeFile(path.join(sharkDir, "device.auth"), envelope);
        console.log(`OK: ${dev.employee_name} (${dev.device_id}) -> prefixo=${issued.code_prefix}`);
    }

    console.log(`Arquivos employee.json e device.auth gerados em: ${resolvedDir}`);
}

async function cmdRevokeCode(deviceId, flags) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/permanent-code/revoke`,
        {
            revoke_credentials: Boolean(flags["revoke-credentials"]),
            ...(flags.reason ? { reason: flags.reason } : {})
        }
    );
    console.log(JSON.stringify(data, null, 2));
}

async function cmdRevokeCredentials(deviceId, flags) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/credentials/revoke-all`,
        flags.reason ? { reason: flags.reason } : {}
    );
    console.log(JSON.stringify(data, null, 2));
}

async function cmdRevokeOldCodes(deviceId) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/one-time-codes/revoke-all`,
        {}
    );
    console.log(JSON.stringify(data, null, 2));
}

async function cmdDeactivate(deviceId, flags) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/deactivate`,
        flags.reason ? { reason: flags.reason } : {}
    );
    console.log(JSON.stringify(data, null, 2));
}

async function cmdResetHardwareBinding(deviceId, flags) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/hardware-binding/reset`,
        flags.mode ? { mode: flags.mode } : {}
    );
    console.log(JSON.stringify(data, null, 2));
}

async function cmdCreateCode(deviceId, flags) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const payload = {
        revoke_previous_credentials: Boolean(flags["revoke-previous"])
    };
    if (flags.ttl !== undefined) {
        payload.ttl_minutes = Number(flags.ttl);
    }
    if (flags.notes) {
        payload.notes = flags.notes;
    }

    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/provisioning-codes`,
        payload
    );

    console.log("Codigo de uso unico gerado:");
    console.log(`  Dispositivo : ${data.device_id}`);
    console.log(`  Funcionario : ${data.employee_name}`);
    console.log(`  Validade    : ${data.expires_at} (${data.ttl_minutes} min)`);
    console.log(`  Revogar ant.: ${data.revoke_previous_credentials}`);
    console.log(`  Codigo      : ${data.provisioning_code}`);

    if (flags["write-file"]) {
        const outPath = path.resolve(flags["write-file"]);
        await fs.mkdir(path.dirname(outPath), { recursive: true });
        const provPayload = {
            device_id: data.device_id,
            employee_name: data.employee_name,
            provisioning_code: data.provisioning_code,
            expires_at: data.expires_at
        };
        await fs.writeFile(outPath, JSON.stringify(provPayload, null, 2) + "\n", "utf8");
        console.log(`Arquivo provisioning.json gravado em: ${outPath}`);
    }
}

async function cmdRevoke(deviceId, flags) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/revoke`,
        flags.reason ? { reason: flags.reason } : {}
    );
    console.log(JSON.stringify(data, null, 2));
}

async function cmdRevokeCredential(deviceId, credentialId, flags) {
    if (!deviceId || !credentialId) {
        throw new Error("Informe <device_id> e <credential_id>.");
    }
    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/credentials/${encodeURIComponent(credentialId)}/revoke`,
        flags.reason ? { reason: flags.reason } : {}
    );
    console.log(JSON.stringify(data, null, 2));
}

async function cmdReactivate(deviceId) {
    if (!deviceId) throw new Error("Informe o device_id.");
    const data = await apiRequest(
        "POST",
        `/api/devices/${encodeURIComponent(deviceId)}/reactivate`,
        {}
    );
    console.log(JSON.stringify(data, null, 2));
}

async function cmdGenerateHdConfigs(outputDir, flags) {
    if (!outputDir) throw new Error("Informe a pasta de saida.");
    const apiBaseUrl = (flags["api-url"] || DEFAULT_API_BASE_URL).replace(/\/+$/, "");
    const resolvedDir = path.resolve(outputDir);

    const res = await pool.query(
        `SELECT device_id, employee_name
         FROM inventory.devices
         WHERE status = 'active'
         ORDER BY id ASC`
    );

    if (res.rowCount === 0) {
        throw new Error("Nenhum dispositivo ativo encontrado em inventory.devices.");
    }

    for (const row of res.rows) {
        const sharkDir = path.join(resolvedDir, row.employee_name, "Shark");
        const relatoriosDir = path.join(resolvedDir, row.employee_name, "Relatorios");
        await fs.mkdir(sharkDir, { recursive: true });
        await fs.mkdir(relatoriosDir, { recursive: true });

        const config = {
            employee_name: row.employee_name,
            device_id: row.device_id,
            api_base_url: apiBaseUrl
        };
        await fs.writeFile(
            path.join(sharkDir, "employee.json"),
            JSON.stringify(config, null, 2) + "\n",
            "utf8"
        );
    }

    console.log(`Geradas ${res.rowCount} configuracoes individuais em: ${resolvedDir}`);
}

async function main() {
    const [, , command, ...rest] = process.argv;
    if (!command || command === "--help" || command === "-h") {
        printUsage();
        return;
    }

    const { positional, flags } = parseFlags(rest);

    switch (command) {
        case "list":
            await cmdList();
            break;
        case "status":
            await cmdStatus(positional[0]);
            break;
        case "activations":
            await cmdActivations(positional[0]);
            break;
        case "issue-permanent-code":
            await cmdIssuePermanentCode(positional[0], flags);
            break;
        case "issue-all-permanent-codes":
            await cmdIssueAllPermanentCodes(positional[0], flags);
            break;
        case "revoke-code":
            await cmdRevokeCode(positional[0], flags);
            break;
        case "revoke-credentials":
            await cmdRevokeCredentials(positional[0], flags);
            break;
        case "revoke-old-codes":
            await cmdRevokeOldCodes(positional[0]);
            break;
        case "deactivate":
            await cmdDeactivate(positional[0], flags);
            break;
        case "reset-hardware-binding":
            await cmdResetHardwareBinding(positional[0], flags);
            break;
        case "create-code":
            await cmdCreateCode(positional[0], flags);
            break;
        case "revoke":
            await cmdRevoke(positional[0], flags);
            break;
        case "revoke-credential":
            await cmdRevokeCredential(positional[0], positional[1], flags);
            break;
        case "reactivate":
            await cmdReactivate(positional[0]);
            break;
        case "generate-hd-configs":
            await cmdGenerateHdConfigs(positional[0], flags);
            break;
        default:
            printUsage();
            throw new Error(`Comando desconhecido: ${command}`);
    }
}

main()
    .then(async () => {
        await pool.end();
    })
    .catch(async (err) => {
        console.error("Erro:", err.message);
        await pool.end().catch(() => {});
        process.exit(1);
    });
