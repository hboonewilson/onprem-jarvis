/**
 * Which client is talking, for the bridge log.
 *
 * The identity goes in `hello`, once per connection (protocol v12), and the
 * bridge stamps it on every `client.log` line of that connection
 * (`onprem_jarvis.bridge.client_log`). One person runs the page in Safari and
 * the plug-in in Obsidian against one bridge; until v12 the log could not
 * tell them apart, and a fault in one had to be matched to turns by
 * wall-clock time.
 *
 * **Nothing here may identify the person.** No agent string passed through
 * whole, no device name, no serial: a platform and a major version, which is
 * what separates "iOS 26 broke capture" from "this phone did". The protocol
 * refuses anything longer or freer (`HelloPayload`), so a value that grows
 * past coarse is a refused connection, not a quiet leak.
 */

/**
 * How a platform is read out of an agent string, most specific first.
 *
 * Order is load bearing twice: every iOS agent says "like Mac OS X", and
 * every Android agent says "Linux", so the general rules must come last.
 * macOS and Linux carry no version — Safari reports `10_15_7` on every Mac,
 * so a number there would be a lie, and desktop Linux has none in the agent.
 */
const PLATFORMS = [
  [/\biPhone OS (\d+)/, "ios"],
  [/\bCPU OS (\d+)/, "ios"],
  [/\bAndroid (\d+)/, "android"],
  [/\bCrOS\b/, "chromeos"],
  [/\bWindows NT (\d+)/, "windows"],
  [/\bMac OS X\b/, "macos"],
  [/\bLinux\b/, "linux"],
];

/** What the web page calls itself in `hello`. */
export const WEB_CLIENT = "web";

/**
 * The platform and its major version, as coarse as it can be read.
 *
 * An iPad in desktop mode sends a Mac's agent string and reads as `macos`;
 * that is the agent lying, not this reading it wrong, and guessing would be
 * worse than a known-coarse answer.
 *
 * @param {string|undefined} userAgent The host's agent string.
 * @returns {string|undefined} `ios/26`, `android/14`, `macos`, or undefined
 *   where nothing is recognised. Never a guess.
 */
export function coarseOs(userAgent) {
  if (typeof userAgent !== "string") return undefined;
  for (const [pattern, name] of PLATFORMS) {
    const found = pattern.exec(userAgent);
    if (found) return found[1] === undefined ? name : `${name}/${found[1]}`;
  }
  return undefined;
}

/**
 * The web page's identity for `hello`.
 *
 * No `client_version`: the bridge serves this page, so the page's version is
 * the bridge's own and a field here would say nothing the log does not know.
 * No `host`: the page is its own host.
 *
 * @param {object} win The window, or anything with a `navigator`.
 * @returns {{client: string, os?: string}} Only the fields that are known: an
 *   absent one is left out, because `hello` takes no empty value.
 */
export function webIdentity(win) {
  const os = coarseOs(win?.navigator?.userAgent);
  return os === undefined ? { client: WEB_CLIENT } : { client: WEB_CLIENT, os };
}
