"use strict";

const crypto = require("crypto");

const DEVICE_ID_REGEX = /^[A-Za-z0-9._-]{3,64}$/;
const VOLUME_SERIAL_REGEX = /^[A-F0-9]{4,32}$/;
const HEX_SHA256_REGEX = /^[a-f0-9]{64}$/i;
const MACHINE_FP_REGEX = /^[A-Za-z0-9._-]{8,64}$/;
const CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ";

function sha256Hex(value) {
    return crypto.createHash("sha256").update(String(value), "utf8").digest("hex");
}

function timingSafeEqualSecret(a, b) {
    if (typeof a !== "string" || typeof b !== "string" || !a || !b) {
        return false;
    }
    const digestA = crypto.createHash("sha256").update(a, "utf8").digest();
    const digestB = crypto.createHash("sha256").update(b, "utf8").digest();
    return crypto.timingSafeEqual(digestA, digestB);
}

function extractCredentialToken(req) {
    const headerKey = req.get("x-api-key");
    if (typeof headerKey === "string" && headerKey.trim()) {
        return headerKey.trim();
    }
    const authHeader = req.get("authorization");
    if (typeof authHeader === "string") {
        const match = /^Bearer\s+(.+)$/i.exec(authHeader.trim());
        if (match && match[1].trim()) {
            return match[1].trim();
        }
    }
    return null;
}

function normalizeProvisioningCode(code) {
    if (typeof code !== "string") {
        return "";
    }
    const trimmed = code.trim();
    if (!trimmed) {
        return "";
    }
    if (trimmed.toLowerCase().startsWith("shk_hd_")) {
        return `shk_hd_${trimmed.slice(7)}`;
    }
    return trimmed.toUpperCase();
}

function isValidDeviceId(deviceId) {
    return typeof deviceId === "string" && DEVICE_ID_REGEX.test(deviceId.trim());
}

function normalizeVolumeSerial(value) {
    if (typeof value !== "string") {
        return null;
    }
    const cleaned = value.trim().replace(/-/g, "").toUpperCase();
    if (!cleaned) {
        return null;
    }
    return VOLUME_SERIAL_REGEX.test(cleaned) ? cleaned : null;
}

function normalizeHexHash(value) {
    if (typeof value !== "string") {
        return null;
    }
    const cleaned = value.trim().toLowerCase();
    if (!cleaned) {
        return null;
    }
    return HEX_SHA256_REGEX.test(cleaned) ? cleaned : null;
}

function normalizeMachineFingerprint(value) {
    if (typeof value !== "string") {
        return null;
    }
    const cleaned = value.trim();
    if (!cleaned) {
        return null;
    }
    return MACHINE_FP_REGEX.test(cleaned) ? cleaned : null;
}

function generateProvisioningCode() {
    const groups = [];
    for (let g = 0; g < 4; g += 1) {
        let part = "";
        for (let i = 0; i < 5; i += 1) {
            part += CODE_ALPHABET[crypto.randomInt(0, CODE_ALPHABET.length)];
        }
        groups.push(part);
    }
    return `SHK-${groups.join("-")}`;
}

function generatePermanentHdCode() {
    return `shk_hd_${crypto.randomBytes(32).toString("base64url")}`;
}

function generateDeviceToken() {
    return `shk_dev_${crypto.randomBytes(32).toString("base64url")}`;
}

function getClientIp(req) {
    const raw = req.ip || req.socket?.remoteAddress || null;
    if (!raw) {
        return null;
    }
    return String(raw).slice(0, 64);
}

function isMasterKeyAllowedForInventory() {
    const raw = process.env.ALLOW_MASTER_API_KEY_FOR_INVENTORY;
    if (raw === undefined || raw === null || String(raw).trim() === "") {
        return true;
    }
    return String(raw).trim().toLowerCase() === "true";
}

async function logAuditEvent(
    dbOrPool,
    {
        eventType,
        deviceId = null,
        employeeName = null,
        credentialId = null,
        machineName = null,
        ipAddress = null,
        details = null
    }
) {
    try {
        await dbOrPool.query(
            `INSERT INTO inventory.device_audit_log
                (event_type, device_id, employee_name, credential_id, machine_name, ip_address, details)
             VALUES ($1, $2, $3, $4, $5, $6, $7)`,
            [
                eventType,
                deviceId,
                employeeName,
                credentialId,
                machineName,
                ipAddress,
                details ? JSON.stringify(details) : null
            ]
        );
    } catch (err) {
        console.error("Aviso: falha ao gravar trilha de auditoria:", err.message);
    }
}

function createProvisionRateLimiter({ maxAttempts = 10, windowMs = 15 * 60 * 1000 } = {}) {
    const buckets = new Map();

    function cleanup(now) {
        for (const [key, entry] of buckets.entries()) {
            if (entry.resetAt <= now) {
                buckets.delete(key);
            }
        }
    }

    function isBlocked(keys) {
        const now = Date.now();
        cleanup(now);
        let maxRemainingMs = 0;
        for (const key of keys) {
            if (!key) continue;
            const entry = buckets.get(key);
            if (entry && entry.resetAt > now && entry.count >= maxAttempts) {
                maxRemainingMs = Math.max(maxRemainingMs, entry.resetAt - now);
            }
        }
        return maxRemainingMs;
    }

    function recordFailure(keys) {
        const now = Date.now();
        for (const key of keys) {
            if (!key) continue;
            const current = buckets.get(key);
            if (!current || current.resetAt <= now) {
                buckets.set(key, { count: 1, resetAt: now + windowMs });
            } else {
                current.count += 1;
            }
        }
    }

    function clear(keys) {
        for (const key of keys) {
            if (key) {
                buckets.delete(key);
            }
        }
    }

    return { isBlocked, recordFailure, clear };
}

function createActivationThrottle({ maxPerWindow = 60, windowMs = 60 * 60 * 1000 } = {}) {
    const buckets = new Map();

    function cleanup(now) {
        for (const [key, entry] of buckets.entries()) {
            if (entry.resetAt <= now) {
                buckets.delete(key);
            }
        }
    }

    function isThrottled(deviceId) {
        const now = Date.now();
        cleanup(now);
        const entry = buckets.get(deviceId);
        if (entry && entry.resetAt > now && entry.count >= maxPerWindow) {
            return entry.resetAt - now;
        }
        return 0;
    }

    function recordActivation(deviceId) {
        const now = Date.now();
        const current = buckets.get(deviceId);
        if (!current || current.resetAt <= now) {
            buckets.set(deviceId, { count: 1, resetAt: now + windowMs });
        } else {
            current.count += 1;
        }
    }

    return { isThrottled, recordActivation };
}

function authenticateAdmin(req, res, next) {
    const token = extractCredentialToken(req);
    if (!process.env.API_KEY || !token || !timingSafeEqualSecret(token, process.env.API_KEY)) {
        return res.status(401).json({
            codigo: "ADMIN_UNAUTHORIZED",
            erro: "Acesso administrativo nao autorizado."
        });
    }
    req.auth = { type: "admin" };
    return next();
}

function createAuthenticateApi(
    pool,
    { allowMasterKeyFn = () => true, allowMasterKey = true } = {}
) {
    return async function authenticateApi(req, res, next) {
        const token = extractCredentialToken(req);
        if (!token) {
            return res.status(401).json({
                codigo: "CREDENTIAL_MISSING",
                erro: "Credencial ausente. Provisione o dispositivo antes de continuar."
            });
        }

        if (process.env.API_KEY && timingSafeEqualSecret(token, process.env.API_KEY)) {
            if (!allowMasterKey) {
                return res.status(401).json({
                    codigo: "DEVICE_CREDENTIAL_REQUIRED",
                    erro: "Este endpoint exige uma credencial individual de dispositivo."
                });
            }
            if (!allowMasterKeyFn()) {
                return res.status(403).json({
                    codigo: "MASTER_KEY_DISABLED",
                    erro: "O uso da API_KEY principal neste endpoint foi desativado. Utilize uma credencial individual de dispositivo."
                });
            }
            req.auth = { type: "master" };
            return next();
        }

        const clientIp = getClientIp(req);
        const tokenHash = sha256Hex(token);

        try {
            const result = await pool.query(
                `SELECT
                    dc.id AS credential_id,
                    dc.status AS credential_status,
                    dc.expires_at,
                    dc.machine_name,
                    dc.token_prefix,
                    d.id AS device_db_id,
                    d.device_id,
                    d.employee_name,
                    d.status AS device_status,
                    d.bound_volume_serial,
                    d.hardware_binding_mode
                 FROM inventory.device_credentials dc
                 JOIN inventory.devices d ON d.id = dc.device_db_id
                 WHERE dc.token_hash = $1
                 LIMIT 1`,
                [tokenHash]
            );

            if (result.rowCount === 0) {
                await logAuditEvent(pool, {
                    eventType: "AUTH_REJECTED",
                    deviceId: req.get("x-device-id")?.trim() || null,
                    ipAddress: clientIp,
                    details: { reason: "CREDENTIAL_INVALID" }
                });
                return res.status(401).json({
                    codigo: "CREDENTIAL_INVALID",
                    erro: "Credencial invalida ou nao reconhecida."
                });
            }

            const row = result.rows[0];

            if (row.device_status === "disabled") {
                return res.status(401).json({
                    codigo: "DEVICE_DISABLED",
                    erro: "Este HD esta temporariamente desativado pelo administrador."
                });
            }

            if (row.device_status !== "active") {
                return res.status(401).json({
                    codigo: "DEVICE_REVOKED",
                    erro: "Este dispositivo foi revogado pelo administrador."
                });
            }

            if (row.credential_status !== "active") {
                return res.status(401).json({
                    codigo: "CREDENTIAL_REVOKED",
                    erro: "A credencial deste dispositivo foi revogada. Solicite novo provisionamento."
                });
            }

            if (row.expires_at && new Date(row.expires_at) <= new Date()) {
                return res.status(401).json({
                    codigo: "CREDENTIAL_EXPIRED",
                    erro: "A credencial deste dispositivo expirou. Solicite novo provisionamento."
                });
            }

            const headerDeviceId = req.get("x-device-id");
            if (typeof headerDeviceId === "string" && headerDeviceId.trim() && headerDeviceId.trim() !== row.device_id) {
                return res.status(401).json({
                    codigo: "DEVICE_MISMATCH",
                    erro: "A credencial nao corresponde ao dispositivo informado."
                });
            }

            const rawHeaderVol = req.get("x-hd-volume-serial");
            if (
                typeof rawHeaderVol === "string" &&
                rawHeaderVol.trim() &&
                row.hardware_binding_mode !== "off" &&
                row.bound_volume_serial
            ) {
                const headerVol = normalizeVolumeSerial(rawHeaderVol);
                if (!headerVol || headerVol !== row.bound_volume_serial) {
                    await logAuditEvent(pool, {
                        eventType: "HD_CLONE_SUSPECTED",
                        deviceId: row.device_id,
                        employeeName: row.employee_name,
                        credentialId: row.credential_id,
                        machineName: row.machine_name,
                        ipAddress: clientIp,
                        details: { reason: "VOLUME_SERIAL_MISMATCH_AT_AUTH" }
                    });
                    return res.status(401).json({
                        codigo: "HD_HARDWARE_MISMATCH",
                        erro: "O HD conectado nao corresponde ao HD fisico autorizado para esta credencial."
                    });
                }
            }

            pool.query(
                `UPDATE inventory.device_credentials
                 SET last_used_at = NOW(), last_used_ip = $2
                 WHERE id = $1`,
                [row.credential_id, clientIp]
            ).catch((err) => {
                console.error("Aviso: falha ao atualizar ultimo uso da credencial:", err.message);
            });

            req.auth = {
                type: "device",
                deviceDbId: row.device_db_id,
                deviceId: row.device_id,
                employeeName: row.employee_name,
                credentialId: row.credential_id,
                tokenPrefix: row.token_prefix,
                machineName: row.machine_name,
                expiresAt: row.expires_at
            };

            return next();
        } catch (err) {
            console.error("Erro ao validar credencial do dispositivo:", err.message);
            return res.status(500).json({
                erro: "Erro interno ao validar credencial."
            });
        }
    };
}

module.exports = {
    DEVICE_ID_REGEX,
    sha256Hex,
    timingSafeEqualSecret,
    extractCredentialToken,
    normalizeProvisioningCode,
    isValidDeviceId,
    normalizeVolumeSerial,
    normalizeHexHash,
    normalizeMachineFingerprint,
    generateProvisioningCode,
    generatePermanentHdCode,
    generateDeviceToken,
    getClientIp,
    isMasterKeyAllowedForInventory,
    logAuditEvent,
    createProvisionRateLimiter,
    createActivationThrottle,
    authenticateAdmin,
    createAuthenticateApi
};
