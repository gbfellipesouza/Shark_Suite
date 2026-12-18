"use strict";

const crypto = require("crypto");

const ENVELOPE_MAGIC = Buffer.from("SHKAUTH1", "ascii");
const PBKDF2_ITERATIONS = 120000;
const SALT_LEN = 16;
const NONCE_LEN = 16;
const MAC_LEN = 32;

function deriveKeys(deviceId, employeeName, salt) {
    const passphrase = Buffer.from(
        `SharkApp::HDAuth::v1::${deviceId}::${employeeName}`,
        "utf8"
    );
    const dk = crypto.pbkdf2Sync(passphrase, salt, PBKDF2_ITERATIONS, 64, "sha256");
    return {
        encKey: dk.subarray(0, 32),
        macKey: dk.subarray(32, 64)
    };
}

function xorCtrSha256(inputBuf, encKey, nonce) {
    const out = Buffer.allocUnsafe(inputBuf.length);
    const counterBuf = Buffer.allocUnsafe(4);
    let offset = 0;
    let counter = 0;

    while (offset < inputBuf.length) {
        counterBuf.writeUInt32BE(counter, 0);
        const block = crypto
            .createHash("sha256")
            .update(encKey)
            .update(nonce)
            .update(counterBuf)
            .digest();
        const chunkLen = Math.min(32, inputBuf.length - offset);
        for (let i = 0; i < chunkLen; i += 1) {
            out[offset + i] = inputBuf[offset + i] ^ block[i];
        }
        offset += chunkLen;
        counter += 1;
    }

    return out;
}

function computeMac(macKey, salt, nonce, ciphertext, deviceId, employeeName) {
    return crypto
        .createHmac("sha256", macKey)
        .update(ENVELOPE_MAGIC)
        .update(salt)
        .update(nonce)
        .update(ciphertext)
        .update(Buffer.from(deviceId, "utf8"))
        .update(Buffer.from([0x00]))
        .update(Buffer.from(employeeName, "utf8"))
        .digest();
}

function sealDeviceAuthEnvelope(deviceId, employeeName, code) {
    if (!deviceId || !employeeName || !code) {
        throw new Error("deviceId, employeeName e code sao obrigatorios para selar device.auth.");
    }
    const salt = crypto.randomBytes(SALT_LEN);
    const nonce = crypto.randomBytes(NONCE_LEN);
    const { encKey, macKey } = deriveKeys(deviceId, employeeName, salt);

    const plaintext = Buffer.from(
        JSON.stringify({
            v: 1,
            device_id: deviceId,
            employee_name: employeeName,
            code
        }),
        "utf8"
    );
    const ciphertext = xorCtrSha256(plaintext, encKey, nonce);
    const mac = computeMac(macKey, salt, nonce, ciphertext, deviceId, employeeName);

    return Buffer.concat([ENVELOPE_MAGIC, salt, nonce, ciphertext, mac]);
}

function unsealDeviceAuthEnvelope(rawBuffer, deviceId, employeeName) {
    const buf = Buffer.isBuffer(rawBuffer) ? rawBuffer : Buffer.from(rawBuffer);
    const minLen = ENVELOPE_MAGIC.length + SALT_LEN + NONCE_LEN + MAC_LEN + 2;
    if (buf.length < minLen) {
        throw new Error("Envelope device.auth corrompido ou incompleto.");
    }
    if (!buf.subarray(0, ENVELOPE_MAGIC.length).equals(ENVELOPE_MAGIC)) {
        throw new Error("Formato do arquivo device.auth nao reconhecido.");
    }

    const saltStart = ENVELOPE_MAGIC.length;
    const nonceStart = saltStart + SALT_LEN;
    const cipherStart = nonceStart + NONCE_LEN;
    const macStart = buf.length - MAC_LEN;

    const salt = buf.subarray(saltStart, nonceStart);
    const nonce = buf.subarray(nonceStart, cipherStart);
    const ciphertext = buf.subarray(cipherStart, macStart);
    const mac = buf.subarray(macStart);

    const { encKey, macKey } = deriveKeys(deviceId, employeeName, salt);
    const expectedMac = computeMac(macKey, salt, nonce, ciphertext, deviceId, employeeName);

    if (!crypto.timingSafeEqual(mac, expectedMac)) {
        throw new Error("Assinatura de integridade de device.auth invalida para este HD.");
    }

    const plaintext = xorCtrSha256(ciphertext, encKey, nonce);
    const payload = JSON.parse(plaintext.toString("utf8"));
    if (
        !payload ||
        payload.v !== 1 ||
        payload.device_id !== deviceId ||
        payload.employee_name !== employeeName ||
        typeof payload.code !== "string" ||
        !payload.code.trim()
    ) {
        throw new Error("Conteudo de device.auth invalido para este dispositivo.");
    }

    return payload.code.trim();
}

module.exports = {
    ENVELOPE_MAGIC,
    sealDeviceAuthEnvelope,
    unsealDeviceAuthEnvelope
};
