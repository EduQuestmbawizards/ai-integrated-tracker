import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

function collectSourceFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name !== "__tests__") {
        out.push(...collectSourceFiles(full));
      }
    } else if (entry.name.endsWith(".tsx") || entry.name.endsWith(".css")) {
      out.push(full);
    }
  }
  return out;
}

describe("Strict 3-color design system audit", () => {
  it("uses only #FFFFFF, #C9A227, and #000000 without Tailwind color/shadow classes", () => {
    const srcDir = path.resolve(__dirname, "../..");
    const files = collectSourceFiles(srcDir);
    expect(files.length).toBeGreaterThan(5);

    const allowedHex = new Set(["#FFFFFF", "#C9A227", "#000000", "#ffffff", "#c9a227", "#000000"]);
    const forbiddenTailwind =
      /\b(?:bg|text|border|ring|shadow)-(?:gray|slate|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-/;

    for (const file of files) {
      const content = fs.readFileSync(file, "utf8");
      const hexMatches = content.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
      for (const hex of hexMatches) {
        expect(allowedHex.has(hex), `Disallowed hex ${hex} in ${file}`).toBe(true);
      }
      expect(forbiddenTailwind.test(content), `Forbidden Tailwind color class in ${file}`).toBe(
        false
      );
    }
  });
});
