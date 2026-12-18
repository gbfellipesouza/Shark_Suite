const path = require("path");
const fs = require("fs/promises");
const fsConstants = require("fs").constants;
const crypto = require("crypto");

require("dotenv").config({
    path: path.join(__dirname, "..", ".env"),
    quiet: true
});

const pool = require("../db");

const LOCK_KEY = "shark_api_daily_archive";
const DEFAULT_SOURCE_DIR = "./data/reports";
const DEFAULT_DEST_DIR = "./data/reports-permanent";
const DEFAULT_LOG_DIR = "./data/logs";
const DEFAULT_TEMP_DIR = "./data/temp";

function getBrazilTimestampParts(date = new Date()) {
    const parts = new Intl.DateTimeFormat("en-CA", {
        timeZone: "America/Sao_Paulo",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false
    }).formatToParts(date);

    const map = {};
    for (const p of parts) {
        map[p.type] = p.value;
    }

    const hour = map.hour === "24" ? "00" : map.hour;
    return {
        date: `${map.year}-${map.month}-${map.day}`,
        compact: `${map.year}${map.month}${map.day}_${hour}${map.minute}${map.second}`,
        isoLike: `${map.year}-${map.month}-${map.day} ${hour}:${map.minute}:${map.second}`
    };
}

function parseArgs(argv) {
    const options = {
        dryRun: false,
        sourceOverride: null,
        destOverride: null,
        minAgeSeconds: 3
    };

    for (let i = 0; i < argv.length; i++) {
        const arg = argv[i];
        if (arg === "--dry-run") {
            options.dryRun = true;
        } else if (arg === "--source" && i + 1 < argv.length) {
            options.sourceOverride = argv[++i];
        } else if (arg === "--dest" && i + 1 < argv.length) {
            options.destOverride = argv[++i];
        } else if (arg === "--min-age-seconds" && i + 1 < argv.length) {
            const parsed = Number(argv[++i]);
            if (!Number.isFinite(parsed) || parsed < 0) {
                throw new Error(`Valor invalido para --min-age-seconds: ${argv[i]}`);
            }
            options.minAgeSeconds = parsed;
        } else {
            throw new Error(`Argumento desconhecido ou incompleto: ${arg}`);
        }
    }

    return options;
}

function isInsideRoot(root, target) {
    const relative = path.relative(root, target);
    return (
        relative === "" ||
        (
            relative !== ".." &&
            !relative.startsWith(`..${path.sep}`) &&
            !path.isAbsolute(relative)
        )
    );
}

function isEligibleTxtFile(name) {
    if (!name || name.startsWith(".")) {
        return false;
    }
    const lower = name.toLowerCase();
    if (lower.endsWith(".tmp")) {
        return false;
    }
    return path.extname(lower) === ".txt";
}

async function existsPath(targetPath) {
    try {
        await fs.lstat(targetPath);
        return true;
    } catch (err) {
        if (err.code === "ENOENT") {
            return false;
        }
        throw err;
    }
}

async function buildUniqueDestPath(intendedDestPath) {
    if (!(await existsPath(intendedDestPath))) {
        return { finalPath: intendedDestPath, collisionRenamed: false };
    }

    const dir = path.dirname(intendedDestPath);
    const ext = path.extname(intendedDestPath);
    const stem = path.basename(intendedDestPath, ext);
    const stamp = getBrazilTimestampParts().compact;

    for (let attempt = 0; attempt < 10; attempt++) {
        const rand = crypto.randomBytes(3).toString("hex");
        const candidate = path.join(dir, `${stem}_arquivado_${stamp}_${rand}${ext}`);
        if (!(await existsPath(candidate))) {
            return { finalPath: candidate, collisionRenamed: true };
        }
    }

    throw new Error(`Nao foi possivel gerar nome unico sem colisao para: ${intendedDestPath}`);
}

async function collectEmployeeTxtFiles(realSourceRoot, minAgeMs) {
    const files = [];
    const topDirs = [];
    let skippedRecent = 0;
    const nowMs = Date.now();

    const rootEntries = await fs.readdir(realSourceRoot, { withFileTypes: true });

    async function walkSubdir(dirPath) {
        const entries = await fs.readdir(dirPath, { withFileTypes: true });
        for (const entry of entries) {
            if (entry.isSymbolicLink() || entry.name.startsWith(".")) {
                continue;
            }
            const fullPath = path.join(dirPath, entry.name);
            const info = await fs.lstat(fullPath);
            if (info.isSymbolicLink()) {
                continue;
            }
            if (info.isDirectory()) {
                await walkSubdir(fullPath);
            } else if (info.isFile() && isEligibleTxtFile(entry.name)) {
                if (minAgeMs > 0 && nowMs - info.mtimeMs < minAgeMs) {
                    skippedRecent++;
                    continue;
                }
                files.push(fullPath);
            }
        }
    }

    for (const entry of rootEntries) {
        if (entry.isSymbolicLink()) {
            continue;
        }
        const lowerName = entry.name.toLowerCase();
        if (lowerName === "legado" || lowerName.startsWith(".")) {
            continue;
        }
        const fullPath = path.join(realSourceRoot, entry.name);
        const info = await fs.lstat(fullPath);
        if (info.isSymbolicLink() || !info.isDirectory()) {
            continue;
        }
        topDirs.push(fullPath);
        await walkSubdir(fullPath);
    }

    files.sort((a, b) => a.localeCompare(b, "pt-BR"));
    return { files, topDirs, skippedRecent };
}

async function cleanupEmptySubdirs(topDirs) {
    let removedCount = 0;

    async function removeIfEmptyRecursive(dirPath, isTopLevel) {
        const entries = await fs.readdir(dirPath, { withFileTypes: true });
        for (const entry of entries) {
            if (entry.isSymbolicLink() || entry.name.startsWith(".")) {
                continue;
            }
            const childPath = path.join(dirPath, entry.name);
            const info = await fs.lstat(childPath);
            if (!info.isSymbolicLink() && info.isDirectory()) {
                await removeIfEmptyRecursive(childPath, false);
            }
        }

        if (!isTopLevel) {
            const remaining = await fs.readdir(dirPath);
            if (remaining.length === 0) {
                await fs.rmdir(dirPath);
                removedCount++;
            }
        }
    }

    for (const topDir of topDirs) {
        if (await existsPath(topDir)) {
            await removeIfEmptyRecursive(topDir, true);
        }
    }

    return removedCount;
}

async function main() {
    const startTime = Date.now();
    const options = parseArgs(process.argv.slice(2));
    const startedParts = getBrazilTimestampParts();

    const sourceRoot = path.resolve(
        options.sourceOverride || process.env.REPORTS_DIR || DEFAULT_SOURCE_DIR
    );
    const destRoot = path.resolve(
        options.destOverride || process.env.PERMANENT_REPORTS_DIR || DEFAULT_DEST_DIR
    );
    const logDir = path.resolve(process.env.ARCHIVE_LOG_DIR || DEFAULT_LOG_DIR);
    const tempDir = path.resolve(process.env.ARCHIVE_TEMP_DIR || DEFAULT_TEMP_DIR);
    const lockFilePath = path.join(tempDir, "archive.lock");

    await fs.mkdir(logDir, { recursive: true });
    await fs.mkdir(tempDir, { recursive: true });

    const logFilePath = path.join(logDir, `arquivamento-${startedParts.date}.log`);
    const logLines = [];

    function log(level, message) {
        const line = `[${getBrazilTimestampParts().isoLike}] [${level}] ${message}`;
        logLines.push(line);
        if (level === "ERROR") {
            console.error(line);
        } else {
            console.log(line);
        }
    }

    let lockClient = null;
    let lockHeld = false;
    let lockFileCreated = false;

    const summary = {
        timestamp: new Date().toISOString(),
        localTime: startedParts.isoLike,
        dryRun: options.dryRun,
        sourceRoot,
        destRoot,
        found: 0,
        moved: 0,
        dbUpdated: 0,
        collisionsRenamed: 0,
        skippedRecent: 0,
        emptyDirsRemoved: 0,
        errors: 0,
        durationMs: 0,
        errorDetails: []
    };

    try {
        lockClient = await pool.connect();
        const lockRes = await lockClient.query(
            "SELECT pg_try_advisory_lock(hashtext($1)) AS locked",
            [LOCK_KEY]
        );
        lockHeld = Boolean(lockRes.rows[0]?.locked);

        if (!lockHeld) {
            log("WARN", "Outra execucao de arquivamento ja esta em andamento (advisory lock ativo). Encerrando.");
            return;
        }

        if (!options.dryRun) {
            await fs.writeFile(
                lockFilePath,
                JSON.stringify({ pid: process.pid, startedAt: startedParts.isoLike }),
                "utf8"
            );
            lockFileCreated = true;
            await fs.mkdir(destRoot, { recursive: true });
        }

        const realSourceRoot = await fs.realpath(sourceRoot);
        const destRootResolved = (await existsPath(destRoot))
            ? await fs.realpath(destRoot)
            : destRoot;

        log(
            "INFO",
            `Iniciando arquivamento (dryRun=${options.dryRun}, minAgeSeconds=${options.minAgeSeconds}) de "${realSourceRoot}" para "${destRootResolved}"`
        );

        const scan = await collectEmployeeTxtFiles(
            realSourceRoot,
            options.minAgeSeconds * 1000
        );
        summary.found = scan.files.length;
        summary.skippedRecent = scan.skippedRecent;

        log(
            "INFO",
            `Varredura concluida: ${scan.files.length} arquivo(s) elegivel(is), ${scan.skippedRecent} ignorado(s) por modificacao recente.`
        );

        for (const sourceFile of scan.files) {
            let dbClient = null;
            let transactionStarted = false;
            let destinationCreated = false;
            let sourceRemoved = false;
            let finalDestPath = null;
            let realSource = null;

            try {
                realSource = await fs.realpath(sourceFile);
                if (!isInsideRoot(realSourceRoot, realSource)) {
                    throw new Error(`Origem fora da raiz autorizada: ${realSource}`);
                }

                const relPath = path.relative(realSourceRoot, realSource);
                const intendedDest = path.join(destRootResolved, relPath);

                if (!isInsideRoot(destRootResolved, intendedDest)) {
                    throw new Error(`Destino fora da raiz autorizada: ${intendedDest}`);
                }

                const destResolution = await buildUniqueDestPath(intendedDest);
                finalDestPath = destResolution.finalPath;
                if (destResolution.collisionRenamed) {
                    summary.collisionsRenamed++;
                    log(
                        "WARN",
                        `Colisao detectada em "${intendedDest}". Sera salvo como "${finalDestPath}".`
                    );
                }

                dbClient = await pool.connect();
                await dbClient.query("BEGIN");
                transactionStarted = true;

                const existing = await dbClient.query(
                    `SELECT id, report_path, report_filename
                     FROM inventory.inventories
                     WHERE lower(replace(report_path, '/', '\\')) = lower($1)
                     FOR UPDATE`,
                    [realSource]
                );

                if (options.dryRun) {
                    await dbClient.query("ROLLBACK");
                    transactionStarted = false;

                    summary.moved++;
                    summary.dbUpdated += existing.rowCount;
                    log(
                        "DRY-RUN",
                        `Mover "${relPath}" -> "${finalDestPath}" (registros DB afetados: ${existing.rowCount})`
                    );
                    continue;
                }

                await fs.mkdir(path.dirname(finalDestPath), { recursive: true });
                await fs.copyFile(realSource, finalDestPath, fsConstants.COPYFILE_EXCL);
                destinationCreated = true;

                const canonicalDest = await fs.realpath(finalDestPath);

                let updatedCount = 0;
                if (existing.rowCount > 0) {
                    const ids = existing.rows.map(r => r.id);
                    const updRes = await dbClient.query(
                        `UPDATE inventory.inventories
                         SET report_path = $1,
                             report_filename = $2
                         WHERE id = ANY($3::bigint[])`,
                        [canonicalDest, path.basename(canonicalDest), ids]
                    );
                    updatedCount = updRes.rowCount;
                }

                await fs.unlink(realSource);
                sourceRemoved = true;

                await dbClient.query("COMMIT");
                transactionStarted = false;

                summary.moved++;
                summary.dbUpdated += updatedCount;
                log(
                    "INFO",
                    `Arquivado "${relPath}" -> "${canonicalDest}" (DB atualizados: ${updatedCount})`
                );
            } catch (fileErr) {
                if (dbClient && transactionStarted) {
                    await dbClient.query("ROLLBACK").catch(rbErr => {
                        log("ERROR", `Falha no ROLLBACK para "${sourceFile}": ${rbErr.message}`);
                    });
                    transactionStarted = false;
                }

                if (!options.dryRun && destinationCreated && finalDestPath) {
                    try {
                        if (sourceRemoved && realSource && !(await existsPath(realSource))) {
                            await fs.copyFile(finalDestPath, realSource, fsConstants.COPYFILE_EXCL);
                        }
                        if (await existsPath(finalDestPath)) {
                            await fs.unlink(finalDestPath);
                        }
                    } catch (restoreErr) {
                        log(
                            "ERROR",
                            `Falha na compensacao fisica de "${sourceFile}": ${restoreErr.message}`
                        );
                    }
                }

                summary.errors++;
                const detail = { file: sourceFile, error: fileErr.message };
                summary.errorDetails.push(detail);
                log("ERROR", `Erro ao arquivar "${sourceFile}": ${fileErr.message}`);
            } finally {
                if (dbClient) {
                    dbClient.release();
                }
            }
        }

        if (!options.dryRun) {
            summary.emptyDirsRemoved = await cleanupEmptySubdirs(scan.topDirs);
            log("INFO", `Subpastas vazias removidas: ${summary.emptyDirsRemoved}`);
        }

        summary.durationMs = Date.now() - startTime;
        log(
            "INFO",
            `Resumo final: found=${summary.found}, moved=${summary.moved}, dbUpdated=${summary.dbUpdated}, collisionsRenamed=${summary.collisionsRenamed}, skippedRecent=${summary.skippedRecent}, emptyDirsRemoved=${summary.emptyDirsRemoved}, errors=${summary.errors}, durationMs=${summary.durationMs}`
        );

        if (summary.errors > 0) {
            process.exitCode = 1;
        }
    } finally {
        summary.durationMs = Date.now() - startTime;

        if (lockFileCreated) {
            await fs.unlink(lockFilePath).catch(() => {});
        }

        if (lockClient) {
            if (lockHeld) {
                await lockClient
                    .query("SELECT pg_advisory_unlock(hashtext($1))", [LOCK_KEY])
                    .catch(() => {});
            }
            lockClient.release();
        }

        if (logLines.length > 0) {
            await fs
                .appendFile(logFilePath, logLines.join("\n") + "\n", "utf8")
                .catch(err => console.error("Falha ao gravar log:", err.message));
        }

        if (!options.sourceOverride) {
            const summaryPath = path.join(logDir, "ultimo-arquivamento.json");
            await fs
                .writeFile(summaryPath, JSON.stringify(summary, null, 2), "utf8")
                .catch(err => console.error("Falha ao gravar resumo JSON:", err.message));
        }

        await pool.end().catch(() => {});
    }
}

main().catch(err => {
    console.error(`[FATAL] ${err.stack || err.message}`);
    process.exitCode = 1;
});
