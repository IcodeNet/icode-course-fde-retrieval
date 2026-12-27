import { EventEmitter } from "node:events";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { chosenModel, EXIT, canonicalModel, hasModel, installHelp, main, ollamaEnv } from "./local-model.mjs";
import { DEFAULT_MODEL } from "./python-env.mjs";

/** A pretend Ollama. `installed`, `running` and `models` are its state; `calls` records every command. */
function ollama({ installed = true, running = false, models = [], starts = true, pullCode = 0 } = {}) {
  const state = { running, models: [...models], calls: [], out: [], killed: false };
  const options = {
    env: {},
    platform: "darwin",
    log: (text) => state.out.push(text),
    error: (text) => state.out.push(text),
    wait: async () => {},
    attempts: 3,
    run: (command, args, { env } = {}) => {
      state.runEnv = env;
      if (installed === "broken") return { error: Object.assign(new Error("spawn ollama EACCES"), { code: "EACCES" }) };
      return installed ? { status: 0, stdout: "ollama version is 1" } : { error: Object.assign(new Error("spawn ollama ENOENT"), { code: "ENOENT" }) };
    },
    fetchImpl: async () => {
      if (!state.running) throw new Error("refused");
      return { ok: true, json: async () => ({ models: state.models.map((name) => ({ name })) }) };
    },
    launch: (command, args, { env }) => {
      state.calls.push([command, ...args].join(" "));
      state.host = env.OLLAMA_HOST;
      state.envs = [...(state.envs ?? []), env];
      const child = new EventEmitter();
      child.unref = () => {};
      child.kill = () => (state.killed = true);
      if (args[0] === "serve") state.running = starts;
      if (args[0] === "pull") queueMicrotask(() => child.emit("close", pullCode));
      return child;
    },
  };
  return { state, options };
}

describe("local-model", () => {
  it("does nothing when Ollama runs and has the model", async () => {
    const { state, options } = ollama({ running: true, models: ["all-minilm:22m"] });
    expect(await main(options)).toBe(EXIT.ready);
    expect(state.calls).toEqual([]);
  });

  it("starts Ollama on this computer only, then downloads the model", async () => {
    const { state, options } = ollama();
    expect(await main(options)).toBe(EXIT.ready);
    expect(state.calls).toEqual(["ollama serve", "ollama pull all-minilm:22m"]);
    expect(state.host).toBe("127.0.0.1:11434");
  });

  it("prints the download link and installs nothing when Ollama is missing", async () => {
    const { state, options } = ollama({ installed: false });
    expect(await main(options)).toBe(EXIT.notInstalled);
    expect(state.calls).toEqual([]);
    expect(state.out.join("\n")).toContain("https://ollama.com/download");
  });

  it("stops the server it started when that server never answers", async () => {
    const { state, options } = ollama({ starts: false });
    expect(await main(options)).toBe(EXIT.failed);
    expect(state.killed).toBe(true);
  });

  it("reports a failed download", async () => {
    const { state, options } = ollama({ running: true, pullCode: 1 });
    expect(await main(options)).toBe(EXIT.failed);
    expect(state.out.join("\n")).toContain("failed");
  });

  it("uses COURSE_EMBEDDING_MODEL, and refuses anything that is not a model name", async () => {
    const { state, options } = ollama({ running: true, models: ["all-minilm:22m"] });
    expect(await main({ ...options, env: { COURSE_EMBEDDING_MODEL: "acme-embedder:1" } })).toBe(EXIT.ready);
    expect(state.calls).toEqual(["ollama pull acme-embedder:1"]);
    expect(chosenModel({ COURSE_EMBEDDING_MODEL: "--insecure x" })).toBeNull();
    expect(await main({ ...options, env: { COURSE_EMBEDDING_MODEL: "--insecure x" } })).toBe(EXIT.failed);
  });

  it("does not take another size of a model for the default one", () => {
    expect(hasModel(["llama3.2:latest"], "llama3.2")).toBe(true);
    expect(hasModel(["llama3.2:1b"], "llama3.2")).toBe(false);
  });

  it("prepares the model that `npm run help` names", () => {
    const { config } = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
    expect(config.localModel).toBe(DEFAULT_MODEL);
  });

  it("gives help for each system", () => {
    for (const platform of ["darwin", "linux", "win32"]) expect(installHelp(platform)).toContain("https://ollama.com/download");
    expect(installHelp("darwin")).toContain("brew install ollama");
    expect(installHelp("win32")).not.toContain("brew");
  });
  it("reports an Ollama that fails to launch as a failure, not as missing", async () => {
    const { state, options } = ollama({ installed: "broken" });
    expect(await main(options)).toBe(EXIT.failed);
    expect(state.out.join("\n")).toContain("EACCES");
    expect(state.out.join("\n")).not.toContain("is not installed");
  });

  it("starts and pulls with no provider keys in Ollama's environment", async () => {
    const { state, options } = ollama();
    const env = {
      PATH: "/usr/bin",
      HOME: "/home/a",
      OLLAMA_MODELS: "/m",
      ANTHROPIC_API_KEY: "test-key-not-real",
      OPENAI_API_KEY: "test-key-not-real",
      ACME_AUTH_TOKEN: "x",
      AWS_ACCESS_KEY_ID: "x",
      AWS_SECRET_ACCESS_KEY: "x",
      AWS_SESSION_TOKEN: "x",
      REPLICATE_API_TOKEN: "x",
    };
    expect(await main({ ...options, env })).toBe(EXIT.ready);
    // ollama --version, ollama serve and ollama pull: the three commands each get the filtered environment.
    for (const seen of [state.runEnv, ...state.envs]) {
      expect(seen.PATH).toBe("/usr/bin");
      expect(seen.HOME).toBe("/home/a");
      expect(seen.OLLAMA_MODELS).toBe("/m");
      expect(Object.keys(seen).filter((name) => /KEY|TOKEN/.test(name))).toEqual([]);
    }
    expect(state.envs).toHaveLength(2);
  });

  it("keeps the variables Ollama needs", () => {
    expect(ollamaEnv({ HOME: "/home/a", OLLAMA_MODELS: "/m", OPENAI_BASE_URL: "x", GOOGLE_API_KEY: "y" })).toEqual({ HOME: "/home/a", OLLAMA_MODELS: "/m" });
    const cloud = { PATH: "/usr/bin", AWS_ACCESS_KEY_ID: "x", AWS_SECRET_ACCESS_KEY: "x", AWS_SESSION_TOKEN: "x", REPLICATE_API_TOKEN: "x", AWS_REGION: "eu-west-2" };
    // AWS_REGION is not a secret, but Ollama does not use it, so the allow-list leaves it out as well.
    expect(ollamaEnv(cloud)).toEqual({ PATH: "/usr/bin" });
  });

  it("gives Ollama only the variables it needs, so a token with any name stays out", () => {
    const env = { PATH: "/usr/bin", HOME: "/home/a", TMPDIR: "/tmp/a", OLLAMA_MODELS: "/m", HTTPS_PROXY: "http://proxy:3128", no_proxy: "localhost" };
    const secrets = { GITHUB_TOKEN: "test-not-real", NPM_TOKEN: "test-not-real", DATABASE_URL: "postgres://u:p@h/db", OPENAI_BASE_URL: "x" };
    expect(ollamaEnv({ ...env, ...secrets }, "linux")).toEqual(env);
    // SystemRoot is Windows' own folder: passed on Windows only.
    expect(ollamaEnv({ SystemRoot: "C:\\Windows" }, "darwin")).toEqual({});
  });

  it("passes the folders where the graphics-card libraries are, on Linux and on macOS", () => {
    const libraries = { LD_LIBRARY_PATH: "/usr/local/lib/ollama", DYLD_LIBRARY_PATH: "/opt/lib" };
    expect(ollamaEnv(libraries, "linux")).toEqual(libraries);
    expect(ollamaEnv(libraries, "darwin")).toEqual(libraries);
  });

  it("passes the certificate and graphics-card settings, and no credential even under an OLLAMA_ name", () => {
    const kept = { SSL_CERT_FILE: "/etc/ssl/proxy.pem", SSL_CERT_DIR: "/etc/ssl/certs", CUDA_VISIBLE_DEVICES: "-1", ROCR_VISIBLE_DEVICES: "0", OLLAMA_HOST: "127.0.0.1:11434" };
    const credentials = { OLLAMA_API_KEY: "test-not-real", OLLAMA_AUTH_TOKEN: "test-not-real", OLLAMA_PASSWORD: "x" };
    expect(ollamaEnv({ ...kept, ...credentials }, "linux")).toEqual(kept);
    expect(ollamaEnv({ Ollama_Api_Key: "test-not-real" }, "win32")).toEqual({});
  });

  it("matches the names in any case on Windows, as Windows does, and in exact case elsewhere", () => {
    const windows = { Path: "C:\\bin", USERPROFILE: "C:\\Users\\a", SystemRoot: "C:\\Windows", Temp: "C:\\t", ollama_models: "D:\\m" };
    expect(ollamaEnv({ ...windows, Github_Token: "test-not-real", Openai_Api_Key: "test-not-real" }, "win32")).toEqual(windows);
    expect(ollamaEnv({ Path: "/usr/bin", ollama_models: "/m", PATH: "/bin" }, "linux")).toEqual({ PATH: "/bin" });
  });

  it("treats the names Ollama gives one model as one, and keeps sizes apart", () => {
    expect(canonicalModel("llama3.2")).toBe("llama3.2:latest");
    expect(canonicalModel("library/llama3.2")).toBe("llama3.2:latest");
    expect(canonicalModel("registry.ollama.ai/library/llama3.2:latest")).toBe("llama3.2:latest");
    expect(hasModel(["library/llama3.2:latest"], "llama3.2")).toBe(true);
    expect(hasModel(["llama3.2:latest"], "library/llama3.2")).toBe(true);
    expect(hasModel(["library/llama3.2:1b"], "llama3.2")).toBe(false);
    expect(hasModel(["llama3.2:latest"], "llama3.2:3b")).toBe(false);
    // Another namespace is another model, and a registry's port is not a tag.
    expect(hasModel(["llama3.2:latest"], "someone/llama3.2")).toBe(false);
    expect(canonicalModel("localhost:5000/team/model")).toBe("localhost:5000/team/model:latest");
  });
});
