
const express = require("express");
const fs = require("fs/promises");
const fsConstants = require("fs").constants;
const path = require("path");
const { randomUUID } = require("crypto");

const MAX_REPORT_SIZE = 10 * 1024 * 1024;

const REPORT_ROOTS = {
    normal: () => process.env.REPORTS_DIR,
    permanent: () =>
        process.env.PERMANENT_REPORTS_DIR ||
        "./data/reports-permanent"
};

class ReportManagerError extends Error {
    constructor(status, message) {
        super(message);
        this.status = status;
    }
}

function getRootPath(rootName) {
    const resolver = REPORT_ROOTS[rootName];

    if (!resolver) {
        throw new ReportManagerError(400, "Raiz de relatórios inválida.");
    }

    const configuredPath = resolver();

    if (!configuredPath) {
        throw new ReportManagerError(500, "Diretório não configurado.");
    }

    return path.resolve(configuredPath);
}

function validateRelativePath(relativePath) {
    if (
        typeof relativePath !== "string" ||
        relativePath.includes("\0") ||
        path.isAbsolute(relativePath) ||
        /^[a-zA-Z]:/.test(relativePath)
    ) {
        throw new ReportManagerError(400, "Caminho inválido.");
    }

    const parts = relativePath.split(/[\\/]+/).filter(Boolean);

    if (
        parts.some(part =>
            part === "." ||
            part === ".." ||
            part.includes(":")
        )
    ) {
        throw new ReportManagerError(400, "Caminho inválido.");
    }

    return parts;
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

async function getRealRoot(rootName) {
    const configuredRoot = getRootPath(rootName);

    try {
        const realRoot = await fs.realpath(configuredRoot);
        const stat = await fs.stat(realRoot);

        if (!stat.isDirectory()) {
            throw new ReportManagerError(
                500,
                "A raiz configurada não é uma pasta."
            );
        }

        return realRoot;
    } catch (error) {
        if (error instanceof ReportManagerError) {
            throw error;
        }

        if (error.code === "ENOENT") {
            throw new ReportManagerError(
                503,
                "Esta pasta de relatórios ainda não está disponível."
            );
        }

        throw error;
    }
}

// Resolve caminhos existentes e rejeita links simbólicos
// em todos os componentes abaixo da raiz autorizada.
async function resolveExistingPath(rootName, relativePath) {
    const root = await getRealRoot(rootName);
    const parts = validateRelativePath(relativePath);

    let current = root;

    for (const part of parts) {
        current = path.join(current, part);

        if (!isInsideRoot(root, current)) {
            throw new ReportManagerError(
                403,
                "Acesso ao caminho bloqueado."
            );
        }

        const info = await fs.lstat(current);

        if (info.isSymbolicLink()) {
            throw new ReportManagerError(
                403,
                "Links simbólicos não são permitidos."
            );
        }
    }

    const realTarget = await fs.realpath(current);

    if (!isInsideRoot(root, realTarget)) {
        throw new ReportManagerError(
            403,
            "Acesso ao caminho bloqueado."
        );
    }

    return {
        root,
        target: realTarget
    };
}

function isTxtFile(filename) {
    return path.extname(filename).toLowerCase() === ".txt";
}

function handleError(res, error) {
    if (error instanceof ReportManagerError) {
        return res.status(error.status).json({
            error: error.message
        });
    }

    if (error.code === "ENOENT") {
        return res.status(404).json({
            error: "Arquivo ou pasta não encontrado."
        });
    }

    if (error.code === "EEXIST") {
        return res.status(409).json({
            error: "Já existe um arquivo com esse nome."
        });
    }

    if (error.code === "EACCES" || error.code === "EPERM") {
        return res.status(403).json({
            error: "Sem permissão para acessar este caminho."
        });
    }

    console.error("[ReportManager]", error);

    return res.status(500).json({
        error: "Erro interno ao acessar os relatórios."
    });
}

async function removeTemporaryFile(filePath) {
    if (!filePath) {
        return;
    }

    try {
        await fs.unlink(filePath);
    } catch (error) {
        if (error.code !== "ENOENT") {
            console.error(
                "[ReportManager] Erro ao remover arquivo temporário:",
                error
            );
        }
    }
}

function createReportManagerRouter({ pool, authenticateApi }) {
    if (!pool || typeof pool.query !== "function") {
        throw new Error("Pool do PostgreSQL não informado.");
    }

    if (typeof authenticateApi !== "function") {
        throw new Error("Middleware de autenticação não informado.");
    }

    const router = express.Router();

    router.use(authenticateApi);

    // --------------------------------------------------
    // LISTAR PASTAS E RELATÓRIOS
    // GET /api/reports?root=normal&path=Tecnico01/2026
    // --------------------------------------------------

    router.get("/", async (req, res) => {
        try {
            const rootName = req.query.root || "normal";
            const relativePath = req.query.path || "";

            const { target } = await resolveExistingPath(
                rootName,
                relativePath
            );

            const stat = await fs.stat(target);

            if (!stat.isDirectory()) {
                throw new ReportManagerError(
                    400,
                    "O caminho informado não é uma pasta."
                );
            }

            const entries = await fs.readdir(target, {
                withFileTypes: true
            });

            const items = [];

            for (const entry of entries) {
                if (entry.isSymbolicLink()) {
                    continue;
                }

                const fullPath = path.join(target, entry.name);
                const info = await fs.stat(fullPath);

                if (entry.isDirectory()) {
                    items.push({
                        name: entry.name,
                        type: "directory",
                        size: null,
                        modifiedAt: info.mtime
                    });

                    continue;
                }

                if (entry.isFile() && isTxtFile(entry.name)) {
                    items.push({
                        name: entry.name,
                        type: "file",
                        size: info.size,
                        modifiedAt: info.mtime
                    });
                }
            }

            items.sort((a, b) => {
                if (a.type !== b.type) {
                    return a.type === "directory" ? -1 : 1;
                }

                return a.name.localeCompare(b.name, "pt-BR");
            });

            return res.json({
                root: rootName,
                path: relativePath,
                items
            });
        } catch (error) {
            return handleError(res, error);
        }
    });

    // --------------------------------------------------
    // PESQUISAR RELATÓRIOS POR IATR, NOME OU CAMINHO
    // GET /api/reports/search?q=202033&root=all&scope=all
    // --------------------------------------------------

    router.get("/search", async (req, res) => {
        try {
            const q = String(req.query.q || "").trim();
            const rootFilter = String(req.query.root || "all");
            const scope = String(req.query.scope || "all");

            if (!["all", "normal", "permanent"].includes(rootFilter)) {
                throw new ReportManagerError(400, "Raiz de relatórios inválida.");
            }

            if (!["all", "legado"].includes(scope)) {
                throw new ReportManagerError(400, "Escopo de busca inválido.");
            }

            if (!q) {
                return res.json({ query: q, total: 0, items: [] });
            }

            const roots = {};
            if (rootFilter === "all" || rootFilter === "normal") {
                try {
                    roots.normal = await getRealRoot("normal");
                } catch {
                    roots.normal = null;
                }
            }
            if (rootFilter === "all" || rootFilter === "permanent") {
                try {
                    roots.permanent = await getRealRoot("permanent");
                } catch {
                    roots.permanent = null;
                }
            }

            const seen = new Set();
            const items = [];
            const maxResults = 200;
            const qLower = q.toLowerCase();

            function matchesScope(relPosix) {
                if (scope === "legado") {
                    return relPosix.toLowerCase().startsWith("legado/");
                }
                return true;
            }

            function resolveRootForPath(fullPath) {
                const resolved = path.resolve(fullPath);
                for (const [rootName, rootDir] of Object.entries(roots)) {
                    if (rootDir && isInsideRoot(rootDir, resolved)) {
                        const rel = path.relative(rootDir, resolved).split(path.sep).join("/");
                        if (rel && !rel.startsWith("..")) {
                            return { rootName, relPosix: rel, resolved };
                        }
                    }
                }
                return null;
            }

            async function addCandidate(fullPath, extra = {}) {
                if (items.length >= maxResults) {
                    return;
                }
                const loc = resolveRootForPath(fullPath);
                if (!loc || !matchesScope(loc.relPosix)) {
                    return;
                }
                const key = loc.resolved.toLowerCase();
                if (seen.has(key)) {
                    return;
                }
                let stat;
                try {
                    const linfo = await fs.lstat(loc.resolved);
                    if (linfo.isSymbolicLink() || !linfo.isFile()) {
                        return;
                    }
                    stat = linfo;
                } catch {
                    return;
                }
                if (!isTxtFile(loc.relPosix)) {
                    return;
                }
                seen.add(key);
                const filename = path.basename(loc.relPosix);
                const parentRel = path.posix.dirname(loc.relPosix);
                const rootTitle =
                    loc.rootName === "permanent"
                        ? "Permanentes"
                        : loc.relPosix.toLowerCase().startsWith("legado/")
                        ? "Legado"
                        : "Relatorios";
                const locationLabel =
                    parentRel && parentRel !== "."
                        ? `${rootTitle} / ${parentRel.replace(/\//g, " / ")}`
                        : rootTitle;

                items.push({
                    name: filename,
                    type: "file",
                    root: loc.rootName,
                    path: loc.relPosix,
                    size: stat.size,
                    modifiedAt: stat.mtime,
                    iatr: extra.iatr || null,
                    isClone: Boolean(extra.isClone),
                    location: locationLabel
                });
            }

            // 1) Consulta rapida no PostgreSQL (cobre Relatorios, Permanentes e Legado indexados)
            const escaped = q.replace(/[\\%_]/g, "\\$&");
            const likePattern = `%${escaped}%`;
            const dbRes = await pool.query(
                `SELECT i.report_path, i.report_filename, i.is_clone, a.iatr
                 FROM inventory.inventories i
                 LEFT JOIN inventory.assets a ON a.id = i.asset_id
                 WHERE i.report_path IS NOT NULL
                   AND (
                     COALESCE(a.iatr, '') ILIKE $1 ESCAPE '\\'
                     OR COALESCE(i.report_filename, '') ILIKE $1 ESCAPE '\\'
                     OR i.report_path ILIKE $1 ESCAPE '\\'
                   )
                 ORDER BY i.id DESC
                 LIMIT 250`,
                [likePattern]
            );

            for (const row of dbRes.rows) {
                if (items.length >= maxResults) {
                    break;
                }
                await addCandidate(row.report_path, {
                    iatr: row.iatr,
                    isClone: row.is_clone
                });
            }

            // 2) Varredura leve no disco para encontrar TXT nao indexados no banco (ex.: Legado antigo)
            const deadline = Date.now() + 2500;
            async function walkDir(dir, rootName, relPrefix) {
                if (items.length >= maxResults || Date.now() > deadline) {
                    return;
                }
                let entries;
                try {
                    entries = await fs.readdir(dir, { withFileTypes: true });
                } catch {
                    return;
                }
                for (const entry of entries) {
                    if (items.length >= maxResults || Date.now() > deadline) {
                        break;
                    }
                    if (entry.isSymbolicLink()) {
                        continue;
                    }
                    const full = path.join(dir, entry.name);
                    const rel = relPrefix ? `${relPrefix}/${entry.name}` : entry.name;
                    if (entry.isDirectory()) {
                        await walkDir(full, rootName, rel);
                    } else if (entry.isFile() && isTxtFile(entry.name)) {
                        if (
                            entry.name.toLowerCase().includes(qLower) ||
                            rel.toLowerCase().includes(qLower)
                        ) {
                            await addCandidate(full);
                        }
                    }
                }
            }

            for (const [rootName, rootDir] of Object.entries(roots)) {
                if (!rootDir || items.length >= maxResults || Date.now() > deadline) {
                    continue;
                }
                if (scope === "legado" && rootName === "normal") {
                    await walkDir(path.join(rootDir, "Legado"), rootName, "Legado");
                } else if (scope === "all") {
                    await walkDir(rootDir, rootName, "");
                }
            }

            items.sort((a, b) => new Date(b.modifiedAt) - new Date(a.modifiedAt));

            return res.json({
                query: q,
                total: items.length,
                items
            });
        } catch (error) {
            return handleError(res, error);
        }
    });

    // --------------------------------------------------
    // ABRIR RELATÓRIO TXT
    // GET /api/reports/file?root=normal&path=Tecnico01/arquivo.txt
    // --------------------------------------------------

    router.get("/file", async (req, res) => {
        try {
            const rootName = req.query.root || "normal";
            const relativePath = req.query.path;

            if (!relativePath || !isTxtFile(relativePath)) {
                throw new ReportManagerError(
                    400,
                    "Informe o caminho de um arquivo TXT."
                );
            }

            const { target } = await resolveExistingPath(
                rootName,
                relativePath
            );

            const stat = await fs.stat(target);

            if (!stat.isFile()) {
                throw new ReportManagerError(
                    400,
                    "O caminho informado não é um arquivo."
                );
            }

            if (stat.size > MAX_REPORT_SIZE) {
                throw new ReportManagerError(
                    413,
                    "O relatório excede o limite de 10 MB."
                );
            }

            const content = await fs.readFile(target, "utf8");

            return res.json({
                root: rootName,
                path: relativePath,
                content
            });
        } catch (error) {
            return handleError(res, error);
        }
    });

    // --------------------------------------------------
    // EDITAR RELATÓRIO TXT
    // PUT /api/reports/file
    // --------------------------------------------------

    router.put("/file", async (req, res) => {
        let client;
        let transactionStarted = false;
        let temporaryPath;
        let originalContent;
        let fileReplaced = false;
        let target;

        try {
            const {
                root: rootName,
                path: relativePath,
                content
            } = req.body || {};

            if (
                typeof content !== "string" ||
                Buffer.byteLength(content, "utf8") > MAX_REPORT_SIZE
            ) {
                throw new ReportManagerError(
                    400,
                    "Conteúdo inválido ou maior que 10 MB."
                );
            }

            if (!relativePath || !isTxtFile(relativePath)) {
                throw new ReportManagerError(
                    400,
                    "Informe o caminho de um arquivo TXT."
                );
            }

            const resolved = await resolveExistingPath(
                rootName || "normal",
                relativePath
            );

            target = resolved.target;

            const stat = await fs.stat(target);

            if (!stat.isFile()) {
                throw new ReportManagerError(
                    400,
                    "O caminho informado não é um arquivo."
                );
            }

            if (stat.size > MAX_REPORT_SIZE) {
                throw new ReportManagerError(
                    413,
                    "O relatório original excede o limite de 10 MB."
                );
            }

            // Preserva o conteúdo anterior em memória para compensação.
            originalContent = await fs.readFile(target);

            client = await pool.connect();

            await client.query("BEGIN");
            transactionStarted = true;

            const existing = await client.query(
                `SELECT id
                 FROM inventory.inventories
                 WHERE report_path = $1
                 FOR UPDATE`,
                [target]
            );

            if (existing.rowCount > 1) {
                throw new ReportManagerError(
                    409,
                    "Existem registros duplicados para este relatório."
                );
            }

            // Cria o temporário no mesmo diretório para permitir rename.
            temporaryPath = path.join(
                path.dirname(target),
                `.report-${randomUUID()}.tmp`
            );

            await fs.writeFile(temporaryPath, content, {
                encoding: "utf8",
                flag: "wx"
            });

            if (existing.rowCount === 1) {
                await client.query(
                    `UPDATE inventory.inventories
                     SET report_content = $1
                     WHERE id = $2`,
                    [content, existing.rows[0].id]
                );
            }

            // Substituição atômica no mesmo volume.
            await fs.rename(temporaryPath, target);
            temporaryPath = null;
            fileReplaced = true;

            await client.query("COMMIT");
            transactionStarted = false;

            return res.json({
                success: true,
                message: "Relatório salvo."
            });
        } catch (error) {
            if (transactionStarted && client) {
                try {
                    await client.query("ROLLBACK");
                } catch (rollbackError) {
                    console.error(
                        "[ReportManager] Erro no rollback da edição:",
                        rollbackError
                    );
                }
            }

            // Se o banco falhar depois da substituição,
            // tenta restaurar o conteúdo anterior.
            if (fileReplaced && target && originalContent) {
                let restorePath;

                try {
                    restorePath = path.join(
                        path.dirname(target),
                        `.restore-${randomUUID()}.tmp`
                    );

                    await fs.writeFile(restorePath, originalContent, {
                        flag: "wx"
                    });

                    await fs.rename(restorePath, target);
                    restorePath = null;
                } catch (restoreError) {
                    console.error(
                        "[ReportManager] Falha ao restaurar relatório:",
                        restoreError
                    );
                } finally {
                    await removeTemporaryFile(restorePath);
                }
            }

            return handleError(res, error);
        } finally {
            await removeTemporaryFile(temporaryPath);

            if (client) {
                client.release();
            }
        }
    });

    // --------------------------------------------------
    // MOVER PASTA ENTRE PASTAS OU RAIZES
    // POST /api/reports/move  (quando "sourcePath" aponta para uma pasta)
    // Atualiza no banco o report_path de todos os relatorios dentro dela.
    // --------------------------------------------------

    async function moveReportDirectory(
        res,
        source,
        sourcePath,
        destinationRoot,
        destinationPath
    ) {
        let client;
        let transactionStarted = false;
        let movedByRename = false;
        let copiedCrossDevice = false;
        let sourceRemoved = false;

        const sourceDir = source.target;
        let destinationDir;

        try {
            if (sourceDir === source.root) {
                throw new ReportManagerError(
                    400,
                    "A pasta raiz de relatorios nao pode ser movida."
                );
            }

            const destinationFolder = await resolveExistingPath(
                destinationRoot || "normal",
                destinationPath
            );

            const destinationStat = await fs.stat(destinationFolder.target);

            if (!destinationStat.isDirectory()) {
                throw new ReportManagerError(
                    400,
                    "O destino precisa ser uma pasta existente."
                );
            }

            const sourceLower = sourceDir.toLowerCase();
            const destFolderLower = destinationFolder.target.toLowerCase();

            if (
                destFolderLower === sourceLower ||
                destFolderLower.startsWith(sourceLower + path.sep)
            ) {
                throw new ReportManagerError(
                    400,
                    "Nao e possivel mover uma pasta para dentro dela mesma."
                );
            }

            destinationDir = path.join(
                destinationFolder.target,
                path.basename(sourceDir)
            );

            if (!isInsideRoot(destinationFolder.root, destinationDir)) {
                throw new ReportManagerError(
                    403,
                    "Destino fora da pasta autorizada."
                );
            }

            if (sourceLower === destinationDir.toLowerCase()) {
                throw new ReportManagerError(
                    400,
                    "A pasta ja esta neste local."
                );
            }

            try {
                await fs.lstat(destinationDir);
                throw new ReportManagerError(
                    409,
                    "Ja existe um arquivo ou pasta com esse nome no destino."
                );
            } catch (error) {
                if (error instanceof ReportManagerError) {
                    throw error;
                }
                if (error.code !== "ENOENT") {
                    throw error;
                }
            }

            const sourcePrefix = sourceDir + path.sep;
            const destinationPrefix = destinationDir + path.sep;

            client = await pool.connect();
            await client.query("BEGIN");
            transactionStarted = true;

            await client.query(
                `SELECT id FROM inventory.inventories
                 WHERE lower(left(report_path, char_length($1))) = lower($1)
                 FOR UPDATE`,
                [sourcePrefix]
            );

            try {
                await fs.rename(sourceDir, destinationDir);
                movedByRename = true;
            } catch (renameErr) {
                if (renameErr.code === "EXDEV") {
                    await fs.cp(sourceDir, destinationDir, {
                        recursive: true,
                        force: false,
                        errorOnExist: true
                    });
                    copiedCrossDevice = true;
                } else if (renameErr.code === "EBUSY") {
                    throw new ReportManagerError(
                        409,
                        "A pasta ou um arquivo dentro dela esta em uso no servidor."
                    );
                } else {
                    throw renameErr;
                }
            }

            const updated = await client.query(
                `UPDATE inventory.inventories
                 SET report_path = $2 || substr(report_path, char_length($1) + 1)
                 WHERE lower(left(report_path, char_length($1))) = lower($1)`,
                [sourcePrefix, destinationPrefix]
            );

            if (copiedCrossDevice) {
                await fs.rm(sourceDir, { recursive: true, force: true });
                sourceRemoved = true;
            }

            await client.query("COMMIT");
            transactionStarted = false;

            const relativeDest = destinationPath
                ? path.join(destinationPath, path.basename(sourceDir))
                : path.basename(sourceDir);

            return res.json({
                success: true,
                message: "Pasta movida.",
                sourcePath,
                destinationPath: relativeDest,
                updatedReports: updated.rowCount
            });
        } catch (error) {
            if (transactionStarted && client) {
                try {
                    await client.query("ROLLBACK");
                } catch (rollbackError) {
                    console.error(
                        "[ReportManager] Erro no rollback da movimentacao de pasta:",
                        rollbackError
                    );
                }
            }

            if (movedByRename && destinationDir) {
                try {
                    await fs.rename(destinationDir, sourceDir);
                } catch (restoreError) {
                    console.error(
                        "[ReportManager] Falha ao restaurar pasta movida:",
                        restoreError
                    );
                }
            } else if (copiedCrossDevice && destinationDir) {
                try {
                    if (sourceRemoved) {
                        await fs.cp(destinationDir, sourceDir, {
                            recursive: true,
                            force: false,
                            errorOnExist: true
                        });
                    }
                    await fs.rm(destinationDir, { recursive: true, force: true });
                } catch (restoreError) {
                    console.error(
                        "[ReportManager] Falha ao restaurar pasta copiada:",
                        restoreError
                    );
                }
            }

            return handleError(res, error);
        } finally {
            if (client) {
                client.release();
            }
        }
    }

    // Se a origem for uma pasta, trata aqui; senao segue para a
    // movimentacao de relatorio TXT logo abaixo.
    router.post("/move", async (req, res, next) => {
        try {
            const {
                sourceRoot,
                sourcePath,
                destinationRoot,
                destinationPath
            } = req.body || {};

            if (
                typeof sourcePath !== "string" ||
                !sourcePath.trim() ||
                typeof destinationPath !== "string"
            ) {
                return next();
            }

            const source = await resolveExistingPath(
                sourceRoot || "normal",
                sourcePath
            );

            const stat = await fs.stat(source.target);

            if (!stat.isDirectory()) {
                return next();
            }

            return await moveReportDirectory(
                res,
                source,
                sourcePath,
                destinationRoot,
                destinationPath
            );
        } catch (error) {
            return handleError(res, error);
        }
    });

    // --------------------------------------------------
    // MOVER RELATÓRIO ENTRE PASTAS OU RAÍZES
    // POST /api/reports/move
    // --------------------------------------------------

    router.post("/move", async (req, res) => {
        let client;
        let transactionStarted = false;

        let sourceTarget;
        let destinationTarget;

        let destinationCreated = false;
        let sourceRemoved = false;

        try {
            const {
                sourceRoot,
                sourcePath,
                destinationRoot,
                destinationPath
            } = req.body || {};

            if (
                !sourcePath ||
                typeof destinationPath !== "string" ||
                !isTxtFile(sourcePath)
            ) {
                throw new ReportManagerError(
                    400,
                    "Informe o arquivo de origem e a pasta de destino."
                );
            }

            const source = await resolveExistingPath(
                sourceRoot || "normal",
                sourcePath
            );

            const destinationFolder = await resolveExistingPath(
                destinationRoot || "normal",
                destinationPath
            );

            const sourceStat = await fs.stat(source.target);
            const destinationStat = await fs.stat(
                destinationFolder.target
            );

            if (!sourceStat.isFile()) {
                throw new ReportManagerError(
                    400,
                    "A origem não é um arquivo."
                );
            }

            if (!destinationStat.isDirectory()) {
                throw new ReportManagerError(
                    400,
                    "O destino precisa ser uma pasta existente."
                );
            }

            if (sourceStat.size > MAX_REPORT_SIZE) {
                throw new ReportManagerError(
                    413,
                    "O relatório excede o limite de 10 MB."
                );
            }

            sourceTarget = source.target;

            destinationTarget = path.join(
                destinationFolder.target,
                path.basename(sourceTarget)
            );

            if (
                !isInsideRoot(
                    destinationFolder.root,
                    destinationTarget
                )
            ) {
                throw new ReportManagerError(
                    403,
                    "Destino fora da pasta autorizada."
                );
            }

            if (sourceTarget === destinationTarget) {
                throw new ReportManagerError(
                    400,
                    "O arquivo já está nesta pasta."
                );
            }

            // Não permite sobrescrever o destino.
            try {
                await fs.lstat(destinationTarget);

                throw new ReportManagerError(
                    409,
                    "Já existe um arquivo com esse nome no destino."
                );
            } catch (error) {
                if (error instanceof ReportManagerError) {
                    throw error;
                }

                if (error.code !== "ENOENT") {
                    throw error;
                }
            }

            client = await pool.connect();

            await client.query("BEGIN");
            transactionStarted = true;

            const existing = await client.query(
                `SELECT id
                 FROM inventory.inventories
                 WHERE report_path = $1
                 FOR UPDATE`,
                [sourceTarget]
            );

            if (existing.rowCount > 1) {
                throw new ReportManagerError(
                    409,
                    "Existem registros duplicados para este relatório."
                );
            }

            // Copia sem sobrescrever o destino.
            await fs.copyFile(
                sourceTarget,
                destinationTarget,
                fsConstants.COPYFILE_EXCL
            );

            destinationCreated = true;

            // Atualiza o banco antes de remover a origem.
            if (existing.rowCount === 1) {
                await client.query(
                    `UPDATE inventory.inventories
                     SET report_path = $1
                     WHERE id = $2`,
                    [destinationTarget, existing.rows[0].id]
                );
            }

            await fs.unlink(sourceTarget);
            sourceRemoved = true;

            await client.query("COMMIT");
            transactionStarted = false;

            return res.json({
                success: true,
                message: "Relatório movido.",
                sourcePath,
                destinationPath: destinationPath
                    ? path.join(destinationPath, path.basename(sourceTarget))
                    : path.basename(sourceTarget)
            });
        } catch (error) {
            if (transactionStarted && client) {
                try {
                    await client.query("ROLLBACK");
                } catch (rollbackError) {
                    console.error(
                        "[ReportManager] Erro no rollback da movimentação:",
                        rollbackError
                    );
                }
            }

            // Compensação física em caso de falha.
            if (destinationCreated && destinationTarget) {
                try {
                    if (sourceRemoved && sourceTarget) {
                        await fs.copyFile(
                            destinationTarget,
                            sourceTarget,
                            fsConstants.COPYFILE_EXCL
                        );
                    }

                    await fs.unlink(destinationTarget);
                } catch (restoreError) {
                    console.error(
                        "[ReportManager] Falha ao restaurar movimentação:",
                        restoreError
                    );
                }
            }

            return handleError(res, error);
        } finally {
            if (client) {
                client.release();
            }
        }
    });


    // --------------------------------------------------
    // RENOMEAR PASTA NA MESMA PASTA PAI
    // POST /api/reports/rename  (quando "path" aponta para uma pasta)
    // Atualiza no banco o report_path de todos os relatorios dentro dela.
    // --------------------------------------------------

    async function renameReportDirectory(res, resolved, relativePath, newName) {
        let client;
        let transactionStarted = false;
        let renamed = false;

        const sourceDir = resolved.target;
        let destinationDir;

        try {
            if (sourceDir === resolved.root) {
                throw new ReportManagerError(
                    400,
                    "A pasta raiz de relatorios nao pode ser renomeada."
                );
            }

            if (typeof newName !== "string" || !newName.trim()) {
                throw new ReportManagerError(400, "Informe o novo nome da pasta.");
            }

            const folderName = newName.trim();

            if (
                folderName === "." ||
                folderName === ".." ||
                folderName.length > 240 ||
                /[<>:"/\\|?*\x00-\x1F]/.test(folderName) ||
                /[. ]$/.test(folderName) ||
                /^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(folderName)
            ) {
                throw new ReportManagerError(
                    400,
                    "Nome invalido. Informe um nome de pasta valido."
                );
            }

            destinationDir = path.join(path.dirname(sourceDir), folderName);

            if (!isInsideRoot(resolved.root, destinationDir)) {
                throw new ReportManagerError(403, "Destino fora da pasta autorizada.");
            }

            if (sourceDir.toLowerCase() === destinationDir.toLowerCase()) {
                throw new ReportManagerError(400, "A pasta ja possui esse nome.");
            }

            try {
                await fs.lstat(destinationDir);
                throw new ReportManagerError(
                    409,
                    "Ja existe um arquivo ou pasta com esse nome."
                );
            } catch (error) {
                if (error instanceof ReportManagerError) {
                    throw error;
                }
                if (error.code !== "ENOENT") {
                    throw error;
                }
            }

            const sourcePrefix = sourceDir + path.sep;
            const destinationPrefix = destinationDir + path.sep;

            client = await pool.connect();
            await client.query("BEGIN");
            transactionStarted = true;

            // Trava os registros dos relatorios que estao dentro da pasta.
            await client.query(
                `SELECT id FROM inventory.inventories
                 WHERE lower(left(report_path, char_length($1))) = lower($1)
                 FOR UPDATE`,
                [sourcePrefix]
            );

            await fs.rename(sourceDir, destinationDir);
            renamed = true;

            const updated = await client.query(
                `UPDATE inventory.inventories
                 SET report_path = $2 || substr(report_path, char_length($1) + 1)
                 WHERE lower(left(report_path, char_length($1))) = lower($1)`,
                [sourcePrefix, destinationPrefix]
            );

            await client.query("COMMIT");
            transactionStarted = false;

            return res.json({
                success: true,
                message: "Pasta renomeada.",
                oldPath: relativePath,
                newPath: path.join(path.dirname(relativePath), folderName),
                name: folderName,
                updatedReports: updated.rowCount
            });
        } catch (error) {
            if (transactionStarted && client) {
                try {
                    await client.query("ROLLBACK");
                } catch (rollbackError) {
                    console.error(
                        "[ReportManager] Erro no rollback da renomeacao de pasta:",
                        rollbackError
                    );
                }
            }

            // Se a pasta ja foi renomeada mas o banco falhou, desfaz no disco.
            if (renamed && destinationDir) {
                try {
                    await fs.rename(destinationDir, sourceDir);
                } catch (restoreError) {
                    console.error(
                        "[ReportManager] Falha ao restaurar nome da pasta:",
                        restoreError
                    );
                }
            }

            return handleError(res, error);
        } finally {
            if (client) {
                client.release();
            }
        }
    }

    // Se o caminho for uma pasta, trata aqui; senao segue para a
    // renomeacao de relatorio TXT logo abaixo.
    router.post("/rename", async (req, res, next) => {
        try {
            const {
                root: rootName,
                path: relativePath,
                newName
            } = req.body || {};

            if (typeof relativePath !== "string" || !relativePath.trim()) {
                return next();
            }

            const resolved = await resolveExistingPath(
                rootName || "normal",
                relativePath
            );

            const stat = await fs.stat(resolved.target);

            if (!stat.isDirectory()) {
                return next();
            }

            return await renameReportDirectory(res, resolved, relativePath, newName);
        } catch (error) {
            return handleError(res, error);
        }
    });

    // --------------------------------------------------
    // RENOMEAR RELATORIO TXT NA MESMA PASTA
    // POST /api/reports/rename
    // --------------------------------------------------

    router.post("/rename", async (req, res) => {
        let client;
        let transactionStarted = false;

        let sourceTarget;
        let destinationTarget;
        let destinationCreated = false;
        let sourceRemoved = false;

        try {
            const {
                root: rootName,
                path: relativePath,
                newName
            } = req.body || {};

            if (
                typeof relativePath !== "string" ||
                !relativePath.trim() ||
                !isTxtFile(relativePath)
            ) {
                throw new ReportManagerError(
                    400,
                    "Informe o caminho de um arquivo TXT."
                );
            }

            if (
                typeof newName !== "string" ||
                !newName.trim()
            ) {
                throw new ReportManagerError(
                    400,
                    "Informe o novo nome do relatorio."
                );
            }

            let baseName = newName.trim();

            if (/\.txt$/i.test(baseName)) {
                baseName = baseName.slice(0, -4);
            }

            if (
                !baseName ||
                baseName === "." ||
                baseName === ".." ||
                baseName.length > 240 ||
                /[<>:"/\\|?*\x00-\x1F]/.test(baseName) ||
                /[. ]$/.test(baseName) ||
                /^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(baseName)
            ) {
                throw new ReportManagerError(
                    400,
                    "Nome invalido. Informe somente um nome de arquivo TXT valido."
                );
            }

            const resolved = await resolveExistingPath(
                rootName || "normal",
                relativePath
            );

            sourceTarget = resolved.target;

            const sourceStat = await fs.stat(sourceTarget);

            if (!sourceStat.isFile()) {
                throw new ReportManagerError(
                    400,
                    "A origem nao e um arquivo."
                );
            }

            if (sourceStat.size > MAX_REPORT_SIZE) {
                throw new ReportManagerError(
                    413,
                    "O relatorio excede o limite de 10 MB."
                );
            }

            const newFilename = baseName + ".txt";

            destinationTarget = path.join(
                path.dirname(sourceTarget),
                newFilename
            );

            if (!isInsideRoot(resolved.root, destinationTarget)) {
                throw new ReportManagerError(
                    403,
                    "Destino fora da pasta autorizada."
                );
            }

            if (
                path.resolve(sourceTarget).toLowerCase() ===
                path.resolve(destinationTarget).toLowerCase()
            ) {
                throw new ReportManagerError(
                    400,
                    "O arquivo ja possui esse nome."
                );
            }

            client = await pool.connect();

            await client.query("BEGIN");
            transactionStarted = true;

            const existing = await client.query(
                "SELECT id FROM inventory.inventories WHERE report_path = $1 FOR UPDATE",
                [sourceTarget]
            );

            if (existing.rowCount > 1) {
                throw new ReportManagerError(
                    409,
                    "Existem registros duplicados para este relatorio."
                );
            }

            // Criacao exclusiva: nunca sobrescreve outro arquivo.
            await fs.copyFile(
                sourceTarget,
                destinationTarget,
                fsConstants.COPYFILE_EXCL
            );

            destinationCreated = true;

            if (existing.rowCount === 1) {
                await client.query(
                    "UPDATE inventory.inventories SET report_filename = $1, report_path = $2 WHERE id = $3",
                    [
                        newFilename,
                        destinationTarget,
                        existing.rows[0].id
                    ]
                );
            }

            await fs.unlink(sourceTarget);
            sourceRemoved = true;

            await client.query("COMMIT");
            transactionStarted = false;

            return res.json({
                success: true,
                message: "Relatorio renomeado.",
                oldPath: relativePath,
                newPath: path.join(
                    path.dirname(relativePath),
                    newFilename
                ),
                filename: newFilename
            });
        } catch (error) {
            if (transactionStarted && client) {
                try {
                    await client.query("ROLLBACK");
                } catch (rollbackError) {
                    console.error(
                        "[ReportManager] Erro no rollback da renomeacao:",
                        rollbackError
                    );
                }
            }

            // Compensacao fisica se a operacao nao for concluida.
            if (destinationCreated && destinationTarget) {
                try {
                    if (sourceRemoved && sourceTarget) {
                        await fs.copyFile(
                            destinationTarget,
                            sourceTarget,
                            fsConstants.COPYFILE_EXCL
                        );
                    }

                    await fs.unlink(destinationTarget);
                } catch (restoreError) {
                    console.error(
                        "[ReportManager] Falha ao restaurar renomeacao:",
                        restoreError
                    );
                }
            }

            return handleError(res, error);
        } finally {
            if (client) {
                client.release();
            }
        }
    });

    router.delete("/file", async (req, res) => {
        let client = null;
        let transactionStarted = false;
        let databaseCommitted = false;
        let sourceTarget = null;
        let temporaryPath = null;
        let staged = false;

        try {
            const { root: rootName, path: relativePath } = req.body || {};
		console.log("[DELETE DEBUG] Dados recebidos:", {
    			root: rootName,
    			path: relativePath
});
            if (
                typeof relativePath !== "string" ||
                !relativePath.trim() ||
                !isTxtFile(relativePath)
            ) {
                throw new ReportManagerError(
                    400,
                    "Selecione um arquivo TXT valido."
                );
            }

            const resolved = await resolveExistingPath(
                rootName || "normal",
                relativePath
            );

            sourceTarget = resolved.target;
		console.log("[DELETE DEBUG] Caminho resolvido:", sourceTarget);
            const sourceStat = await fs.stat(sourceTarget);

            if (!sourceStat.isFile()) {
                throw new ReportManagerError(
                    400,
                    "Somente arquivos TXT podem ser removidos."
                );
            }

            client = await pool.connect();

            await client.query("BEGIN");
            transactionStarted = true;

            const existing = await client.query(
                "SELECT id FROM inventory.inventories WHERE report_path = $1 FOR UPDATE",
                [sourceTarget]
            );

            if (existing.rowCount > 1) {
                throw new ReportManagerError(
                    409,
                    "Existem registros duplicados para este relatorio."
                );
            }

            // Retira o TXT da listagem sem apagá-lo antes do COMMIT.
            temporaryPath = path.join(
                path.dirname(sourceTarget),
                `.delete-${randomUUID()}.tmp`
            );

            await fs.rename(sourceTarget, temporaryPath);
            staged = true;

            if (existing.rowCount === 1) {
                await client.query(
                    "DELETE FROM inventory.inventories WHERE id = $1",
                    [existing.rows[0].id]
                );
            }

            await client.query("COMMIT");
            transactionStarted = false;
            databaseCommitted = true;

            // A exclusão definitiva ocorre após a confirmação do banco.
            try {
                await fs.unlink(temporaryPath);
                staged = false;
            } catch (unlinkError) {
                console.error(
                    "[ReportManager] Nao foi possivel remover o arquivo temporario:",
                    unlinkError
                );
            }

            return res.json({
                success: true,
                message: "Relatorio removido.",
                path: relativePath
            });
        } catch (error) {
            if (transactionStarted && client) {
                try {
                    await client.query("ROLLBACK");
                } catch (rollbackError) {
                    console.error(
                        "[ReportManager] Erro no rollback da remocao:",
                        rollbackError
                    );
                }
            }

            // Se o banco nao confirmou, tenta devolver o TXT ao local original.
            if (staged && !databaseCommitted && temporaryPath && sourceTarget) {
                try {
                    await fs.rename(temporaryPath, sourceTarget);
                    staged = false;
                } catch (restoreError) {
                    console.error(
                        "[ReportManager] Falha ao restaurar arquivo removido:",
                        restoreError
                    );
                }
            }
		console.error("[DELETE DEBUG] Falha na exclusão:", {
    			code: error.code,
    			syscall: error.syscall,
    			path: error.path,
    			dest: error.dest,
    			message: error.message
});
            return handleError(res, error);
        } finally {
            if (client) {
                client.release();
            }
        }
    });
    return router;
}

module.exports = {
    createReportManagerRouter
};
