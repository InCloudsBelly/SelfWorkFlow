import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { inspectModule } from "../scripts/manage-wiki.mjs";
import { FROZEN_UPSTREAM_COMMIT } from "../scripts/materialize-openwiki.mjs";

const prefix = "extensions/knowledge/selfopenwiki";
const upstreams = [
  { id: "openwiki", path: `${prefix}/upstream/openwiki`, url: "https://github.com/langchain-ai/openwiki.git" },
  { id: "wiki-viewer", path: `${prefix}/visualizer/zxh_wiki_viewer`, url: "https://github.com/InCloudsBelly/zxh_wiki_viewer.git" },
].map(item => ({ ...item, revisionSource: "parent-gitlink" }));

function fixture(t) {
  const root = realpathSync(mkdtempSync(join(tmpdir(), "selfopenwiki-inspect-")));
  t.after(() => rmSync(root, { recursive: true, force: true, maxRetries: 3 }));
  const moduleRoot = join(root, prefix);
  const nestedCalls = [];
  const git = (cwd, args) => {
    if (cwd === moduleRoot && args.includes("--show-toplevel")) return root;
    if (cwd === root && args[0] === "ls-files") return `160000 ${FROZEN_UPSTREAM_COMMIT} 0\t${args.at(-1)}`;
    if (cwd === root && args[0] === "config") {
      return upstreams.find(item => args.at(-1) === `submodule.${item.path}.url`).url;
    }
    nestedCalls.push(cwd);
    assert.deepEqual(args.slice(0, 2), ["--git-dir=.git", "--work-tree=."]);
    return args[2] === "rev-parse" ? FROZEN_UPSTREAM_COMMIT : "";
  };
  function write(file, contents = "") {
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, contents);
  }
  const inspect = () => inspectModule({ nodeVersion: "22.22.0", moduleRoot, git });
  return { root, moduleRoot, nestedCalls, write, inspect };
}

for (const empty of upstreams) {
  test(`inspect never runs Git inside an empty ${empty.id} checkout`, async t => {
    const { root, nestedCalls, write, inspect } = fixture(t);
    for (const item of upstreams) {
      if (item === empty) mkdirSync(join(root, item.path), { recursive: true });
      else write(join(root, item.path, ".git"));
    }
    assert.equal((await inspect()).reason, "upstream-pin-invalid");
    assert.ok(!nestedCalls.includes(join(root, empty.path)));
  });
}

test("inspect binds the verified helper fingerprint and only requires runtime checkouts", async t => {
  const { root, moduleRoot, write, inspect } = fixture(t);
  for (const item of upstreams) write(join(root, item.path, ".git"));
  const mcp = join(moduleRoot, "self-openwiki/mcp-server");
  const evidence = join(moduleRoot, "self-openwiki/runtime/verified-capabilities.json");
  const lock = {
    schemaVersion: 1, moduleRoot: prefix, runtimeProfiles: ["knowledge"], upstreams,
    writingSkill: { id: "humanizer-zh", path: `${prefix}/upstream/Humanizer-zh` },
  };
  const lockPath = join(root, "dependencies/locks/selfopenwiki.lock.yaml");
  write(lockPath, JSON.stringify(lock));
  write(join(mcp, "node_modules/yaml/index.js"), "module.exports = JSON;");
  write(join(moduleRoot, "patches/openwiki/manifest.json"), JSON.stringify({ upstream: { commit: FROZEN_UPSTREAM_COMMIT } }));
  write(join(moduleRoot, "visualizer/zxh_wiki_viewer/.next/BUILD_ID"));
  write(join(moduleRoot, ".work/openwiki/dist/cli/cli.js"));
  write(join(moduleRoot, "self-openwiki/win32-helper/dist/SelfOpenWiki.Win32Helper.exe"));
  write(join(mcp, "package.json"), '{"type":"module"}');
  write(join(mcp, "dist/index.js"));
  write(join(mcp, "dist/contracts.js"), "export const TOOL_NAMES = [];");
  write(join(mcp, "dist/capabilities.js"), `
    import { readFileSync } from "node:fs";
    export function loadRuntimeCapabilityGate({ evidencePath }) {
      return { isToolVerified: () => true, ...JSON.parse(readFileSync(evidencePath, "utf8")) };
    }
  `);
  const moduleHasherHash = "sha256:" + "a".repeat(64);
  write(join(mcp, "dist/personal-skill-adapter.js"), `
    import assert from "node:assert/strict";
    export function loadPersonalCompatibilityManifest() { return {}; }
    export function assertPersonalCompatibility(manifest, commit, names, options) {
      assert.equal(options.expectedModuleHasherHash, "${moduleHasherHash}");
    }
  `);
  write(evidence, JSON.stringify({ fingerprint: { moduleHasherHash } }));
  assert.equal((await inspect()).status, "source-ready");
  write(evidence, JSON.stringify({ fingerprint: {} }));
  assert.equal((await inspect()).reason, "evidence-stale");
  write(lockPath, JSON.stringify({ ...lock, upstreams: upstreams.slice(0, 1) }));
  assert.equal((await inspect()).reason, "module-lock-invalid");
});
