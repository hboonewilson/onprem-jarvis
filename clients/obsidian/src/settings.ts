/**
 * The plug-in's settings (plan-obsidian-plugin, slice 6), and what is wrong
 * with a bridge URL before the panel tries it. Pure; `main.ts` shows them in
 * Settings → Jarvis.
 */

export interface JarvisSettings {
  /** The bridge's `https://host` as `tailscale serve` exposes it. */
  bridgeUrl: string;
  /** What the assistant is called in the panel; empty for the core's default. */
  name: string;
  /** Show "What this device can do", for checking a new device. */
  deviceCheck: boolean;
  /** Where the panel opens: the right sidebar, or a tab (the whole screen on a phone). */
  openIn: "sidebar" | "tab";
}

export const DEFAULT_SETTINGS: JarvisSettings = { bridgeUrl: "", name: "", deviceCheck: false, openIn: "sidebar" };

/**
 * Why `url` cannot be the bridge's address, or null if it can.
 *
 * @param url As typed in the settings.
 */
export function bridgeUrlProblem(url: string): string | null {
  if (!url) return "Set the bridge URL in Settings → Jarvis.";
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return "The bridge URL should look like https://bridge.your-tailnet.ts.net";
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return "The bridge URL should start with https://";
  return null;
}
