"use strict";

require("dotenv").config({ path: require("path").join(__dirname, "..", ".env") });

const fs = require("fs/promises");
const path = require("path");
const pool = require("../db");

async function runMigrations() {
    const migrationsDir = path.join(__dirname, "..", "migrations");
    const entries = await fs.readdir(migrationsDir, { withFileTypes: true });
    const sqlFiles = entries
        .filter((entry) => entry.isFile() && entry.name.endsWith(".sql"))
        .map((entry) => entry.name)
        .sort();

    if (sqlFiles.length === 0) {
        console.log("Nenhum arquivo .sql encontrado em:", migrationsDir);
        return;
    }

    const client = await pool.connect();
    try {
        for (const filename of sqlFiles) {
            const fullPath = path.join(migrationsDir, filename);
            const sql = await fs.readFile(fullPath, "utf8");
            console.log(`Executando migracao: ${filename}`);
            await client.query("BEGIN");
            try {
                await client.query(sql);
                await client.query("COMMIT");
                console.log(`  OK: ${filename}`);
            } catch (err) {
                await client.query("ROLLBACK").catch(() => {});
                throw new Error(`Falha na migracao ${filename}: ${err.message}`);
            }
        }
    } finally {
        client.release();
    }
}

runMigrations()
    .then(async () => {
        await pool.end();
        console.log("Todas as migracoes foram executadas com sucesso.");
    })
    .catch(async (err) => {
        console.error(err.message);
        await pool.end().catch(() => {});
        process.exit(1);
    });
