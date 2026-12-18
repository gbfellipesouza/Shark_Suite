
require("dotenv").config();

const express = require("express");
const helmet = require("helmet");
const pool = require("./db");
const fs = require("fs/promises");
const path = require("path");
const { randomUUID } = require("crypto");

const {
    createAuthenticateApi,
    isMasterKeyAllowedForInventory
} = require("./deviceAuth");

const { createProvisioningRouter } = require("./provisioningRoutes");

const {
    createReportManagerRouter
} = require("./reportManagerRoutes");

const app = express();

const PORT = Number(process.env.PORT) || 3000;

const EMPLOYEES = [
    "Tecnico01",
    "Tecnico02",
    "Tecnico03"
];

const MONTHS = [
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro"
];

app.use(helmet());
app.use(express.json({ limit: "12mb" }));

app.use("/api/assets", express.text({
    type: "text/plain",
    limit: "10mb"
}));

// --------------------------------------------------
// AUTENTICAÇÃO
// --------------------------------------------------

const authenticateApi = createAuthenticateApi(pool, {
    allowMasterKeyFn: () => true
});

const authenticateInventoryApi = createAuthenticateApi(pool, {
    allowMasterKeyFn: isMasterKeyAllowedForInventory
});

// --------------------------------------------------
// LOG DE REQUISIÇÕES
// --------------------------------------------------

app.use((req, res, next) => {
    console.log("\n--- REQUISICAO RECEBIDA ---");
    console.log("Metodo:", req.method);
    console.log("URL:", req.url);
    console.log("Content-Type:", req.headers["content-type"]);

    res.on("finish", () => {
        console.log("Status HTTP:", res.statusCode);
    });

    next();
});

// --------------------------------------------------
// FUNÇÕES AUXILIARES
// --------------------------------------------------

// Gera os dados de data no fuso horário de São Paulo.
function getBrazilDateParts() {
    const parts = new Intl.DateTimeFormat("en-CA", {
        timeZone: "America/Sao_Paulo",
        year: "numeric",
        month: "2-digit",
        day: "2-digit"
    }).formatToParts(new Date());

    const values = {};

    for (const part of parts) {
        values[part.type] = part.value;
    }

    const year = values.year;
    const monthNumber = Number(values.month);
    const day = Number(values.day);

    return {
        year,
        month: MONTHS[monthNumber - 1],
        date: `${day}.${values.month}.${year}`
    };
}

// Impede caracteres inválidos em nomes de pastas do Windows.
function sanitizePathSegment(value) {
    let segment = String(value)
        .trim()
        .replace(/[<>:"/\\|?*\x00-\x1F]/g, "_")
        .replace(/[. ]+$/g, "");

    if (!segment || segment === "." || segment === "..") {
        throw new Error("Nome inválido para criação de diretório.");
    }

    // Evita nomes reservados do Windows.
    if (/^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i.test(segment)) {
        segment = `_${segment}`;
    }

    return segment.slice(0, 150);
}

// Cria a estrutura de diretórios do relatório.
function buildReportDirectory({
    employeeName,
    clientName,
    iatr,
    isClone
}) {
    const dateParts = getBrazilDateParts();

    const employeeFolder = sanitizePathSegment(employeeName);
    const clientFolder = sanitizePathSegment(clientName);

    const directoryParts = [
        process.env.REPORTS_DIR,
        employeeFolder,
        dateParts.year,
        dateParts.month,
        dateParts.date,
        clientFolder
    ];

    if (isClone) {
        directoryParts.push("Clonados");
    }

    directoryParts.push(iatr);

    return path.join(...directoryParts);
}

// --------------------------------------------------
// ROTAS INICIAIS
// --------------------------------------------------

app.get("/", (req, res) => {
    res.json({
        sistema: "SHARK-API",
        aplicacao: "Shark Inventory API",
        status: "online"
    });
});

app.get("/api/health", (req, res) => {
    res.json({
        status: "online",
        servidor: "SHARK-API"
    });
});

app.get("/api/db-health", async (req, res) => {
    try {
        const result = await pool.query(`
            SELECT
                current_database() AS banco,
                current_user AS usuario,
                NOW() AS horario
        `);

        res.json({
            status: "conectado",
            banco: result.rows[0].banco,
            usuario: result.rows[0].usuario,
            horario: result.rows[0].horario
        });

    } catch (error) {
        console.error("Erro no banco:", error.message);

        res.status(500).json({
            status: "erro",
            mensagem: "Não foi possível conectar ao banco."
        });
    }
});

// --------------------------------------------------
// PROVISIONAMENTO DE DISPOSITIVOS
// --------------------------------------------------

app.use("/api/devices", createProvisioningRouter({
    pool,
    employees: EMPLOYEES
}));

// --------------------------------------------------
// GERENCIADOR DE RELATÓRIOS — ETAPA 9
// --------------------------------------------------

app.use(
    "/api/reports",
    createReportManagerRouter({
        pool,
        authenticateApi
    })
);

// --------------------------------------------------
// LISTAR EQUIPAMENTOS
// --------------------------------------------------

app.get("/api/assets", async (req, res) => {
    try {
        const result = await pool.query(`
            SELECT
                id,
                iatr,
                client_id,
                computer_name,
                created_at
            FROM inventory.assets
            ORDER BY id DESC
        `);

        res.json({
            total: result.rowCount,
            equipamentos: result.rows
        });

    } catch (error) {
        console.error("Erro ao consultar equipamentos:", error.message);

        res.status(500).json({
            erro: "Não foi possível consultar os equipamentos."
        });
    }
});

// --------------------------------------------------
// RECEBER E ARMAZENAR INVENTÁRIO
// --------------------------------------------------

app.post("/api/assets/:iatr/inventories", authenticateInventoryApi, async (req, res) => {
    let filePath = null;
    let dbClient = null;
    let transactionStarted = false;

    try {
        const { iatr } = req.params;

        const isText = typeof req.body === "string";

        const reportContent = isText
            ? req.body
            : req.body?.report_content;

        const computerName = isText
            ? req.get("x-computer-name")
            : req.body?.computer_name;

        const clientName = isText
            ? req.get("x-client-name")
            : req.body?.client_name;

        const employeeName = isText
            ? req.get("x-employee-name")
            : req.body?.employee_name;

        const allowClone = isText
            ? req.get("x-allow-clone") === "true"
            : req.body?.allow_clone === true;

        // Validar IATR.
        if (!/^[0-9]{1,20}$/.test(iatr)) {
            return res.status(400).json({
                erro: "IATR inválido."
            });
        }

        // Validar conteúdo do relatório.
        if (
            typeof reportContent !== "string" ||
            reportContent.trim().length === 0
        ) {
            return res.status(400).json({
                erro: "O conteúdo do relatório está vazio."
            });
        }

        if (Buffer.byteLength(reportContent, "utf8") > 10 * 1024 * 1024) {
            return res.status(413).json({
                erro: "O relatório ultrapassa o limite permitido."
            });
        }

        // Validar cliente.
        if (
            typeof clientName !== "string" ||
            !clientName.trim() ||
            clientName.trim().length > 150
        ) {
            return res.status(400).json({
                erro: "O nome do cliente é obrigatório e deve ter até 150 caracteres."
            });
        }

        // Validar computador.
        if (
            typeof computerName !== "string" ||
            !computerName.trim() ||
            computerName.trim().length > 150
        ) {
            return res.status(400).json({
                erro: "O nome do computador é obrigatório e deve ter até 150 caracteres."
            });
        }

        // Validar funcionário.
        if (
            typeof employeeName !== "string" ||
            !EMPLOYEES.includes(employeeName)
        ) {
            return res.status(400).json({
                erro: "Funcionário inválido ou não autorizado.",
                funcionarios_permitidos: EMPLOYEES
            });
        }

        if (req.auth?.type === "device" && req.auth.employeeName !== employeeName) {
            return res.status(403).json({
                codigo: "EMPLOYEE_MISMATCH",
                erro: "A credencial deste dispositivo não corresponde ao funcionário informado."
            });
        }

        // Validar configuração do diretório.
        if (!process.env.REPORTS_DIR) {
            return res.status(500).json({
                erro: "O diretório de relatórios não está configurado no servidor."
            });
        }

        const isDonation = iatr === "000000";

        dbClient = await pool.connect();

        await dbClient.query("BEGIN");
        transactionStarted = true;

        // Impede duas operações simultâneas no mesmo IATR.
        await dbClient.query(
            `SELECT pg_advisory_xact_lock(
                hashtext('inventory.assets.iatr'),
                hashtext($1)
            )`,
            [iatr]
        );

        // Verificar se o equipamento já existe.
        const existingAsset = await dbClient.query(
            `SELECT id, iatr, computer_name, client_id
             FROM inventory.assets
             WHERE iatr = $1
             LIMIT 1`,
            [iatr]
        );

        const isDuplicate = existingAsset.rowCount > 0 && !isDonation;
        const isClone = isDuplicate && allowClone;

        // Solicitar confirmação de duplicidade.
        if (isDuplicate && !allowClone) {
            await dbClient.query("ROLLBACK");
            transactionStarted = false;

            return res.status(409).json({
                codigo: "IATR_DUPLICADO",
                iatr,
                mensagem: "Este IATR já existe. Confirme se deseja inventariar novamente. O novo relatório será armazenado em Clonados."
            });
        }

        // Procurar cliente ou cadastrá-lo.
        const existingClient = await dbClient.query(
            `SELECT id
             FROM inventory.clients
             WHERE LOWER(name) = LOWER($1)
             LIMIT 1`,
            [clientName.trim()]
        );

        let clientId;

        if (existingClient.rowCount > 0) {
            clientId = existingClient.rows[0].id;

        } else {
            const newClient = await dbClient.query(
                `INSERT INTO inventory.clients (name)
                 VALUES ($1)
                 RETURNING id`,
                [clientName.trim()]
            );

            clientId = newClient.rows[0].id;
        }

        // Localizar ou cadastrar equipamento.
        let asset;

        if (existingAsset.rowCount > 0) {
            // Não altera o cadastro original do equipamento.
            asset = existingAsset.rows[0];

        } else {
            const newAsset = await dbClient.query(
                `INSERT INTO inventory.assets
                    (iatr, computer_name, client_id)
                 VALUES ($1, $2, $3)
                 RETURNING id, iatr, computer_name, client_id`,
                [
                    iatr,
                    computerName.trim(),
                    clientId
                ]
            );

            asset = newAsset.rows[0];
        }

        // Montar a estrutura de pastas.
        const reportDir = buildReportDirectory({
            employeeName,
            clientName: clientName.trim(),
            iatr,
            isClone
        });

        await fs.mkdir(reportDir, { recursive: true });

        // Normais usam o IATR; clones mant?m nomes exclusivos.
        const filename = isClone
            ? `inventario_${iatr}_${Date.now()}_${randomUUID()}.txt`
            : `${iatr}.txt`;

        filePath = path.join(reportDir, filename);

        // Criar arquivo sem permitir sobrescrita.
        await fs.writeFile(filePath, reportContent, {
            encoding: "utf8",
            flag: "wx"
        });

        // Registrar relatório no PostgreSQL.
        const inventory = await dbClient.query(
            `INSERT INTO inventory.inventories
                (
                    asset_id,
                    report_filename,
                    report_path,
                    report_content,
                    is_clone,
                    employee_name
                )
             VALUES ($1, $2, $3, $4, $5, $6)
             RETURNING id, collected_at, is_clone, employee_name`,
            [
                asset.id,
                filename,
                filePath,
                reportContent,
                isClone,
                employeeName
            ]
        );

        await dbClient.query("COMMIT");
        transactionStarted = false;

        // A transação foi concluída. Não remover o arquivo.
        const savedFilePath = filePath;
        filePath = null;

        console.log("Relatório armazenado:", savedFilePath);
        console.log("Funcionário:", employeeName);
        console.log("IATR:", iatr);
        console.log("Clone:", isClone);

        return res.status(201).json({
            mensagem: isClone
                ? "Relatório clonado recebido e armazenado com sucesso!"
                : "Relatório recebido e armazenado com sucesso!",

            equipamento: asset,

            relatorio: {
                id: inventory.rows[0].id,
                nome: filename,
                caminho: savedFilePath,
                recebido_em: inventory.rows[0].collected_at,
                is_clone: inventory.rows[0].is_clone,
                funcionario: inventory.rows[0].employee_name
            }
        });

    } catch (error) {
        if (dbClient && transactionStarted) {
            await dbClient.query("ROLLBACK").catch(() => { });
            transactionStarted = false;
        }

        // Se houve falha antes do COMMIT, remover o arquivo criado.
        if (filePath) {
            await fs.unlink(filePath).catch(() => { });
        }

        console.error("Erro ao armazenar relatório:", error.message);

        return res.status(500).json({
            erro: "Não foi possível armazenar o relatório."
        });

    } finally {
        if (dbClient) {
            dbClient.release();
        }
    }
});

// --------------------------------------------------
// LISTAR CLIENTES
// --------------------------------------------------

app.get("/api/clients", async (req, res) => {
    try {
        const result = await pool.query(`
            SELECT id, name, created_at
            FROM inventory.clients
            ORDER BY id DESC
        `);

        res.json({
            total: result.rowCount,
            clientes: result.rows
        });

    } catch (error) {
        console.error("Erro ao consultar clientes:", error.message);

        res.status(500).json({
            erro: "Não foi possível consultar os clientes."
        });
    }
});

// --------------------------------------------------
// CADASTRAR CLIENTE
// --------------------------------------------------

app.post("/api/clients", authenticateApi, async (req, res) => {
    try {
        const { name } = req.body;

        if (
            typeof name !== "string" ||
            !name.trim() ||
            name.trim().length > 150
        ) {
            return res.status(400).json({
                erro: "Informe um nome de cliente válido."
            });
        }

        const result = await pool.query(
            `INSERT INTO inventory.clients (name)
             VALUES ($1)
             RETURNING id, name, created_at`,
            [name.trim()]
        );

        res.status(201).json({
            mensagem: "Cliente cadastrado com sucesso!",
            cliente: result.rows[0]
        });

    } catch (error) {
        console.error("Erro ao cadastrar cliente:", error.message);

        res.status(500).json({
            erro: "Não foi possível cadastrar o cliente."
        });
    }
});

// --------------------------------------------------
// ASSOCIAR EQUIPAMENTO A CLIENTE
// --------------------------------------------------

app.put("/api/assets/:iatr/client", authenticateApi, async (req, res) => {
    try {
        const { iatr } = req.params;
        const { client_id } = req.body;

        if (!/^[0-9]{1,20}$/.test(iatr)) {
            return res.status(400).json({
                erro: "IATR inválido."
            });
        }

        if (!Number.isInteger(Number(client_id)) || Number(client_id) <= 0) {
            return res.status(400).json({
                erro: "ID do cliente inválido."
            });
        }

        const result = await pool.query(
            `UPDATE inventory.assets
             SET client_id = $1
             WHERE iatr = $2
             RETURNING id, iatr, computer_name, client_id`,
            [Number(client_id), iatr]
        );

        if (result.rowCount === 0) {
            return res.status(404).json({
                erro: "Equipamento não encontrado."
            });
        }

        res.json({
            mensagem: "Equipamento associado ao cliente com sucesso!",
            equipamento: result.rows[0]
        });

    } catch (error) {
        console.error("Erro ao associar equipamento:", error.message);

        res.status(500).json({
            erro: "Não foi possível associar o equipamento."
        });
    }
});

// --------------------------------------------------
// CONSULTAR EQUIPAMENTOS DE UM CLIENTE
// --------------------------------------------------

app.get("/api/clients/:id/assets", async (req, res) => {
    try {
        const clientId = Number(req.params.id);

        if (!Number.isInteger(clientId) || clientId <= 0) {
            return res.status(400).json({
                erro: "ID do cliente inválido."
            });
        }

        const client = await pool.query(
            `SELECT id, name
             FROM inventory.clients
             WHERE id = $1`,
            [clientId]
        );

        if (client.rowCount === 0) {
            return res.status(404).json({
                erro: "Cliente não encontrado."
            });
        }

        const assets = await pool.query(
            `SELECT id, iatr, computer_name, created_at
             FROM inventory.assets
             WHERE client_id = $1
             ORDER BY id DESC`,
            [clientId]
        );

        res.json({
            cliente: client.rows[0].name,
            total_equipamentos: assets.rowCount,
            equipamentos: assets.rows
        });

    } catch (error) {
        console.error(
            "Erro ao consultar equipamentos do cliente:",
            error.message
        );

        res.status(500).json({
            erro: "Não foi possível consultar os equipamentos."
        });
    }
});

// --------------------------------------------------
// CONSULTAR HISTÓRICO DE INVENTÁRIOS
// --------------------------------------------------

app.get("/api/assets/:iatr/inventories", authenticateApi, async (req, res) => {
    try {
        const { iatr } = req.params;

        if (!/^[0-9]{1,20}$/.test(iatr)) {
            return res.status(400).json({
                erro: "IATR inválido."
            });
        }

        // Localizar equipamento pelo IATR.
        const asset = await pool.query(
            `SELECT id, iatr, computer_name
             FROM inventory.assets
             WHERE iatr = $1
             LIMIT 1`,
            [iatr]
        );

        if (asset.rowCount === 0) {
            return res.status(404).json({
                erro: "Equipamento não encontrado."
            });
        }

        // Consultar somente os cinco campos necessários.
        const inventories = await pool.query(
            `SELECT
                ROW_NUMBER() OVER (
                    ORDER BY collected_at DESC NULLS LAST, id DESC
                ) AS index,
                id,
                employee_name AS funcionario,
                collected_at AS data,
                created_at AS criado_em
             FROM inventory.inventories
             WHERE asset_id = $1
                AND id NOT IN (9, 10)
                AND (
                    $2::boolean = false
                    OR employee_name = $3
                )
             ORDER BY
                collected_at DESC NULLS LAST,
                id DESC`,
            [
                asset.rows[0].id,
                req.auth?.type === "device",
                req.auth?.employeeName ?? null
            ]
        );

        return res.json({
            equipamento: asset.rows[0],
            total_relatorios: inventories.rowCount,
            relatorios: inventories.rows
        });

    } catch (error) {
        console.error(
            "Erro ao consultar histórico:",
            error.message
        );

        return res.status(500).json({
            erro: "Não foi possível consultar o histórico."
        });
    }
});

// --------------------------------------------------
// INICIAR SERVIDOR
// --------------------------------------------------

const server = app.listen(PORT, "0.0.0.0", () => {
    console.log(`Servidor iniciado em http://127.0.0.1:${PORT}`);
});

server.on("clientError", (error, socket) => {
    console.error("\n--- ERRO NO PARSER HTTP ---");
    console.error("Código:", error.code);
    console.error("Mensagem:", error.message);

    if (socket.writable) {
        socket.end(
            "HTTP/1.1 400 Bad Request\r\n" +
            "Connection: close\r\n\r\n"
        );
    }
});
