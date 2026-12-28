/**
 * The page's entry point: a file rather than an inline `<script>`, because the
 * bridge sends a Content-Security-Policy that forbids inline script and inline
 * style (`CSP` in `src/onprem_jarvis/bridge/server.py`).
 *
 * That policy also costs the waveform its per-bar `style="--h: …; --d: …"`
 * attributes, so the bars carry their shape as `data-h` and `data-d` and this
 * sets the custom properties through the CSSOM, which the policy allows. The
 * shapes must be in place before `start`: `Meter` reads `--h` off each bar
 * when it is built.
 */

import { start } from "./main.js";

/**
 * Give each waveform bar the shape and animation offset the markup declares.
 *
 * @param {Document} doc The page.
 */
export function shapeBars(doc) {
  for (const bar of doc.querySelectorAll(".bar[data-h]")) {
    bar.style.setProperty("--h", bar.dataset.h);
    bar.style.setProperty("--d", bar.dataset.d);
  }
}

shapeBars(window.document);
start(window);
