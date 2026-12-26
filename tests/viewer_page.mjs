// Calls the viewer page's own functions: node viewer_page.mjs <frontend dir>, with [[function, argument], ...] on stdin.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { runInThisContext } from "node:vm";

const read = (file) => readFileSync(join(process.argv[2], file), "utf8");
runInThisContext(read("dial.js")); // its functions are global, as on the page
const page = await import(`data:text/javascript,${encodeURIComponent(read("viewer/chart.js"))}`);
const calls = JSON.parse(readFileSync(0, "utf8"));
console.log(JSON.stringify(calls.map(([name, argument]) => (page[name] ?? globalThis[name])(argument))));
