
require("dotenv").config();

const { Pool } = require("pg");

const pool = new Pool({
    host: process.env.DB_HOST,
    port: Number(process.env.DB_PORT),
    database: process.env.DB_NAME,
    user: process.env.DB_USER,
    password: process.env.DB_PASSWORD,
    options: `-c search_path=${process.env.DB_SCHEMA}`
});

pool.on("error", (err) => {
    console.error("Erro inesperado no PostgreSQL:", err.message);
});

module.exports = pool;
	