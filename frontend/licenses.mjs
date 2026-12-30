/**
 * After the build: dist/licenses.txt with the licence text of everything that is in the panel
 * (libraries and the font). The build stops for a licence that nobody has looked at yet.
 */
import { readdirSync, readFileSync, writeFileSync } from "node:fs";

// Fit for a program under AGPL-3.0-or-later (OFL: a font beside it).
const FINE = ["0BSD", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MIT", "OFL-1.1"];

const { packages } = JSON.parse(readFileSync("package-lock.json", "utf8"));
const parts = Object.entries(packages)
  // Tailwind is a build tool, but its base styles are in the CSS file.
  .filter(([path, info]) => (path && !info.dev && !info.devOptional && !info.optional) || path === "node_modules/tailwindcss")
  .map(([path, info]) => {
    const name = `${path.split("node_modules/").pop()} ${info.version}`;
    if (!FINE.includes(info.license)) throw new Error(`${name}: check the licence "${info.license}"`);
    const file = readdirSync(path).find((f) => /^licen[cs]e/i.test(f));
    if (!file) throw new Error(`${name}: no licence text`);
    return `${name} (${info.license})\n\n${readFileSync(`${path}/${file}`, "utf8").trim()}\n`;
  });
writeFileSync(
  "dist/licenses.txt",
  ["Third-party parts of the RaushPBX panel and their licences\n", ...parts].join(`\n${"-".repeat(80)}\n\n`),
);
