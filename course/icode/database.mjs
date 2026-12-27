#!/usr/bin/env node
// `npm run database`: gets an optional full PostgreSQL server with pgvector ready, in Docker, on this computer only.
//
// The tests never need it: they run on PGlite, which `npm run setup` installs. The few tests that need separate
// sessions at once (a pool of connections, a queue's locks) run on this server when COURSE_DATABASE_URL names it, and
// skip, with the reason, when it does not.
//
// It checks that Docker runs, starts the course's container when it exists and is stopped, and creates it when it does
// not. When Docker is not installed it prints the download link and stops: installing Docker is the learner's decision.
// It never deletes a container, an image or a volume. To remove them, run the commands it prints, yourself.
//
// The server has no password and its port is published on 127.0.0.1 only, so only programs on this computer reach it.
// Keep it that way: never publish its port to other machines. Trust authentication also lets any other container on
// the same Docker network connect without a password, so do not attach this container to a shared network.
//
// The image is pinned to an exact pgvector release on PostgreSQL 17, so every learner gets the same server.
//
// Exit codes: 0 ready, 1 failed, 2 Docker is not installed.
import { spawnSync } from "node:child_process";
import { pathToFileURL } from "node:url";

export const DOWNLOAD = "https://docs.docker.com/get-started/get-docker/";
export const IMAGE = "pgvector/pgvector:0.8.1-pg17";
export const CONTAINER = "icode-council-db";
export const VOLUME = "icode-council-data";
export const DATABASE = "council";
export const EXIT = Object.freeze({ ready: 0, failed: 1, notInstalled: 2 });

/** The port on this computer: COURSE_DATABASE_PORT when it is a valid port, otherwise 5432. Null when it is not. */
export function chosenPort(env = process.env) {
  const text = env.COURSE_DATABASE_PORT?.trim();
  if (!text) return 5432;
  return /^\d+$/.test(text) && Number(text) >= 1024 && Number(text) <= 65535 ? Number(text) : null;
}

/** The address the tests read from COURSE_DATABASE_URL. It holds no password: the server needs none. */
export function databaseUrl(port) {
  return `postgresql://postgres@127.0.0.1:${port}/${DATABASE}`;
}

/** What to do when Docker is missing. Printed only: nothing is installed without the learner. */
export function installHelp() {
  return [
    "Docker is not installed, or this terminal cannot find it. It runs programs such as PostgreSQL in containers.",
    `Install Docker Desktop, or Docker Engine on Linux, from ${DOWNLOAD}, and start it once.`,
    "",
    "The course works without it: every test runs on PGlite, and the few that need a full server skip, with the reason.",
    "Then open a new terminal, go to the course folder and run `npm run database` again.",
  ].join("\n");
}

/** The commands that remove what this script creates. Printed only: this script never runs them. */
export function removeHelp() {
  return [`To remove the server and its data later, run these yourself:`, `  docker rm -f ${CONTAINER}`, `  docker volume rm ${VOLUME}`].join("\n");
}

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

/** The port on this computer that the container's 5432 is published on, from `docker port`, or null. */
export function publishedPort(text) {
  const match = /127\.0\.0\.1:(\d+)/.exec(text ?? "");
  return match ? Number(match[1]) : null;
}

/** Checks Docker, then starts or creates the container, and waits until the server answers. */
export async function main({ run = spawnSync, env = process.env, log = console.log, error = console.error, wait = sleep, tries = 30 } = {}) {
  let port = chosenPort(env);
  if (port === null) {
    error(`COURSE_DATABASE_PORT is not a port from 1024 to 65535: ${env.COURSE_DATABASE_PORT}`);
    return EXIT.failed;
  }
  const docker = (args) => run("docker", args, { encoding: "utf8", windowsHide: true });
  const version = docker(["--version"]);
  if (version.error?.code === "ENOENT") {
    error(installHelp());
    return EXIT.notInstalled;
  }
  if (version.error || version.status !== 0 || docker(["info", "--format", "{{.ServerVersion}}"]).status !== 0) {
    error("Docker is installed and is not running. Start Docker Desktop, or the Docker service, then run this again.");
    return EXIT.failed;
  }
  log(`ok    ${version.stdout.trim()}`);
  const state = docker(["inspect", "--format", "{{.State.Running}}", CONTAINER]);
  if (state.status === 0 && state.stdout.trim() === "true") log(`ok    The container ${CONTAINER} is running`);
  else if (state.status === 0) {
    log(`Starting the container ${CONTAINER} ...`);
    if (docker(["start", CONTAINER]).status !== 0) {
      error(`The container ${CONTAINER} did not start. \`docker logs ${CONTAINER}\` shows why.`);
      return EXIT.failed;
    }
  } else {
    log(`Creating the container ${CONTAINER} from ${IMAGE} (it downloads the image once) ...`);
    const created = docker([
      "run", "--detach", "--name", CONTAINER,
      "--env", "POSTGRES_HOST_AUTH_METHOD=trust", "--env", `POSTGRES_DB=${DATABASE}`,
      "--publish", `127.0.0.1:${port}:5432`,
      "--volume", `${VOLUME}:/var/lib/postgresql/data`,
      IMAGE,
    ]);
    if (created.status !== 0) {
      error(`Docker could not create the container: ${(created.stderr || "").trim()}`);
      error(`If port ${port} is taken, set COURSE_DATABASE_PORT to another port, such as 55432, and run this again.`);
      return EXIT.failed;
    }
  }
  for (let attempt = 0; attempt < tries; attempt++) {
    if (docker(["exec", CONTAINER, "pg_isready", "--username", "postgres", "--dbname", DATABASE]).status === 0) {
      // A container made earlier keeps the port it was made with, which may not be the one asked for now.
      const real = publishedPort(docker(["port", CONTAINER, "5432/tcp"]).stdout);
      if (real === null) {
        error(`The container ${CONTAINER} does not publish its port on 127.0.0.1. Remove it yourself (below) and run this again.`);
        error(removeHelp());
        return EXIT.failed;
      }
      if (real !== port) log(`warn  The container ${CONTAINER} was made with port ${real}, not ${port}. The address below uses ${real}.`);
      port = real;
      log(`ok    PostgreSQL with pgvector answers at ${databaseUrl(port)}`);
      log("");
      log("To let the tests that need separate sessions use it, set this in the terminal that runs `npm start`:");
      log(`  export COURSE_DATABASE_URL=${databaseUrl(port)}`);
      log(`On Windows (PowerShell):  $env:COURSE_DATABASE_URL = "${databaseUrl(port)}"`);
      log("");
      log(removeHelp());
      return EXIT.ready;
    }
    await wait(1000);
  }
  error(`PostgreSQL did not answer in ${tries} seconds. \`docker logs ${CONTAINER}\` shows why.`);
  return EXIT.failed;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) process.exitCode = await main();
