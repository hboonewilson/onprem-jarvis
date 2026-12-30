# Design: nothing but `tailscale serve` may front the bridge

Decision, dated 2026-11-04 (open-source slice 7), moved here from `README.md`
on 2026-12-30 because it is a design decision and not a front page.
`SECURITY.md` states the same boundary for a reporter; this file states it for
someone deploying, and says what each rule costs.

The bridge has no password and no session cookie. It authenticates every
WebSocket and `/api/` request by one request header, `Tailscale-User-Login`,
and checks it against `BRIDGE_ALLOWED_USERS`. That header is trustworthy for
exactly one reason: `tailscale serve` authenticates the tailnet identity
itself and **overwrites** whatever the client sent. Nothing else in the chain
does that. Behind nginx, Caddy, a tunnel, or no proxy at all, any client can
simply send the header and be believed — and what is behind `/ws` is an agent
with shell tools, so a forged identity is a shell, not a leak.

So the deployment is pinned on both sides:

- **The bridge binds loopback only.** It refuses to start on any other
  address (`onprem_jarvis.bridge.trust`), because off loopback the header is settable
  by anything that can route to the port.
- **`BRIDGE_TRUST_PROXY=tailscale` must be set** for the header to be read at
  all. Unset — the default — the bridge trusts no front end and answers `/ws`
  and `/api/` with 403. There is deliberately no value for "some other proxy
  checked the user already": adding one means proving that proxy strips
  client-supplied identity headers.
- **Origin is checked too** (`BRIDGE_ALLOWED_ORIGINS`), so another page open
  in a tailnet browser cannot drive the agent, and a client that sends no
  `Origin` at all is refused.

What this does *not* defend against, stated plainly: another process on the
same machine as the bridge. It can reach the loopback port and set the header
itself. Treat shell access to the bridge's host as equivalent to agent access,
and do not co-host the bridge with untrusted local workloads.
