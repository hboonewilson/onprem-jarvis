/**
 * What only the host knows, logged where the bridge can read it.
 *
 * `web/core` logs every shared user action as `web.ui.*` and cannot see
 * Obsidian at all, by design. Everything about the host — the plug-in
 * loading, the panel's leaf, the route the user came in by, the phone's
 * keyboard, the plug-in's own machinery — is logged here as `web.host.*`,
 * which `web/core/diagnostics.js` ships by prefix with no list entry.
 *
 * There is one log path and this is not a second one: `createClient` returns
 * the core's `log` (`web/core/client.js`), and that is what a `HostLog` sends
 * through. What it adds is timing. The most valuable host events happen
 * before there is a connection to carry them — the plug-in loads and the
 * panel opens long before a socket is open, and `Transport.send` drops a
 * frame on a closed socket — so they wait here until a panel reports one.
 *
 * Fields must be names from `SHIPPED_FIELDS` in `web/core/diagnostics.js`:
 * anything else is dropped silently on its way out. Never user content; the
 * rules are in AGENTS.md section 5 and the table is in this folder's README.
 */

/** A log line's fields: scalars only, as the protocol accepts them. */
export type HostFields = Record<string, string | number | boolean>;

/** The core's log function (`web/core/client.js`), as this module needs it. */
export type HostSink = (level: string, event: string, fields?: HostFields) => void;

/**
 * Lines held while nothing can ship them.
 *
 * The earliest are the ones kept: `plugin.loaded` and `panel.opened` say what
 * the host was before the fault, and a panel that never connects must not
 * grow a buffer without bound.
 */
export const MAX_WAITING = 50;

/** One line, as it waits for a connection. */
interface Waiting {
  level: "info" | "warn";
  event: string;
  fields: HostFields;
}

/**
 * Host events, buffered until a connection can carry them.
 *
 * Made once in the plug-in's `onload` and shared by the plug-in and every
 * panel. The last panel to report an open connection is the one that ships;
 * a reconnect goes back to buffering, so nothing is lost to a closed socket.
 */
export class HostLog {
  private sink: HostSink | null = null;
  private readonly waiting: Waiting[] = [];
  private dropped = 0;

  /**
   * Log a host event at `info`.
   *
   * @param event A `web.host.<noun>.<verb>` name.
   * @param fields Names from `SHIPPED_FIELDS`, with no user content.
   */
  event(event: string, fields: HostFields = {}): void {
    this.write({ level: "info", event, fields });
  }

  /** Log a host event at `warn`: something recoverable went wrong. */
  warn(event: string, fields: HostFields = {}): void {
    this.write({ level: "warn", event, fields });
  }

  /**
   * A connection is open: send what waited for it, and everything after.
   *
   * @param sink The connected client's `log`.
   */
  open(sink: HostSink): void {
    this.sink = sink;
    const held = this.waiting.splice(0);
    const lost = this.dropped;
    this.dropped = 0;
    for (const line of held) sink(line.level, line.event, line.fields);
    if (lost > 0) sink("warn", "web.host.log.dropped", { chunks: lost });
  }

  /** No connection: hold what comes next for the one after it. */
  close(): void {
    this.sink = null;
  }

  private write(line: Waiting): void {
    if (this.sink !== null) {
      this.sink(line.level, line.event, line.fields);
      return;
    }
    if (this.waiting.length < MAX_WAITING) this.waiting.push(line);
    else this.dropped += 1;
  }
}
