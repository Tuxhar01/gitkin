// Regenerates the inline no-JS fallback SVG in index.html from the constellation formation.
// Run from site/: node --experimental-strip-types tools/gen-static-svg.mjs
import { readFileSync, writeFileSync } from "node:fs";
import { buildStaticSvgInner } from "../src/engine/staticFallback.ts";

const file = new URL("../index.html", import.meta.url);
const html = readFileSync(file, "utf8");
const re = /(<svg class="stage-fallback"[^>]*>)[\s\S]*?(<\/svg>)/;
if (!re.test(html)) throw new Error("stage-fallback svg not found");
writeFileSync(file, html.replace(re, (_, open, close) => `${open}${buildStaticSvgInner()}${close}`));
console.log("index.html updated");
