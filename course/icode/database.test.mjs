import { describe, expect, it } from "vitest";
import { CONTAINER, EXIT, IMAGE, chosenPort, databaseUrl, installHelp, main, publishedPort, removeHelp } from "./database.mjs";

/** A pretend Docker. `installed`, `running`, `container` ("none", "stopped", "running") and `ready` are its state. */
function docker({ installed = true, running = true, container = "none", ready = true, createCode = 0, published = null } = {}) {
  const state = { calls: [], out: [], err: [] };
  const run = (command, args) => {
    state.calls.push([command, ...args].join(" "));
    if (!installed) return { error: Object.assign(new Error("spawn docker ENOENT"), { code: "ENOENT" }) };
    const [verb] = args;
    if (verb === "--version") return { status: 0, stdout: "Docker version 29.0.0\n" };
    if (verb === "info") return { status: running ? 0 : 1, stdout: "" };
    if (verb === "inspect") return container === "none" ? { status: 1, stdout: "" } : { status: 0, stdout: container === "running" ? "true\n" : "false\n" };
    if (verb === "start" || verb === "run") return { status: verb === "run" ? createCode : 0, stdout: "", stderr: createCode ? "port is already allocated" : "" };
    if (verb === "exec") return { status: ready ? 0 : 1, stdout: "" };
    if (verb === "port") {
      const asked = state.calls.find((call) => call.startsWith("docker run"))?.match(/127\.0\.0\.1:(\d+):5432/)?.[1] ?? "5432";
      return published === "none" ? { status: 0, stdout: "" } : { status: 0, stdout: `127.0.0.1:${published ?? asked}\n` };
    }
    return { status: 1, stdout: "" };
  };
  const options = { run, env: {}, log: (line) => state.out.push(line), error: (line) => state.err.push(line), wait: async () => {}, tries: 3 };
  return { state, options };
}

describe("database", () => {
  it("creates the container on this computer only, with no password in the address", async () => {
    const { state, options } = docker();
    expect(await main(options)).toBe(EXIT.ready);
    const create = state.calls.find((call) => call.startsWith("docker run"));
    expect(create).toContain("--publish 127.0.0.1:5432:5432");
    expect(create).toContain(IMAGE);
    expect(state.out.join("\n")).toContain("export COURSE_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/council");
  });

  it("starts a stopped container and leaves a running one alone", async () => {
    const stopped = docker({ container: "stopped" });
    expect(await main(stopped.options)).toBe(EXIT.ready);
    expect(stopped.state.calls).toContain(`docker start ${CONTAINER}`);
    const running = docker({ container: "running" });
    expect(await main(running.options)).toBe(EXIT.ready);
    expect(running.state.calls.some((call) => / (start|run) /.test(call))).toBe(false);
  });

  it("prints the download link and installs nothing when Docker is missing", async () => {
    const { state, options } = docker({ installed: false });
    expect(await main(options)).toBe(EXIT.notInstalled);
    expect(state.err.join("\n")).toContain("https://docs.docker.com/get-started/get-docker/");
    expect(state.calls).toEqual(["docker --version"]);
  });

  it("reports Docker that is installed and not running", async () => {
    const { state, options } = docker({ running: false });
    expect(await main(options)).toBe(EXIT.failed);
    expect(state.err.join("\n")).toContain("not running");
  });

  it("never deletes anything, and prints how to remove the server instead", async () => {
    for (const setup of [{}, { container: "stopped" }, { createCode: 1 }, { ready: false }]) {
      const { state, options } = docker(setup);
      await main(options);
      expect(state.calls.some((call) => /\b(rm|remove|prune|kill)\b/.test(call))).toBe(false);
    }
    expect(removeHelp()).toContain(`docker rm -f ${CONTAINER}`);
  });

  it("names another port when 5432 is taken", async () => {
    const { state, options } = docker({ createCode: 1 });
    expect(await main(options)).toBe(EXIT.failed);
    expect(state.err.join("\n")).toContain("COURSE_DATABASE_PORT");
  });

  it("reads COURSE_DATABASE_PORT, and refuses anything that is not a port", async () => {
    expect(chosenPort({})).toBe(5432);
    expect(chosenPort({ COURSE_DATABASE_PORT: "55432" })).toBe(55432);
    for (const bad of ["80", "70000", "5432; rm -rf /", "x"]) expect(chosenPort({ COURSE_DATABASE_PORT: bad })).toBeNull();
    const { state, options } = docker();
    expect(await main({ ...options, env: { COURSE_DATABASE_PORT: "55432" } })).toBe(EXIT.ready);
    expect(state.calls.find((call) => call.startsWith("docker run"))).toContain("127.0.0.1:55432:5432");
    expect(await main({ ...options, env: { COURSE_DATABASE_PORT: "x" } })).toBe(EXIT.failed);
  });

  it("gives up when the server does not answer", async () => {
    const { state, options } = docker({ ready: false });
    expect(await main(options)).toBe(EXIT.failed);
    expect(state.err.join("\n")).toContain("did not answer");
  });

  it("prints the port the container really publishes, with a warning when it differs", async () => {
    const { state, options } = docker({ container: "stopped", published: 55432 });
    expect(await main(options)).toBe(EXIT.ready);
    expect(state.out.join("\n")).toContain("was made with port 55432, not 5432");
    expect(state.out.join("\n")).toContain("export COURSE_DATABASE_URL=postgresql://postgres@127.0.0.1:55432/council");
  });

  it("refuses a container that does not publish on 127.0.0.1", async () => {
    const { state, options } = docker({ container: "running", published: "none" });
    expect(await main(options)).toBe(EXIT.failed);
    expect(state.err.join("\n")).toContain("docker rm -f");
    expect(publishedPort("0.0.0.0:5432")).toBeNull();
    expect(publishedPort("127.0.0.1:6000\n[::1]:6000")).toBe(6000);
  });

  it("pins the image to an exact pgvector release", () => {
    expect(IMAGE).toMatch(/^pgvector\/pgvector:\d+\.\d+\.\d+-pg\d+$/);
  });

  it("builds the address and the help text", () => {
    expect(databaseUrl(5432)).toBe("postgresql://postgres@127.0.0.1:5432/council");
    expect(installHelp()).toContain("PGlite");
  });
});
