#!/usr/bin/env node
// A PostgreSQL database for one test run: PGlite (PostgreSQL compiled to WebAssembly, run here in Node.js) with the
// pgvector extension, served on a free port of this computer only, through PGlite's socket server, which speaks
// PostgreSQL's network protocol. psycopg connects to it like any PostgreSQL server.
//
// It prints one line of JSON, {"host": "127.0.0.1", "port": <port>}, when the server is ready, and stops when its
// standard input closes, so a test that starts it cannot leave it running. The database lives in memory and is gone
// when it stops.
//
// What PGlite is not: every connection shares one database session, served one at a time. Settings made on one
// connection are seen on the others, and nothing runs at the same time, so pools, locks across sessions and timings
// are tested on a full PostgreSQL server (`npm run database`), not here.
import { PGlite } from "@electric-sql/pglite";
import { vector } from "@electric-sql/pglite-pgvector";
import { PGLiteSocketServer } from "@electric-sql/pglite-socket";

const HOST = "127.0.0.1";
// Connections wait their turn rather than being refused: a test may open a second connection while a first is open.
const MAX_CONNECTIONS = 16;

const db = await PGlite.create({ extensions: { vector } });
const server = new PGLiteSocketServer({ db, port: 0, host: HOST, maxConnections: MAX_CONNECTIONS });
await server.start();
const port = Number(server.getServerConn().split(":").at(-1));
process.stdout.write(JSON.stringify({ host: HOST, port }) + "\n");

let stopping = false;
async function stop() {
  if (stopping) return;
  stopping = true;
  await server.stop().catch(() => {});
  await db.close().catch(() => {});
  process.exit(0);
}
process.stdin.on("end", stop);
process.stdin.on("error", stop);
process.on("SIGTERM", stop);
process.on("SIGINT", stop);
process.stdin.resume();
