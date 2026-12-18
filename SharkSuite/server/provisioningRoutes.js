"use strict";

const express = require("express");
const {
    sha256Hex,
    normalizeProvisioningCode,
    isValidDeviceId,
    normalizeVolumeSerial,
    normalizeHexHash,
    normalizeMachineFingerprint,
    generateProvisioningCode,
    generatePermanentHdCode,
    generateDeviceToken,
    getClientIp,
    logAuditEvent,
    createProvisionRateLimiter,
    createActivationThrottle,
    authenticateAdmin,
    createAuthenticateApi
} = require("./deviceAuth");

const MIN_TTL_MINUTES = 5;
const MAX_TTL_MINUTES = 7 * 24 * 60; // 10080 (7 dias)
const DEFAULT_TTL_MINUTES = 24 * 60; // 1440 (24 horas)
const ALLOWED_BINDING_MODES = new Set(["tofu", "strict", "off"]);

function maskVolumeSerial(serial) {
    if (!serial) {
        return null;
    }
    if (serial.length <= 4) {
        return "****";
    }
    return `****${serial.slice(-4)}`;
}

function createProvisioningRouter({ pool, employees }) {
    const router = express.Router();
    const rateLimiter = createProvisionRateLimiter({ maxAttempts: 10, windowMs: 15 * 60 * 1000 });
    const activationThrottle = createActivationThrottle({
        maxPerWindow: Number(process.env.PROVISION_MAX_ACTIVATIONS_PER_HOUR) || 60,
        windowMs: 60 * 60 * 1000
    });
    const authenticateDeviceOnly = createAuthenticateApi(pool, { allowMasterKey: false });

    router.use((req, res, next) => {
        res.set("Cache-Control", "no-store");
        res.set("Pragma", "no-cache");
        next();
    });

    // --------------------------------------------------
    // PROVISIONAMENTO DO DISPOSITIVO (PERMANENTE OU LEGADO USO UNICO)
    // --------------------------------------------------
    router.post("/provision", async (req, res) => {
        const clientIp = getClientIp(req);
        const rawDeviceId = typeof req.body?.device_id === "string" ? req.body.device_id.trim() : "";
        const rawEmployee = typeof req.body?.employee_name === "string" ? req.body.employee_name.trim() : "";
        const normalizedCode = normalizeProvisioningCode(req.body?.provisioning_code);
        const rawMachineName = typeof req.body?.machine_name === "string" ? req.body.machine_name.trim() : null;
        const machineFingerprint = normalizeMachineFingerprint(req.body?.machine_fingerprint);
        const hdVolumeSerial = normalizeVolumeSerial(req.body?.hd_volume_serial);
        const hdDiskSerialHash = normalizeHexHash(req.body?.hd_disk_serial_hash);

        if (!isValidDeviceId(rawDeviceId)) {
            return res.status(400).json({
                codigo: "INVALID_DEVICE_ID",
                erro: "Identificador de dispositivo (device_id) invalido."
            });
        }

        if (!employees.includes(rawEmployee)) {
            return res.status(400).json({
                codigo: "INVALID_EMPLOYEE",
                erro: "Funcionario invalido ou nao cadastrado."
            });
        }

        if (!normalizedCode || normalizedCode.length < 8 || normalizedCode.length > 128) {
            return res.status(400).json({
                codigo: "INVALID_PROVISIONING_CODE",
                erro: "Codigo de provisionamento ausente ou em formato invalido."
            });
        }

        if (rawMachineName && rawMachineName.length > 150) {
            return res.status(400).json({
                codigo: "INVALID_MACHINE_NAME",
                erro: "Nome da maquina excede o limite de 150 caracteres."
            });
        }

        const rateKeys = [
            clientIp ? `ip:${clientIp}` : null,
            `dev:${rawDeviceId}`
        ];

        const blockedMs = rateLimiter.isBlocked(rateKeys);
        if (blockedMs > 0) {
            return res.status(429).json({
                codigo: "PROVISION_RATE_LIMITED",
                erro: "Muitas tentativas de provisionamento invalidas. Aguarde alguns minutos antes de tentar novamente.",
                retry_after_seconds: Math.ceil(blockedMs / 1000)
            });
        }

        let dbClient = null;
        let transactionStarted = false;

        try {
            dbClient = await pool.connect();
            await dbClient.query("BEGIN");
            transactionStarted = true;

            const deviceRes = await dbClient.query(
                `SELECT
                    id,
                    device_id,
                    employee_name,
                    status,
                    bound_volume_serial,
                    bound_disk_serial_hash,
                    hardware_binding_mode
                 FROM inventory.devices
                 WHERE device_id = $1
                 FOR UPDATE`,
                [rawDeviceId]
            );

            if (deviceRes.rowCount === 0) {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                rateLimiter.recordFailure(rateKeys);
                await logAuditEvent(pool, {
                    eventType: "PROVISION_REJECTED",
                    deviceId: rawDeviceId,
                    employeeName: rawEmployee,
                    machineName: rawMachineName,
                    ipAddress: clientIp,
                    details: { reason: "DEVICE_NOT_AUTHORIZED" }
                });
                return res.status(403).json({
                    codigo: "DEVICE_NOT_AUTHORIZED",
                    erro: "Dispositivo nao autorizado ou nao cadastrado."
                });
            }

            const device = deviceRes.rows[0];

            if (device.status === "disabled") {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                rateLimiter.recordFailure(rateKeys);
                await logAuditEvent(pool, {
                    eventType: "PROVISION_REJECTED",
                    deviceId: device.device_id,
                    employeeName: rawEmployee,
                    machineName: rawMachineName,
                    ipAddress: clientIp,
                    details: { reason: "DEVICE_DISABLED" }
                });
                return res.status(403).json({
                    codigo: "DEVICE_DISABLED",
                    erro: "Este HD esta temporariamente desativado. Contate o administrador."
                });
            }

            if (device.status !== "active") {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                rateLimiter.recordFailure(rateKeys);
                await logAuditEvent(pool, {
                    eventType: "PROVISION_REJECTED",
                    deviceId: device.device_id,
                    employeeName: rawEmployee,
                    machineName: rawMachineName,
                    ipAddress: clientIp,
                    details: { reason: "DEVICE_REVOKED" }
                });
                return res.status(403).json({
                    codigo: "DEVICE_REVOKED",
                    erro: "Este dispositivo foi revogado. Contate o administrador."
                });
            }

            if (device.employee_name !== rawEmployee) {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                rateLimiter.recordFailure(rateKeys);
                await logAuditEvent(pool, {
                    eventType: "PROVISION_REJECTED",
                    deviceId: device.device_id,
                    employeeName: rawEmployee,
                    machineName: rawMachineName,
                    ipAddress: clientIp,
                    details: { reason: "DEVICE_EMPLOYEE_MISMATCH", expected_employee: device.employee_name }
                });
                return res.status(403).json({
                    codigo: "DEVICE_EMPLOYEE_MISMATCH",
                    erro: "O funcionario informado em employee.json nao corresponde a este dispositivo."
                });
            }

            const codeHash = sha256Hex(normalizedCode);
            const codeRes = await dbClient.query(
                `SELECT
                    id,
                    code_prefix,
                    code_type,
                    is_reusable,
                    revoke_previous_credentials,
                    expires_at,
                    used_at,
                    revoked_at
                 FROM inventory.provisioning_codes
                 WHERE code_hash = $1 AND device_db_id = $2
                 FOR UPDATE`,
                [codeHash, device.id]
            );

            if (codeRes.rowCount === 0) {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                rateLimiter.recordFailure(rateKeys);
                await logAuditEvent(pool, {
                    eventType: "PROVISION_FAILED",
                    deviceId: device.device_id,
                    employeeName: device.employee_name,
                    machineName: rawMachineName,
                    ipAddress: clientIp,
                    details: { reason: "PROVISIONING_CODE_INVALID" }
                });
                return res.status(401).json({
                    codigo: "PROVISIONING_CODE_INVALID",
                    erro: "Codigo de autorizacao invalido para este dispositivo."
                });
            }

            const codeRow = codeRes.rows[0];
            const isPermanentCode = codeRow.code_type === "permanent" || codeRow.is_reusable === true;

            if (codeRow.revoked_at !== null) {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                rateLimiter.recordFailure(rateKeys);
                await logAuditEvent(pool, {
                    eventType: "PROVISION_FAILED",
                    deviceId: device.device_id,
                    employeeName: device.employee_name,
                    machineName: rawMachineName,
                    ipAddress: clientIp,
                    details: { reason: "PROVISIONING_CODE_REVOKED", code_prefix: codeRow.code_prefix }
                });
                return res.status(403).json({
                    codigo: "PROVISIONING_CODE_REVOKED",
                    erro: "Este codigo de autorizacao foi revogado pelo administrador."
                });
            }

            if (!isPermanentCode) {
                if (codeRow.used_at !== null) {
                    await dbClient.query("ROLLBACK");
                    transactionStarted = false;
                    rateLimiter.recordFailure(rateKeys);
                    await logAuditEvent(pool, {
                        eventType: "PROVISION_CODE_REUSE_ATTEMPT",
                        deviceId: device.device_id,
                        employeeName: device.employee_name,
                        machineName: rawMachineName,
                        ipAddress: clientIp,
                        details: { code_prefix: codeRow.code_prefix }
                    });
                    return res.status(409).json({
                        codigo: "PROVISIONING_CODE_USED",
                        erro: "Este codigo de provisionamento ja foi utilizado."
                    });
                }

                if (codeRow.expires_at && new Date(codeRow.expires_at) <= new Date()) {
                    await dbClient.query("ROLLBACK");
                    transactionStarted = false;
                    rateLimiter.recordFailure(rateKeys);
                    return res.status(410).json({
                        codigo: "PROVISIONING_CODE_EXPIRED",
                        erro: "Este codigo de provisionamento expirou. Solicite um novo codigo ao administrador."
                    });
                }
            } else {
                const throttleMs = activationThrottle.isThrottled(device.device_id);
                if (throttleMs > 0) {
                    await dbClient.query("ROLLBACK");
                    transactionStarted = false;
                    await logAuditEvent(pool, {
                        eventType: "PROVISION_THROTTLED",
                        deviceId: device.device_id,
                        employeeName: device.employee_name,
                        machineName: rawMachineName,
                        ipAddress: clientIp,
                        details: { retry_after_seconds: Math.ceil(throttleMs / 1000) }
                    });
                    return res.status(429).json({
                        codigo: "ACTIVATION_RATE_LIMITED",
                        erro: "Limite temporario de novas ativacoes para este HD excedido. Aguarde antes de ativar em outro computador.",
                        retry_after_seconds: Math.ceil(throttleMs / 1000)
                    });
                }
            }

            // Protecao anti-clonagem por hardware do HD (TOFU / strict)
            const bindingMode = device.hardware_binding_mode || "tofu";
            let hardwareBoundNow = Boolean(device.bound_volume_serial);

            if (bindingMode !== "off") {
                if (!device.bound_volume_serial) {
                    if (hdVolumeSerial) {
                        await dbClient.query(
                            `UPDATE inventory.devices
                             SET bound_volume_serial = $2,
                                 bound_disk_serial_hash = COALESCE($3, bound_disk_serial_hash),
                                 hardware_bound_at = NOW(),
                                 updated_at = NOW()
                             WHERE id = $1`,
                            [device.id, hdVolumeSerial, hdDiskSerialHash]
                        );
                        hardwareBoundNow = true;
                        await logAuditEvent(dbClient, {
                            eventType: "HD_HARDWARE_BOUND",
                            deviceId: device.device_id,
                            employeeName: device.employee_name,
                            machineName: rawMachineName,
                            ipAddress: clientIp,
                            details: {
                                volume_serial_masked: maskVolumeSerial(hdVolumeSerial),
                                has_disk_serial_hash: Boolean(hdDiskSerialHash)
                            }
                        });
                    } else if (bindingMode === "strict") {
                        await dbClient.query("ROLLBACK");
                        transactionStarted = false;
                        rateLimiter.recordFailure(rateKeys);
                        return res.status(403).json({
                            codigo: "HD_HARDWARE_REQUIRED",
                            erro: "A identificacao fisica do HD e obrigatoria para ativar este dispositivo."
                        });
                    }
                } else {
                    if (!hdVolumeSerial || hdVolumeSerial !== device.bound_volume_serial) {
                        await dbClient.query("ROLLBACK");
                        transactionStarted = false;
                        rateLimiter.recordFailure(rateKeys);
                        await logAuditEvent(pool, {
                            eventType: "HD_CLONE_SUSPECTED",
                            deviceId: device.device_id,
                            employeeName: device.employee_name,
                            machineName: rawMachineName,
                            ipAddress: clientIp,
                            details: { reason: "VOLUME_SERIAL_MISMATCH" }
                        });
                        return res.status(403).json({
                            codigo: "HD_HARDWARE_MISMATCH",
                            erro: "Este codigo de autorizacao esta vinculado a outro HD fisico."
                        });
                    }

                    if (
                        device.bound_disk_serial_hash &&
                        hdDiskSerialHash &&
                        hdDiskSerialHash !== device.bound_disk_serial_hash
                    ) {
                        await dbClient.query("ROLLBACK");
                        transactionStarted = false;
                        rateLimiter.recordFailure(rateKeys);
                        await logAuditEvent(pool, {
                            eventType: "HD_CLONE_SUSPECTED",
                            deviceId: device.device_id,
                            employeeName: device.employee_name,
                            machineName: rawMachineName,
                            ipAddress: clientIp,
                            details: { reason: "DISK_SERIAL_MISMATCH" }
                        });
                        return res.status(403).json({
                            codigo: "HD_HARDWARE_MISMATCH",
                            erro: "Este codigo de autorizacao esta vinculado a outro disco fisico."
                        });
                    }

                    if (!device.bound_disk_serial_hash && hdDiskSerialHash) {
                        await dbClient.query(
                            `UPDATE inventory.devices
                             SET bound_disk_serial_hash = $2,
                                 updated_at = NOW()
                             WHERE id = $1`,
                            [device.id, hdDiskSerialHash]
                        );
                    }
                }
            }

            let revokedPreviousCount = 0;
            if (!isPermanentCode && codeRow.revoke_previous_credentials === true) {
                const revokedRes = await dbClient.query(
                    `UPDATE inventory.device_credentials
                     SET status = 'revoked',
                         revoked_at = NOW(),
                         revoked_reason = 'Substituida por novo provisionamento (--revoke-previous)'
                     WHERE device_db_id = $1 AND status = 'active'`,
                    [device.id]
                );
                revokedPreviousCount = revokedRes.rowCount;
            }

            const rawToken = generateDeviceToken();
            const tokenHash = sha256Hex(rawToken);
            const tokenPrefix = rawToken.slice(0, 14);

            const credRes = await dbClient.query(
                `INSERT INTO inventory.device_credentials
                    (
                        device_db_id,
                        token_hash,
                        token_prefix,
                        machine_name,
                        provisioned_from_ip,
                        status,
                        expires_at,
                        issued_by_code_id,
                        machine_fingerprint,
                        hd_volume_serial
                    )
                 VALUES ($1, $2, $3, $4, $5, 'active', NULL, $6, $7, $8)
                 RETURNING id, created_at, expires_at`,
                [
                    device.id,
                    tokenHash,
                    tokenPrefix,
                    rawMachineName,
                    clientIp,
                    codeRow.id,
                    machineFingerprint,
                    hdVolumeSerial
                ]
            );

            const credential = credRes.rows[0];

            if (isPermanentCode) {
                await dbClient.query(
                    `UPDATE inventory.provisioning_codes
                     SET activation_count = activation_count + 1,
                         last_used_at = NOW(),
                         last_used_by_machine = $2,
                         last_used_from_ip = $3
                     WHERE id = $1`,
                    [codeRow.id, rawMachineName, clientIp]
                );
            } else {
                await dbClient.query(
                    `UPDATE inventory.provisioning_codes
                     SET used_at = NOW(),
                         used_by_machine = $2,
                         used_from_ip = $3,
                         issued_credential_id = $4,
                         activation_count = activation_count + 1,
                         last_used_at = NOW(),
                         last_used_by_machine = $2,
                         last_used_from_ip = $3
                     WHERE id = $1`,
                    [codeRow.id, rawMachineName, clientIp, credential.id]
                );
            }

            await dbClient.query(
                `UPDATE inventory.devices
                 SET last_provisioned_at = NOW(),
                     updated_at = NOW()
                 WHERE id = $1`,
                [device.id]
            );

            await logAuditEvent(dbClient, {
                eventType: "PROVISION_SUCCESS",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                credentialId: credential.id,
                machineName: rawMachineName,
                ipAddress: clientIp,
                details: {
                    code_id: Number(codeRow.id),
                    code_type: isPermanentCode ? "permanent" : "one_time",
                    code_prefix: codeRow.code_prefix,
                    token_prefix: tokenPrefix,
                    hardware_bound: hardwareBoundNow,
                    revoked_previous_count: revokedPreviousCount
                }
            });

            await dbClient.query("COMMIT");
            transactionStarted = false;

            rateLimiter.clear([`dev:${device.device_id}`]);
            if (isPermanentCode) {
                activationThrottle.recordActivation(device.device_id);
            }

            console.log(
                `Dispositivo ativado: device_id=${device.device_id} employee=${device.employee_name} credential_id=${credential.id} code_type=${isPermanentCode ? "permanent" : "one_time"}`
            );

            return res.status(201).json({
                mensagem: "Dispositivo provisionado com sucesso.",
                device_id: device.device_id,
                employee_name: device.employee_name,
                credential_id: Number(credential.id),
                token_prefix: tokenPrefix,
                device_token: rawToken,
                code_type: isPermanentCode ? "permanent" : "one_time",
                hardware_bound: hardwareBoundNow,
                expires_at: credential.expires_at
            });
        } catch (err) {
            if (dbClient && transactionStarted) {
                await dbClient.query("ROLLBACK").catch(() => {});
            }
            console.error("Erro ao provisionar dispositivo:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel concluir o provisionamento do dispositivo."
            });
        } finally {
            if (dbClient) {
                dbClient.release();
            }
        }
    });

    // --------------------------------------------------
    // VALIDAR CREDENCIAL DO DISPOSITIVO
    // --------------------------------------------------
    router.get("/validate", authenticateDeviceOnly, (req, res) => {
        return res.json({
            valido: true,
            tipo: "device",
            device_id: req.auth.deviceId,
            employee_name: req.auth.employeeName,
            credential_id: Number(req.auth.credentialId),
            token_prefix: req.auth.tokenPrefix,
            status: "active",
            expires_at: req.auth.expiresAt
        });
    });

    // --------------------------------------------------
    // ADMINISTRACAO: LISTAR DISPOSITIVOS
    // --------------------------------------------------
    router.get("/", authenticateAdmin, async (req, res) => {
        try {
            const result = await pool.query(
                `SELECT
                    d.id,
                    d.device_id,
                    d.employee_name,
                    d.label,
                    d.status,
                    d.revoked_at,
                    d.revoked_reason,
                    d.last_provisioned_at,
                    d.hardware_binding_mode,
                    (d.bound_volume_serial IS NOT NULL) AS hardware_bound,
                    d.hardware_bound_at,
                    d.created_at,
                    COUNT(DISTINCT dc.id) FILTER (WHERE dc.status = 'active')::int AS active_credentials,
                    COUNT(DISTINCT dc.id) FILTER (WHERE dc.status = 'revoked')::int AS revoked_credentials,
                    COUNT(DISTINCT pc.id) FILTER (
                        WHERE pc.code_type = 'permanent' AND pc.revoked_at IS NULL
                    )::int AS has_permanent_code,
                    COALESCE(MAX(pc.activation_count) FILTER (
                        WHERE pc.code_type = 'permanent' AND pc.revoked_at IS NULL
                    ), 0)::int AS permanent_code_activations,
                    COUNT(DISTINCT pc.id) FILTER (
                        WHERE pc.code_type = 'one_time' AND pc.used_at IS NULL AND pc.revoked_at IS NULL AND pc.expires_at > NOW()
                    )::int AS pending_one_time_codes,
                    MAX(dc.last_used_at) AS last_used_at
                 FROM inventory.devices d
                 LEFT JOIN inventory.device_credentials dc ON dc.device_db_id = d.id
                 LEFT JOIN inventory.provisioning_codes pc ON pc.device_db_id = d.id
                 GROUP BY d.id
                 ORDER BY d.id ASC`
            );

            return res.json({
                total: result.rowCount,
                dispositivos: result.rows
            });
        } catch (err) {
            console.error("Erro ao listar dispositivos:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel listar os dispositivos."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: CADASTRAR NOVO DISPOSITIVO
    // --------------------------------------------------
    router.post("/", authenticateAdmin, async (req, res) => {
        const deviceId = typeof req.body?.device_id === "string" ? req.body.device_id.trim() : "";
        const employeeName = typeof req.body?.employee_name === "string" ? req.body.employee_name.trim() : "";
        const label = typeof req.body?.label === "string" && req.body.label.trim()
            ? req.body.label.trim().slice(0, 120)
            : `HD Externo - ${employeeName}`;
        const bindingMode = typeof req.body?.hardware_binding_mode === "string"
            ? req.body.hardware_binding_mode.trim().toLowerCase()
            : "tofu";

        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({
                erro: "device_id invalido. Utilize 3 a 64 caracteres (letras, numeros, ., _ ou -)."
            });
        }

        if (!employees.includes(employeeName)) {
            return res.status(400).json({
                erro: "Funcionario invalido ou nao autorizado.",
                funcionarios_permitidos: employees
            });
        }

        if (!ALLOWED_BINDING_MODES.has(bindingMode)) {
            return res.status(400).json({
                erro: "hardware_binding_mode invalido. Utilize: tofu, strict ou off."
            });
        }

        try {
            const result = await pool.query(
                `INSERT INTO inventory.devices (device_id, employee_name, label, status, hardware_binding_mode)
                 VALUES ($1, $2, $3, 'active', $4)
                 RETURNING id, device_id, employee_name, label, status, hardware_binding_mode, created_at`,
                [deviceId, employeeName, label, bindingMode]
            );

            await logAuditEvent(pool, {
                eventType: "DEVICE_REGISTERED",
                deviceId,
                employeeName,
                ipAddress: getClientIp(req),
                details: { label, hardware_binding_mode: bindingMode }
            });

            return res.status(201).json({
                mensagem: "Dispositivo cadastrado com sucesso.",
                dispositivo: result.rows[0]
            });
        } catch (err) {
            if (err.code === "23505") {
                return res.status(409).json({
                    codigo: "DEVICE_ALREADY_EXISTS",
                    erro: "Ja existe um dispositivo cadastrado com este device_id."
                });
            }
            console.error("Erro ao cadastrar dispositivo:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel cadastrar o dispositivo."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: CONSULTAR ESTADO DE PROVISIONAMENTO
    // --------------------------------------------------
    router.get("/:deviceId/status", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        try {
            const deviceRes = await pool.query(
                `SELECT id, device_id, employee_name, label, status, revoked_at, revoked_reason,
                        last_provisioned_at, hardware_binding_mode, bound_volume_serial,
                        (bound_disk_serial_hash IS NOT NULL) AS has_disk_serial_binding,
                        hardware_bound_at, created_at, updated_at
                 FROM inventory.devices
                 WHERE device_id = $1
                 LIMIT 1`,
                [deviceId]
            );

            if (deviceRes.rowCount === 0) {
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const rawDevice = deviceRes.rows[0];
            const dispositivo = {
                id: rawDevice.id,
                device_id: rawDevice.device_id,
                employee_name: rawDevice.employee_name,
                label: rawDevice.label,
                status: rawDevice.status,
                revoked_at: rawDevice.revoked_at,
                revoked_reason: rawDevice.revoked_reason,
                last_provisioned_at: rawDevice.last_provisioned_at,
                created_at: rawDevice.created_at,
                updated_at: rawDevice.updated_at
            };

            const hardwareBinding = {
                mode: rawDevice.hardware_binding_mode,
                bound: Boolean(rawDevice.bound_volume_serial),
                volume_serial_masked: maskVolumeSerial(rawDevice.bound_volume_serial),
                has_disk_serial_binding: rawDevice.has_disk_serial_binding,
                bound_at: rawDevice.hardware_bound_at
            };

            const credsRes = await pool.query(
                `SELECT id, token_prefix, machine_name, machine_fingerprint, hd_volume_serial,
                        provisioned_from_ip, status, created_at, expires_at, last_used_at,
                        last_used_ip, revoked_at, revoked_reason, issued_by_code_id
                 FROM inventory.device_credentials
                 WHERE device_db_id = $1
                 ORDER BY id DESC`,
                [rawDevice.id]
            );

            const sanitizedCreds = credsRes.rows.map((c) => ({
                ...c,
                hd_volume_serial: maskVolumeSerial(c.hd_volume_serial)
            }));

            const codesRes = await pool.query(
                `SELECT id, code_prefix, code_type, is_reusable, activation_count,
                        last_used_at, last_used_by_machine, last_used_from_ip,
                        revoke_previous_credentials, expires_at, used_at,
                        used_by_machine, used_from_ip, issued_credential_id,
                        revoked_at, revoked_reason, notes, created_at
                 FROM inventory.provisioning_codes
                 WHERE device_db_id = $1
                 ORDER BY id DESC
                 LIMIT 30`,
                [rawDevice.id]
            );

            const permanentCode = codesRes.rows.find(
                (c) => c.code_type === "permanent" && c.revoked_at === null
            ) || null;

            const computersRes = await pool.query(
                `SELECT
                    COALESCE(machine_name, 'Desconhecido') AS machine_name,
                    COUNT(*)::int AS total_credentials,
                    COUNT(*) FILTER (WHERE status = 'active')::int AS active_credentials,
                    MAX(created_at) AS last_activated_at,
                    MAX(last_used_at) AS last_used_at
                 FROM inventory.device_credentials
                 WHERE device_db_id = $1
                 GROUP BY COALESCE(machine_name, 'Desconhecido')
                 ORDER BY last_activated_at DESC`,
                [rawDevice.id]
            );

            const auditRes = await pool.query(
                `SELECT id, event_type, credential_id, machine_name, ip_address, details, created_at
                 FROM inventory.device_audit_log
                 WHERE device_id = $1
                 ORDER BY id DESC
                 LIMIT 30`,
                [rawDevice.device_id]
            );

            return res.json({
                dispositivo,
                hardware_binding: hardwareBinding,
                codigo_permanente: permanentCode,
                computadores: computersRes.rows,
                credenciais: sanitizedCreds,
                codigos_provisionamento: codesRes.rows,
                auditoria: auditRes.rows
            });
        } catch (err) {
            console.error("Erro ao consultar estado do dispositivo:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel consultar o estado do dispositivo."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: CONSULTAR HISTORICO DE ATIVACOES E COMPUTADORES
    // --------------------------------------------------
    router.get("/:deviceId/activations", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        try {
            const deviceRes = await pool.query(
                `SELECT id, device_id, employee_name, status, last_provisioned_at
                 FROM inventory.devices
                 WHERE device_id = $1
                 LIMIT 1`,
                [deviceId]
            );

            if (deviceRes.rowCount === 0) {
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = deviceRes.rows[0];
            const credsRes = await pool.query(
                `SELECT id, token_prefix, machine_name, provisioned_from_ip, status,
                        created_at, last_used_at, last_used_ip, revoked_at, revoked_reason
                 FROM inventory.device_credentials
                 WHERE device_db_id = $1
                 ORDER BY created_at DESC`,
                [device.id]
            );

            const auditRes = await pool.query(
                `SELECT id, event_type, credential_id, machine_name, ip_address, details, created_at
                 FROM inventory.device_audit_log
                 WHERE device_id = $1
                   AND event_type IN (
                       'PROVISION_SUCCESS',
                       'PROVISION_FAILED',
                       'PROVISION_REJECTED',
                       'HD_HARDWARE_BOUND',
                       'HD_CLONE_SUSPECTED',
                       'PERMANENT_CODE_ISSUED',
                       'PERMANENT_CODE_REVOKED',
                       'CREDENTIAL_REVOKED',
                       'ALL_CREDENTIALS_REVOKED',
                       'DEVICE_DISABLED',
                       'DEVICE_REVOKED',
                       'DEVICE_REACTIVATED'
                   )
                 ORDER BY id DESC
                 LIMIT 50`,
                [device.device_id]
            );

            return res.json({
                device_id: device.device_id,
                employee_name: device.employee_name,
                status: device.status,
                last_provisioned_at: device.last_provisioned_at,
                total_credenciais: credsRes.rowCount,
                computadores_ativados: credsRes.rows,
                historico_eventos: auditRes.rows
            });
        } catch (err) {
            console.error("Erro ao consultar historico de ativacoes:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel consultar o historico de ativacoes."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: EMITIR OU SUBSTITUIR CODIGO PERMANENTE DO HD
    // --------------------------------------------------
    router.post("/:deviceId/permanent-code", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        const replaceExisting = req.body?.replace_existing === true;
        const revokeCredentials = req.body?.revoke_credentials === true;
        const resetHardwareBinding = req.body?.reset_hardware_binding === true;
        const notes = typeof req.body?.notes === "string" && req.body.notes.trim()
            ? req.body.notes.trim().slice(0, 300)
            : null;

        let dbClient = null;
        let transactionStarted = false;

        try {
            dbClient = await pool.connect();
            await dbClient.query("BEGIN");
            transactionStarted = true;

            const deviceRes = await dbClient.query(
                `SELECT id, device_id, employee_name, status
                 FROM inventory.devices
                 WHERE device_id = $1
                 FOR UPDATE`,
                [deviceId]
            );

            if (deviceRes.rowCount === 0) {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = deviceRes.rows[0];
            if (device.status !== "active") {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                return res.status(409).json({
                    codigo: device.status === "disabled" ? "DEVICE_DISABLED" : "DEVICE_REVOKED",
                    erro: "Dispositivo nao esta ativo. Reative o dispositivo antes de emitir codigo permanente."
                });
            }

            const existingPerm = await dbClient.query(
                `SELECT id, code_prefix
                 FROM inventory.provisioning_codes
                 WHERE device_db_id = $1
                   AND code_type = 'permanent'
                   AND revoked_at IS NULL
                 FOR UPDATE`,
                [device.id]
            );

            if (existingPerm.rowCount > 0 && !replaceExisting) {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                return res.status(409).json({
                    codigo: "PERMANENT_CODE_EXISTS",
                    erro: "Este HD ja possui um codigo permanente ativo. Informe replace_existing=true para substitui-lo."
                });
            }

            let replacedCodeId = null;
            if (existingPerm.rowCount > 0) {
                replacedCodeId = Number(existingPerm.rows[0].id);
                await dbClient.query(
                    `UPDATE inventory.provisioning_codes
                     SET revoked_at = NOW(),
                         revoked_reason = 'Substituido por novo codigo permanente'
                     WHERE id = $1`,
                    [existingPerm.rows[0].id]
                );
            }

            let revokedCredsCount = 0;
            if (revokeCredentials) {
                const revRes = await dbClient.query(
                    `UPDATE inventory.device_credentials
                     SET status = 'revoked',
                         revoked_at = NOW(),
                         revoked_reason = 'Credenciais revogadas na emissao/substituicao de codigo permanente'
                     WHERE device_db_id = $1 AND status = 'active'`,
                    [device.id]
                );
                revokedCredsCount = revRes.rowCount;
            }

            if (resetHardwareBinding) {
                await dbClient.query(
                    `UPDATE inventory.devices
                     SET bound_volume_serial = NULL,
                         bound_disk_serial_hash = NULL,
                         hardware_bound_at = NULL,
                         updated_at = NOW()
                     WHERE id = $1`,
                    [device.id]
                );
            }

            const rawCode = generatePermanentHdCode();
            const codeHash = sha256Hex(rawCode);
            const codePrefix = rawCode.slice(0, 13);

            const insertRes = await dbClient.query(
                `INSERT INTO inventory.provisioning_codes
                    (device_db_id, code_hash, code_prefix, code_type, is_reusable, revoke_previous_credentials, expires_at, notes)
                 VALUES ($1, $2, $3, 'permanent', TRUE, FALSE, NULL, $4)
                 RETURNING id, code_prefix, code_type, is_reusable, created_at`,
                [device.id, codeHash, codePrefix, notes]
            );

            const row = insertRes.rows[0];

            await logAuditEvent(dbClient, {
                eventType: "PERMANENT_CODE_ISSUED",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: {
                    code_id: Number(row.id),
                    code_prefix: row.code_prefix,
                    replaced_code_id: replacedCodeId,
                    revoked_credentials: revokedCredsCount,
                    reset_hardware_binding: resetHardwareBinding
                }
            });

            await dbClient.query("COMMIT");
            transactionStarted = false;

            return res.status(201).json({
                mensagem: "Codigo permanente emitido com sucesso.",
                code_id: Number(row.id),
                code_prefix: row.code_prefix,
                code_type: "permanent",
                is_reusable: true,
                permanent_code: rawCode,
                device_id: device.device_id,
                employee_name: device.employee_name,
                replaced_code_id: replacedCodeId,
                revoked_credentials: revokedCredsCount,
                reset_hardware_binding: resetHardwareBinding,
                created_at: row.created_at
            });
        } catch (err) {
            if (dbClient && transactionStarted) {
                await dbClient.query("ROLLBACK").catch(() => {});
            }
            console.error("Erro ao emitir codigo permanente:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel emitir o codigo permanente do dispositivo."
            });
        } finally {
            if (dbClient) {
                dbClient.release();
            }
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: REVOGAR APENAS O CODIGO PERMANENTE DO HD
    // --------------------------------------------------
    router.post("/:deviceId/permanent-code/revoke", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        const revokeCredentials = req.body?.revoke_credentials === true;
        const reason = typeof req.body?.reason === "string" && req.body.reason.trim()
            ? req.body.reason.trim().slice(0, 300)
            : "Codigo permanente revogado pelo administrador";

        let dbClient = null;
        let transactionStarted = false;

        try {
            dbClient = await pool.connect();
            await dbClient.query("BEGIN");
            transactionStarted = true;

            const deviceRes = await dbClient.query(
                `SELECT id, device_id, employee_name
                 FROM inventory.devices
                 WHERE device_id = $1
                 FOR UPDATE`,
                [deviceId]
            );

            if (deviceRes.rowCount === 0) {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = deviceRes.rows[0];
            const codeRevRes = await dbClient.query(
                `UPDATE inventory.provisioning_codes
                 SET revoked_at = NOW(),
                     revoked_reason = $2
                 WHERE device_db_id = $1
                   AND code_type = 'permanent'
                   AND revoked_at IS NULL
                 RETURNING id, code_prefix`,
                [device.id, reason]
            );

            let revokedCreds = 0;
            if (revokeCredentials) {
                const credsRes = await dbClient.query(
                    `UPDATE inventory.device_credentials
                     SET status = 'revoked',
                         revoked_at = NOW(),
                         revoked_reason = $2
                     WHERE device_db_id = $1 AND status = 'active'`,
                    [device.id, reason]
                );
                revokedCreds = credsRes.rowCount;
            }

            await logAuditEvent(dbClient, {
                eventType: "PERMANENT_CODE_REVOKED",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: {
                    reason,
                    revoked_codes: codeRevRes.rowCount,
                    revoked_credentials: revokedCreds
                }
            });

            await dbClient.query("COMMIT");
            transactionStarted = false;

            return res.json({
                mensagem: "Codigo permanente revogado.",
                device_id: device.device_id,
                revoked_codes: codeRevRes.rowCount,
                revoked_credentials: revokedCreds
            });
        } catch (err) {
            if (dbClient && transactionStarted) {
                await dbClient.query("ROLLBACK").catch(() => {});
            }
            console.error("Erro ao revogar codigo permanente:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel revogar o codigo permanente."
            });
        } finally {
            if (dbClient) {
                dbClient.release();
            }
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: REVOGAR TODAS AS CREDENCIAIS DE COMPUTADORES DE UM HD
    // --------------------------------------------------
    router.post("/:deviceId/credentials/revoke-all", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        const reason = typeof req.body?.reason === "string" && req.body.reason.trim()
            ? req.body.reason.trim().slice(0, 300)
            : "Todas as credenciais de computadores revogadas pelo administrador";

        try {
            const deviceRes = await pool.query(
                `SELECT id, device_id, employee_name
                 FROM inventory.devices
                 WHERE device_id = $1
                 LIMIT 1`,
                [deviceId]
            );

            if (deviceRes.rowCount === 0) {
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = deviceRes.rows[0];
            const credsRes = await pool.query(
                `UPDATE inventory.device_credentials
                 SET status = 'revoked',
                     revoked_at = NOW(),
                     revoked_reason = $2
                 WHERE device_db_id = $1 AND status = 'active'`,
                [device.id, reason]
            );

            await logAuditEvent(pool, {
                eventType: "ALL_CREDENTIALS_REVOKED",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: { reason, revoked_credentials: credsRes.rowCount }
            });

            return res.json({
                mensagem: "Todas as credenciais ativas de computadores para este HD foram revogadas.",
                device_id: device.device_id,
                revoked_credentials: credsRes.rowCount
            });
        } catch (err) {
            console.error("Erro ao revogar credenciais do dispositivo:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel revogar as credenciais do dispositivo."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: DESATIVAR TEMPORARIAMENTE UM HD
    // --------------------------------------------------
    router.post("/:deviceId/deactivate", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        const reason = typeof req.body?.reason === "string" && req.body.reason.trim()
            ? req.body.reason.trim().slice(0, 300)
            : "HD desativado temporariamente pelo administrador";

        try {
            const result = await pool.query(
                `UPDATE inventory.devices
                 SET status = 'disabled',
                     revoked_at = NOW(),
                     revoked_reason = $2,
                     updated_at = NOW()
                 WHERE device_id = $1
                 RETURNING id, device_id, employee_name, status`,
                [deviceId, reason]
            );

            if (result.rowCount === 0) {
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = result.rows[0];

            await logAuditEvent(pool, {
                eventType: "DEVICE_DISABLED",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: { reason }
            });

            return res.json({
                mensagem: "HD desativado temporariamente. Nenhuma credencial ou ativacao sera aceita ate a reativacao.",
                dispositivo: device
            });
        } catch (err) {
            console.error("Erro ao desativar HD:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel desativar o dispositivo."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: REDEFINIR VINCULO FISICO DE HARDWARE DO HD
    // --------------------------------------------------
    router.post("/:deviceId/hardware-binding/reset", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        const requestedMode = typeof req.body?.mode === "string"
            ? req.body.mode.trim().toLowerCase()
            : null;

        if (requestedMode !== null && !ALLOWED_BINDING_MODES.has(requestedMode)) {
            return res.status(400).json({
                erro: "Modo invalido. Utilize: tofu, strict ou off."
            });
        }

        try {
            const result = await pool.query(
                `UPDATE inventory.devices
                 SET bound_volume_serial = NULL,
                     bound_disk_serial_hash = NULL,
                     hardware_bound_at = NULL,
                     hardware_binding_mode = COALESCE($2, hardware_binding_mode),
                     updated_at = NOW()
                 WHERE device_id = $1
                 RETURNING id, device_id, employee_name, hardware_binding_mode`,
                [deviceId, requestedMode]
            );

            if (result.rowCount === 0) {
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = result.rows[0];

            await logAuditEvent(pool, {
                eventType: "HARDWARE_BINDING_RESET",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: { mode: device.hardware_binding_mode }
            });

            return res.json({
                mensagem: "Vinculo fisico de hardware redefinido. O proximo HD conectado assumira o novo vinculo.",
                dispositivo: device
            });
        } catch (err) {
            console.error("Erro ao redefinir vinculo de hardware:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel redefinir o vinculo fisico do dispositivo."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: REVOGAR CODIGOS ANTIGOS DE USO UNICO
    // --------------------------------------------------
    router.post("/:deviceId/one-time-codes/revoke-all", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        try {
            const deviceRes = await pool.query(
                `SELECT id, device_id, employee_name
                 FROM inventory.devices
                 WHERE device_id = $1
                 LIMIT 1`,
                [deviceId]
            );

            if (deviceRes.rowCount === 0) {
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = deviceRes.rows[0];
            const revRes = await pool.query(
                `UPDATE inventory.provisioning_codes
                 SET revoked_at = NOW(),
                     revoked_reason = 'Codigo legado de uso unico revogado na migracao para codigo permanente'
                 WHERE device_db_id = $1
                   AND code_type = 'one_time'
                   AND used_at IS NULL
                   AND revoked_at IS NULL`,
                [device.id]
            );

            await logAuditEvent(pool, {
                eventType: "ONE_TIME_CODES_REVOKED",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: { revoked_one_time_codes: revRes.rowCount }
            });

            return res.json({
                mensagem: "Codigos de uso unico pendentes revogados.",
                device_id: device.device_id,
                revoked_one_time_codes: revRes.rowCount
            });
        } catch (err) {
            console.error("Erro ao revogar codigos antigos:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel revogar os codigos de uso unico."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: GERAR CODIGO DE USO UNICO (LEGADO / EMERGENCIAL)
    // --------------------------------------------------
    router.post("/:deviceId/provisioning-codes", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        const rawTtl = req.body?.ttl_minutes;
        const ttlMinutes = rawTtl === undefined || rawTtl === null
            ? DEFAULT_TTL_MINUTES
            : Number(rawTtl);

        if (
            !Number.isInteger(ttlMinutes) ||
            ttlMinutes < MIN_TTL_MINUTES ||
            ttlMinutes > MAX_TTL_MINUTES
        ) {
            return res.status(400).json({
                erro: `ttl_minutes deve ser um numero inteiro entre ${MIN_TTL_MINUTES} minutos e ${MAX_TTL_MINUTES} minutos (7 dias).`
            });
        }

        const revokePrevious = req.body?.revoke_previous_credentials === true;
        const notes = typeof req.body?.notes === "string" && req.body.notes.trim()
            ? req.body.notes.trim().slice(0, 300)
            : null;

        try {
            const deviceRes = await pool.query(
                `SELECT id, device_id, employee_name, status
                 FROM inventory.devices
                 WHERE device_id = $1
                 LIMIT 1`,
                [deviceId]
            );

            if (deviceRes.rowCount === 0) {
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = deviceRes.rows[0];
            if (device.status !== "active") {
                return res.status(409).json({
                    codigo: device.status === "disabled" ? "DEVICE_DISABLED" : "DEVICE_REVOKED",
                    erro: "Dispositivo inativo ou revogado. Reative o dispositivo antes de emitir novo codigo."
                });
            }

            const rawCode = generateProvisioningCode();
            const codeHash = sha256Hex(rawCode);
            const codePrefix = rawCode.slice(0, 9);

            const insertRes = await pool.query(
                `INSERT INTO inventory.provisioning_codes
                    (device_db_id, code_hash, code_prefix, code_type, is_reusable, revoke_previous_credentials, expires_at, notes)
                 VALUES ($1, $2, $3, 'one_time', FALSE, $4, NOW() + make_interval(mins => $5), $6)
                 RETURNING id, code_prefix, revoke_previous_credentials, expires_at, created_at`,
                [device.id, codeHash, codePrefix, revokePrevious, ttlMinutes, notes]
            );

            const row = insertRes.rows[0];

            await logAuditEvent(pool, {
                eventType: "CODE_ISSUED",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: {
                    code_id: Number(row.id),
                    code_prefix: row.code_prefix,
                    ttl_minutes: ttlMinutes,
                    revoke_previous_credentials: revokePrevious
                }
            });

            return res.status(201).json({
                mensagem: "Codigo de uso unico emitido com sucesso.",
                code_id: Number(row.id),
                code_prefix: row.code_prefix,
                provisioning_code: rawCode,
                device_id: device.device_id,
                employee_name: device.employee_name,
                ttl_minutes: ttlMinutes,
                revoke_previous_credentials: row.revoke_previous_credentials,
                expires_at: row.expires_at
            });
        } catch (err) {
            console.error("Erro ao emitir codigo de provisionamento:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel emitir o codigo de provisionamento."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: REVOGAR DISPOSITIVO COMPLETO (HD + CREDENCIAIS + CODIGOS)
    // --------------------------------------------------
    router.post("/:deviceId/revoke", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        const reason = typeof req.body?.reason === "string" && req.body.reason.trim()
            ? req.body.reason.trim().slice(0, 300)
            : "Revogado pelo administrador";

        let dbClient = null;
        let transactionStarted = false;

        try {
            dbClient = await pool.connect();
            await dbClient.query("BEGIN");
            transactionStarted = true;

            const deviceRes = await dbClient.query(
                `SELECT id, device_id, employee_name, status
                 FROM inventory.devices
                 WHERE device_id = $1
                 FOR UPDATE`,
                [deviceId]
            );

            if (deviceRes.rowCount === 0) {
                await dbClient.query("ROLLBACK");
                transactionStarted = false;
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const device = deviceRes.rows[0];

            await dbClient.query(
                `UPDATE inventory.devices
                 SET status = 'revoked',
                     revoked_at = NOW(),
                     revoked_reason = $2,
                     updated_at = NOW()
                 WHERE id = $1`,
                [device.id, reason]
            );

            const credsRes = await dbClient.query(
                `UPDATE inventory.device_credentials
                 SET status = 'revoked',
                     revoked_at = NOW(),
                     revoked_reason = $2
                 WHERE device_db_id = $1 AND status = 'active'`,
                [device.id, reason]
            );

            const codesRes = await dbClient.query(
                `UPDATE inventory.provisioning_codes
                 SET revoked_at = NOW(),
                     revoked_reason = $2
                 WHERE device_db_id = $1 AND revoked_at IS NULL
                   AND (code_type = 'permanent' OR used_at IS NULL)`,
                [device.id, reason]
            );

            await logAuditEvent(dbClient, {
                eventType: "DEVICE_REVOKED",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: {
                    reason,
                    revoked_credentials: credsRes.rowCount,
                    revoked_codes: codesRes.rowCount
                }
            });

            await dbClient.query("COMMIT");
            transactionStarted = false;

            return res.json({
                mensagem: "Dispositivo, credenciais e codigos de autorizacao vinculados foram revogados.",
                device_id: device.device_id,
                employee_name: device.employee_name,
                revoked_credentials: credsRes.rowCount,
                revoked_codes: codesRes.rowCount
            });
        } catch (err) {
            if (dbClient && transactionStarted) {
                await dbClient.query("ROLLBACK").catch(() => {});
            }
            console.error("Erro ao revogar dispositivo:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel revogar o dispositivo."
            });
        } finally {
            if (dbClient) {
                dbClient.release();
            }
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: REVOGAR CREDENCIAL INDIVIDUAL (MAQUINA)
    // --------------------------------------------------
    router.post("/:deviceId/credentials/:credentialId/revoke", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        const credentialId = Number(req.params.credentialId);

        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }
        if (!Number.isInteger(credentialId) || credentialId <= 0) {
            return res.status(400).json({ erro: "credentialId invalido." });
        }

        const reason = typeof req.body?.reason === "string" && req.body.reason.trim()
            ? req.body.reason.trim().slice(0, 300)
            : "Credencial individual revogada pelo administrador";

        try {
            const updateRes = await pool.query(
                `UPDATE inventory.device_credentials dc
                 SET status = 'revoked',
                     revoked_at = NOW(),
                     revoked_reason = $3
                 FROM inventory.devices d
                 WHERE dc.id = $1
                   AND dc.device_db_id = d.id
                   AND d.device_id = $2
                 RETURNING dc.id, dc.token_prefix, dc.machine_name, dc.status, d.device_id, d.employee_name`,
                [credentialId, deviceId, reason]
            );

            if (updateRes.rowCount === 0) {
                return res.status(404).json({
                    erro: "Credencial nao encontrada para este dispositivo."
                });
            }

            const row = updateRes.rows[0];

            await logAuditEvent(pool, {
                eventType: "CREDENTIAL_REVOKED",
                deviceId: row.device_id,
                employeeName: row.employee_name,
                credentialId: Number(row.id),
                machineName: row.machine_name,
                ipAddress: getClientIp(req),
                details: { reason, token_prefix: row.token_prefix }
            });

            return res.json({
                mensagem: "Credencial da maquina revogada com sucesso.",
                device_id: row.device_id,
                credential_id: Number(row.id),
                token_prefix: row.token_prefix,
                machine_name: row.machine_name,
                status: row.status
            });
        } catch (err) {
            console.error("Erro ao revogar credencial:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel revogar a credencial."
            });
        }
    });

    // --------------------------------------------------
    // ADMINISTRACAO: REATIVAR DISPOSITIVO DESATIVADO OU REVOGADO
    // --------------------------------------------------
    router.post("/:deviceId/reactivate", authenticateAdmin, async (req, res) => {
        const deviceId = req.params.deviceId?.trim();
        if (!isValidDeviceId(deviceId)) {
            return res.status(400).json({ erro: "device_id invalido." });
        }

        try {
            const currentRes = await pool.query(
                `SELECT id, device_id, employee_name, status
                 FROM inventory.devices
                 WHERE device_id = $1
                 LIMIT 1`,
                [deviceId]
            );

            if (currentRes.rowCount === 0) {
                return res.status(404).json({ erro: "Dispositivo nao encontrado." });
            }

            const previousStatus = currentRes.rows[0].status;
            const result = await pool.query(
                `UPDATE inventory.devices
                 SET status = 'active',
                     revoked_at = NULL,
                     revoked_reason = NULL,
                     updated_at = NOW()
                 WHERE device_id = $1
                 RETURNING id, device_id, employee_name, status`,
                [deviceId]
            );

            const device = result.rows[0];

            await logAuditEvent(pool, {
                eventType: "DEVICE_REACTIVATED",
                deviceId: device.device_id,
                employeeName: device.employee_name,
                ipAddress: getClientIp(req),
                details: {
                    previous_status: previousStatus,
                    note: previousStatus === "revoked"
                        ? "Credenciais e codigos revogados anteriormente permanecem revogados"
                        : "Dispositivo reativado apos suspensao temporaria"
                }
            });

            return res.json({
                mensagem: previousStatus === "revoked"
                    ? "Dispositivo reativado. Emita um novo codigo permanente para autorizar este HD."
                    : "Dispositivo reativado e pronto para uso.",
                dispositivo: device
            });
        } catch (err) {
            console.error("Erro ao reativar dispositivo:", err.message);
            return res.status(500).json({
                erro: "Nao foi possivel reativar o dispositivo."
            });
        }
    });

    return router;
}

module.exports = { createProvisioningRouter };
