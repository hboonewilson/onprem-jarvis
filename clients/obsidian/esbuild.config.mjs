// Bundles the plug-in and the shared client core (web/core) into main.js, the
// one script Obsidian loads. `obsidian` and `electron` are provided by the app.
import path from "node:path";
import { fileURLToPath } from "node:url";

import esbuild from "esbuild";

const here = path.dirname(fileURLToPath(import.meta.url));
const watch = process.argv.includes("--watch");

const context = await esbuild.context({
  entryPoints: [path.join(here, "src/main.ts")],
  outfile: path.join(here, "main.js"),
  bundle: true,
  format: "cjs",
  platform: "browser",
  target: "es2022",
  external: ["obsidian", "electron"],
  alias: {
    "jarvis-core": path.join(here, "../../web/core/index.js"),
    // Pure: the past-sessions list as the web page shows it.
    "jarvis-past-view": path.join(here, "../../web/past_view.js"),
    "jarvis-composer-box": path.join(here, "../../web/composer_box.js"),
  },
  sourcemap: watch ? "inline" : false,
  logLevel: "info",
});

if (watch) {
  await context.watch();
} else {
  await context.rebuild();
  await context.dispose();
}
