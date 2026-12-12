import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { validateWikiCandidate } from "../src/validation.js";

const tempDirs: string[] = [];

async function makeTempWiki(files: Record<string, string>): Promise<string> {
  const dir = await mkdtemp(path.join(os.tmpdir(), "selfopenwiki-dual-track-"));
  tempDirs.push(dir);
  for (const [relPath, content] of Object.entries(files)) {
    const full = path.join(dir, relPath);
    await mkdir(path.dirname(full), { recursive: true });
    await writeFile(full, content, "utf8");
  }
  return dir;
}

afterEach(async () => {
  while (tempDirs.length > 0) {
    const dir = tempDirs.pop()!;
    await rm(dir, { recursive: true, force: true });
  }
});

describe("validateWikiCandidate dual_track_companions", () => {
  it("passes legacy single-track wikis without dual-track frontmatter", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [Topic](topic/a.md)\n",
      "topic/a.md": "---\ntype: concept\n---\n# Topic A\nBody.\n",
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(true);
    expect(
      result.checks.find((c) => c.id === "dual_track_companions")?.status,
    ).toBe("passed");
  });

  it("passes a valid symmetric dual-track pair reachable from quickstart", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# PRT Page",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust",
        "See [Agent Contract](../agent/prt/page.md#probe-adjust).",
      ].join("\n"),
      "agent/prt/page.md": [
        "---",
        "type: agent-contract",
        'human_page: "prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# Agent Contract",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust Contract",
        "Back to [Human](../../prt/page.md#probe-adjust).",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(true);
  });

  it("fails when a declared companion anchor is missing on either side", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# PRT Page",
        "See [Agent](../agent/prt/page.md).",
      ].join("\n"),
      "agent/prt/page.md": [
        "---",
        "type: agent-contract",
        'human_page: "prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# Agent",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(false);
    const check = result.checks.find((c) => c.id === "dual_track_companions");
    expect(check?.status).toBe("failed");
    expect(check?.message).toContain("probe-adjust");
  });

  it("fails when a dual-track page contains duplicate explicit anchor IDs", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        '<a id="probe-adjust"></a>',
        "## One",
        '<a id="probe-adjust"></a>',
        "## Two",
        "See [Agent](../agent/prt/page.md).",
      ].join("\n"),
      "agent/prt/page.md": [
        "---",
        "type: agent-contract",
        'human_page: "prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        '<a id="probe-adjust"></a>',
        "## Contract",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(false);
    const check = result.checks.find((c) => c.id === "dual_track_companions");
    expect(check?.status).toBe("failed");
    expect(check?.message).toContain("Duplicate rendered anchor/heading ID");
  });

  it("fails on dangling or asymmetric companion pairing", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "---",
        "# PRT",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(false);
    const check = result.checks.find((c) => c.id === "dual_track_companions");
    expect(check?.status).toBe("failed");
    expect(check?.message).toContain("missing agent_companion");
  });

  it("fails when human page body lacks a standard Markdown link to its companion", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n- [Agent](agent/prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# PRT",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust",
        "No link to companion here.",
      ].join("\n"),
      "agent/prt/page.md": [
        "---",
        "type: agent-contract",
        'human_page: "prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# Agent",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(false);
    const check = result.checks.find((c) => c.id === "dual_track_companions");
    expect(check?.status).toBe("failed");
    expect(check?.message).toContain("standard Markdown link");
  });

  it("fails when a declared companion anchor is not a Viewer-usable heading anchor (e.g. inside details or detached)", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# PRT",
        "<details>",
        "<summary>Hidden</summary>",
        "",
        '<a id="probe-adjust"></a>',
        "## Hidden Heading",
        "</details>",
        "",
        "See [Agent](../agent/prt/page.md).",
      ].join("\n"),
      "agent/prt/page.md": [
        "---",
        "type: agent-contract",
        'human_page: "prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# Agent",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(false);
    const check = result.checks.find((c) => c.id === "dual_track_companions");
    expect(check?.status).toBe("failed");
    expect(check?.message).toContain("Viewer-usable heading anchor");
  });

  it("fails when an explicit anchor collides with a heading-derived ID on the same page", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# PRT",
        '<a id="probe-adjust"></a>',
        "## Other Section",
        "",
        "## Probe Adjust",
        "See [Agent](../agent/prt/page.md#probe-adjust).",
      ].join("\n"),
      "agent/prt/page.md": [
        "---",
        "type: agent-contract",
        'human_page: "prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# Agent",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust Contract",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(false);
    const check = result.checks.find((c) => c.id === "dual_track_companions");
    expect(check?.status).toBe("failed");
    expect(check?.message).toContain("probe-adjust");
  });

  it("fails when a heading-derived ID appears before a colliding explicit anchor", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# PRT",
        "## Probe Adjust",
        "",
        '<a id="probe-adjust"></a>',
        "## Other Section",
        "See [Agent](../agent/prt/page.md#probe-adjust).",
      ].join("\n"),
      "agent/prt/page.md": [
        "---",
        "type: agent-contract",
        'human_page: "prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# Agent",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust Contract",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(false);
    const check = result.checks.find((c) => c.id === "dual_track_companions");
    expect(check?.status).toBe("failed");
    expect(check?.message).toContain("probe-adjust");
  });

  it("fails when a declared anchor only exists inside backtick, tilde, indented code, or HTML comments", async () => {
    for (const block of [
      '```markdown\n<a id="probe-adjust"></a>\n## Probe Adjust\n```',
      '~~~markdown\n<a id="probe-adjust"></a>\n## Probe Adjust\n~~~',
      '    <a id="probe-adjust"></a>\n    ## Probe Adjust',
      '<!--\n<a id="probe-adjust"></a>\n## Probe Adjust\n-->',
    ]) {
      const root = await makeTempWiki({
        "quickstart.md":
          "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
        "prt/page.md": [
          "---",
          "type: concept",
          'agent_companion: "agent/prt/page.md"',
          "companion_anchors:",
          "  - probe-adjust",
          "---",
          "# PRT",
          "",
          block,
          "",
          "See [Agent](../agent/prt/page.md#probe-adjust).",
        ].join("\n"),
        "agent/prt/page.md": [
          "---",
          "type: agent-contract",
          'human_page: "prt/page.md"',
          "companion_anchors:",
          "  - probe-adjust",
          "---",
          "# Agent",
          '<a id="probe-adjust"></a>',
          "## Probe Adjust",
        ].join("\n"),
      });
      const result = await validateWikiCandidate({ candidateRoot: root });
      expect(result.passed).toBe(false);
      const check = result.checks.find((c) => c.id === "dual_track_companions");
      expect(check?.status).toBe("failed");
      expect(check?.message).toContain("Viewer-usable heading anchor");
    }
  });

  it("fails when companion link only appears in inline code, HTML comment, tilde fence, escaped syntax, or image", async () => {
    for (const nonClickable of [
      "Inline code: `[Agent](../agent/prt/page.md)`",
      "Multi-line inline code: `foo\n[Agent](../agent/prt/page.md)\nbar`",
      "<!-- [Agent](../agent/prt/page.md) -->",
      "<!--\n[Agent](../agent/prt/page.md)\n-->",
      "~~~\n[Agent](../agent/prt/page.md)\n~~~",
      "Escaped: \\[Agent](../agent/prt/page.md)",
      "Image: ![Agent](../agent/prt/page.md)",
    ]) {
      const root = await makeTempWiki({
        "quickstart.md":
          "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n- [Agent](agent/prt/page.md)\n",
        "prt/page.md": [
          "---",
          "type: concept",
          'agent_companion: "agent/prt/page.md"',
          "companion_anchors:",
          "  - probe-adjust",
          "---",
          "# PRT",
          '<a id="probe-adjust"></a>',
          "## Probe Adjust",
          "",
          nonClickable,
        ].join("\n"),
        "agent/prt/page.md": [
          "---",
          "type: agent-contract",
          'human_page: "prt/page.md"',
          "companion_anchors:",
          "  - probe-adjust",
          "---",
          "# Agent",
          '<a id="probe-adjust"></a>',
          "## Probe Adjust",
        ].join("\n"),
      });
      const result = await validateWikiCandidate({ candidateRoot: root });
      expect(result.passed).toBe(false);
      const check = result.checks.find((c) => c.id === "dual_track_companions");
      expect(check?.status).toBe("failed");
      expect(check?.message).toContain("standard Markdown link");
    }
  });

  it("passes when human page links to companion using inline code inside a clickable link label", async () => {
    const root = await makeTempWiki({
      "quickstart.md":
        "---\ntype: navigation\n---\n# Quickstart\n- [PRT](prt/page.md)\n",
      "prt/page.md": [
        "---",
        "type: concept",
        'agent_companion: "agent/prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# PRT",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust",
        "See [`agent/prt/page.md`](../agent/prt/page.md#probe-adjust).",
      ].join("\n"),
      "agent/prt/page.md": [
        "---",
        "type: agent-contract",
        'human_page: "prt/page.md"',
        "companion_anchors:",
        "  - probe-adjust",
        "---",
        "# Agent",
        '<a id="probe-adjust"></a>',
        "## Probe Adjust Contract",
      ].join("\n"),
    });
    const result = await validateWikiCandidate({ candidateRoot: root });
    expect(result.passed).toBe(true);
  });
});

describe("rendered companion markup", () => {
  const link = "[read](../agent/prt/page.md#focus)";
  async function validate(body: string, ids = "companion_anchors: [focus]") {
    const root = await makeTempWiki({
      "quickstart.md": "---\ntype: navigation\n---\n[PRT](prt/page.md)",
      "prt/page.md":
        "---\ntype: concept\nagent_companion: agent/prt/page.md\n" +
        ids +
        "\n---\n" +
        body,
      "agent/prt/page.md":
        "---\ntype: agent-contract\nhuman_page: prt/page.md\n" +
        ids +
        "\n---\n## Focus\n",
    });
    return validateWikiCandidate({ candidateRoot: root });
  }

  it.each(["", "companion_anchors: []"])(
    "requires nonempty shared IDs (%s)",
    async (ids) => {
      const result = await validate("## Focus\n" + link, ids);
      expect(
        result.checks.find((c) => c.id === "dual_track_companions")?.status,
      ).toBe("failed");
    },
  );

  it.each([
    "## Focus\n<div>\n" + link + "\n</div>",
    "<div>\n## Focus\n</div>\n\n" + link,
    "## Focus\n[](../agent/prt/page.md)",
    '## Focus\n<a href="../agent/prt/page.md">Contract</a>',
    "## Focus\n<details>\n</details>\n" + link,
  ])(
    "rejects unrendered Markdown or non-Markdown links in %s",
    async (body) => {
      const result = await validate(body);
      expect(
        result.checks.find((c) => c.id === "dual_track_companions")?.status,
      ).toBe("failed");
    },
  );

  it("resolves rendered reference links, setext headings and explicit legacy aliases", async () => {
    const result = await validate(
      'Focus\n=====\n<span id="old"></span>\n\n[legacy](#old)\n\n[see][ref]\n\n[ref]: ../agent/prt/page.md#focus',
    );
    expect(result.checks.filter((c) => c.status === "failed")).toEqual([]);
  });
});

it("does not count an agent-only path as reader navigation", async () => {
  const root = await makeTempWiki({
    "quickstart.md": "---\ntype: navigation\n---\n[contract](agent/a.md)",
    "agent/a.md":
      "---\ntype: contract\nhuman_page: a.md\ncompanion_anchors: [x]\n---\n# X\n[article](../a.md)",
    "a.md":
      "---\ntype: concept\nagent_companion: agent/a.md\ncompanion_anchors: [x]\n---\n# X\n[contract](agent/a.md#x)",
  });
  const result = await validateWikiCandidate({ candidateRoot: root });
  expect(result.checks.find((c) => c.id === "navigation_index")?.status).toBe(
    "failed",
  );
});
