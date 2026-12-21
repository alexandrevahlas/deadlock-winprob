// Calls the viewer page's own functions: node viewer_page.mjs <chart.js>, with [[function, argument], ...] on stdin.
import { readFileSync } from "node:fs";

const page = await import(`data:text/javascript,${encodeURIComponent(readFileSync(process.argv[2], "utf8"))}`);
const calls = JSON.parse(readFileSync(0, "utf8"));
console.log(JSON.stringify(calls.map(([name, argument]) => page[name](argument))));
