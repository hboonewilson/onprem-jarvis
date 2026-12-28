/** Where the e2e run's stub bridge listens (tests/unit/web/stub/server.mjs). */
export const STUB_PORT = Number(process.env.JARVIS_STUB_PORT ?? 8766);
export const STUB_URL = `http://127.0.0.1:${STUB_PORT}`;
/** The vault root the stub names in `hello.ack`. */
export const STUB_VAULT_ROOT = "/stub/vault";
