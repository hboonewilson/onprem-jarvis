/**
 * The transcript panel's header, past-sessions list and reading banner
 * (docs/plans/completed/plan-persistent-turns.md, slice 3). Styled as the rest of
 * the page: eyebrow day headings, rows like the Skills list, amber for "now".
 *
 * `pastViewModel(state)` is pure; `renderPast(vm, el)` copies it into the
 * page. Titles are the user's own words: set as text, never as HTML.
 */

const DATE = new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short" });
const TIME = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });

const titleOf = (session) => (session?.title ? session.title : "Untitled");
const turnsOf = (n) => `${n} ${n === 1 ? "turn" : "turns"}`;
const startOfDay = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
const DAY_MS = 24 * 60 * 60 * 1000;

/**
 * The heading a session is listed under: Today, Yesterday, or its date.
 *
 * @param {Date} date When the session was last used.
 * @param {Date} now The current time.
 * @returns {string}
 */
export function dayLabel(date, now) {
  const days = Math.round((startOfDay(now) - startOfDay(date)) / DAY_MS);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return DATE.format(date);
}

function noteOf(past) {
  if (past.viewing !== null) {
    if (past.viewing.status === "loading") return "Loading…";
    return past.viewing.status === "failed" ? "Couldn’t load this session. Try again." : null;
  }
  if (!past.open) return null;
  if (past.status === "loading") return "Loading past sessions…";
  if (past.status === "failed") return "Couldn’t load past sessions. Try again.";
  return past.sessions.length === 0 ? "No past sessions yet. They’re kept for 5 days." : null;
}

function itemOf(session, currentSession, now) {
  const last = new Date(session.last_at);
  return {
    key: session.key,
    title: titleOf(session),
    current: session.key === currentSession,
    turns: turnsOf(session.turns),
    day: dayLabel(last, now),
    time: TIME.format(last),
  };
}

/**
 * @param {object} state From `state.js`.
 * @param {Date} [now] The current time, for the day headings.
 * @returns {object} The panel's title, its header button, the list, or the session being read.
 */
export function pastViewModel(state, now = new Date()) {
  const { past, currentSession } = state;
  const viewing = past.viewing;
  const listing = past.open && viewing === null;
  const session = viewing === null ? undefined : past.sessions.find((s) => s.key === viewing.key);
  return {
    open: past.open,
    viewing: viewing !== null,
    title: viewing !== null ? "Past session" : past.open ? "Past sessions" : "Transcript",
    toggleLabel: past.open ? "Back" : "Past sessions",
    note: noteOf(past),
    list: listing && past.status === "ready" ? past.sessions.map((s) => itemOf(s, currentSession, now)) : null,
    banner:
      viewing === null
        ? null
        : { title: titleOf(session), when: session ? `${dayLabel(new Date(session.last_at), now)} · ${TIME.format(new Date(session.last_at))}` : "" },
    entries: viewing?.entries ?? null,
  };
}

function renderDay(doc, label) {
  const li = doc.createElement("li");
  li.className = "eyebrow past-day";
  li.textContent = label;
  return li;
}

function renderItem(template, item) {
  const li = template.content.firstElementChild.cloneNode(true);
  const button = li.querySelector(".past-item");
  button.dataset.key = item.key;
  button.setAttribute("aria-current", String(item.current));
  li.querySelector(".past-title").textContent = item.title;
  li.querySelector(".past-meta").textContent = `${item.time} · ${item.turns}`;
  li.querySelector(".past-now").hidden = !item.current;
  return li;
}

/** Rows under a heading for each day, in the list's order (newest first). */
function renderList(vm, el) {
  const doc = el["past-list"].ownerDocument;
  const nodes = [];
  let day = null;
  for (const item of vm.list ?? []) {
    if (item.day !== day) nodes.push(renderDay(doc, (day = item.day)));
    nodes.push(renderItem(el["past-template"], item));
  }
  el["past-list"].replaceChildren(...nodes);
}

/**
 * Copy the view model into the transcript panel. Verified manually in a browser.
 *
 * @param {object} vm From `pastViewModel`.
 * @param {Record<string, HTMLElement>} el Elements from `index.html`, by `data-role`.
 */
export function renderPast(vm, el) {
  const listing = vm.open && !vm.viewing;
  el["panel-title"].textContent = vm.title;
  el["past-toggle-label"].textContent = vm.toggleLabel;
  el["past-toggle"].setAttribute("aria-expanded", String(vm.open));
  el["past-note"].hidden = vm.note === null;
  el["past-note"].textContent = vm.note ?? "";
  el["past-banner"].hidden = vm.banner === null;
  el["past-banner-when"].textContent = vm.banner?.when ?? "";
  el["past-banner-title"].textContent = vm.banner?.title ?? "";
  el["past-list"].hidden = !listing;
  el.transcript.hidden = listing;
  renderList(vm, el);
}
