// frontend/scripts/check-no-inline-script.mjs - fails when build/index.html holds an inline script.
// nginx's Content-Security-Policy allows scripts from this site only (script-src 'self'), so a
// script without src, or an inline event handler, would be blocked in production.
import { readFileSync } from "node:fs";

const file = process.argv[2] || "build/index.html";
const html = readFileSync(file, "utf8").replace(/<!--[\s\S]*?-->/g, "");
const problems = [];
for (const [tag] of html.matchAll(/<script\b[^>]*>/gi)) {
  if (!/\ssrc\s*=/i.test(tag)) problems.push(`inline script: ${tag}`);
}
for (const [attr] of html.matchAll(/\son[a-z]+\s*=\s*["'][^"']*["']/gi)) {
  problems.push(`inline event handler:${attr}`);
}
if (problems.length) {
  console.error(`${file}:\n  ${problems.join("\n  ")}`);
  process.exit(1);
}
console.log(`${file}: no inline script`);
