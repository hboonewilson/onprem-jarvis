/**
 * The sidebar and the context tray as the page shows them
 * (docs/plans/completed/plan-context-tray.md).
 *
 * `contextViewModel(state)` is pure; `renderContext(vm, el)` copies it into
 * the page. Skill names and descriptions come from OpenClaw, so they are set
 * with `textContent`, never parsed as HTML.
 */

import { MAX_TRAY_ATTACHMENTS, MAX_TRAY_FILES, MAX_TRAY_SKILLS } from "./core/index.js";

const LOADING = "Loading skills…";
const FAILED = "Could not load skills from OpenClaw. Try refresh.";

function matches(skill, query) {
  return skill.name.toLowerCase().includes(query) || skill.description.toLowerCase().includes(query);
}

function noteOf(status, items, shown) {
  if (status === "failed") return FAILED;
  if (items.length === 0) return status === "ready" ? "No skills available." : LOADING;
  return shown.length === 0 ? "No skills match." : null;
}

const baseName = (path) => path.slice(path.lastIndexOf("/") + 1);

/** A file by its name; a folder (a path ending in `/`) by its name and a slash. */
export function pathLabel(path) {
  return path.endsWith("/") ? `${baseName(path.slice(0, -1))}/` : baseName(path);
}

/** One tray chip: a skill by name, a file or folder by name with the full path as its title. */
function chipOf(kind, key, removable) {
  const folder = kind === "file" && key.endsWith("/");
  const label = kind === "skill" ? key : pathLabel(key);
  return { kind, folder, key, label, title: key, removeLabel: `Remove ${label}`, removable };
}

/**
 * One upload's chip.
 *
 * Its own kind, and its own words in the tooltip, because a referenced note
 * and an attached one are otherwise the same name on the same chip while
 * behaving differently: the agent reads a reference live and can write back
 * to it, and sees only a copy of an attachment.
 */
function uploadChip(upload, removable) {
  const { ref, name, bytes, sent, status, problem } = upload;
  const percent = status === "stored" ? 100 : bytes > 0 ? Math.floor((sent / bytes) * 100) : 0;
  return {
    kind: "upload",
    folder: false,
    key: ref,
    label: name,
    title: problem ?? `${name} — a copy on the bridge; the agent cannot write back to it`,
    status,
    percent,
    removeLabel: `Remove ${name}`,
    removable,
  };
}

/** The chat pane's line saying what rides along with a typed message. */
function composerLine(chips, locked) {
  if (chips.length === 0) return null;
  const refs = chips.map((chip) => (chip.kind === "skill" ? `$${chip.label}` : chip.label)).join(" ");
  return `${locked ? "Going with this turn" : "Goes with your next message"}: ${refs}`;
}

/**
 * Which context affordances this backend has earned, from `state.capabilities`.
 *
 * `context.css` keys off it, so the decision stays here where it is tested
 * without a DOM rather than in `render`. "none" means the sidebar, its two
 * openers and the tray are all pointless: nothing could ever go in them.
 *
 * @param {{skills: boolean, files: boolean}} capabilities From `hello.ack`.
 * @returns {"both"|"skills"|"files"|"none"} What to show.
 */
function contextMode({ skills, files }) {
  if (skills && files) return "both";
  if (skills) return "skills";
  return files ? "files" : "none";
}

function trayNote(state) {
  if (state.tray.length >= MAX_TRAY_SKILLS) return `At most ${MAX_TRAY_SKILLS} skills go with one turn.`;
  if (state.trayFiles.length >= MAX_TRAY_FILES) return `At most ${MAX_TRAY_FILES} files go with one turn.`;
  if (state.attachments.length >= MAX_TRAY_ATTACHMENTS) {
    return `At most ${MAX_TRAY_ATTACHMENTS} files go with one message.`;
  }
  return null;
}

/**
 * @param {object} state From `state.js`.
 * @returns {object} The sidebar's skills, its note and the tray's chips.
 */
export function contextViewModel(state) {
  const { status, items } = state.skills;
  const query = state.query.trim().toLowerCase();
  const shown = query === "" ? items : items.filter((skill) => matches(skill, query));
  const full = state.tray.length >= MAX_TRAY_SKILLS;
  // The tray empties as a turn starts (a voice turn's first tap): show what went with it until it ends.
  const picked = state.tray.length + state.trayFiles.length + state.attachments.length > 0;
  const went = state.turnSkills.length + state.turnFiles.length + state.turnAttachments.length > 0;
  const locked = !picked && state.turn !== null && went;
  const skills = locked ? state.turnSkills : state.tray;
  const files = locked ? state.turnFiles : state.trayFiles;
  // A locked turn has ids, not uploads: the tray's own copies went with it.
  const uploads = locked ? [] : state.attachments;
  const chips = [
    ...skills.map((name) => chipOf("skill", name, !locked)),
    ...files.map((path) => chipOf("file", path, !locked)),
    ...uploads.map((upload) => uploadChip(upload, true)),
  ];
  const mode = contextMode(state.capabilities);
  return {
    context: mode,
    sidebar: {
      available: mode !== "none",
      hidden: state.sidebarHidden,
      sheetOpen: state.sidebarOpen,
      toggleLabel: state.sidebarHidden ? "Show context" : "Hide context",
    },
    skills: shown.map(({ name, description }) => {
      const added = state.tray.includes(name);
      return { name, description, added, disabled: full && !added };
    }),
    note: noteOf(status, items, shown),
    refresh: { busy: status === "loading" },
    tray: {
      empty: chips.length === 0,
      locked,
      heading: locked ? "Context for this turn" : "Context for your next turn",
      note: trayNote(state),
      chips,
    },
    composer: composerLine(chips, locked),
    // The paperclip: only where the bridge holds a store, and not while the
    // tray belongs to a turn in flight, where a file added now would be lost.
    attach: { available: state.capabilities.attachments && !locked },
  };
}

function renderSkill(template, skill) {
  const button = template.content.firstElementChild.cloneNode(true);
  button.dataset.skill = skill.name;
  button.setAttribute("aria-pressed", String(skill.added));
  button.disabled = skill.disabled;
  button.querySelector(".skill-name").textContent = skill.name;
  button.querySelector(".skill-desc").textContent = skill.description;
  button.title = skill.description;
  button.querySelector(".skill-tag").textContent = skill.added ? "Added" : "";
  return button;
}

function renderChip(template, chip) {
  const node = template.content.firstElementChild.cloneNode(true);
  node.dataset.kind = chip.folder ? "folder" : chip.kind;
  node.title = chip.title;
  node.querySelector(".tray-chip-name").textContent = chip.label;
  if (chip.kind === "upload") {
    node.dataset.status = chip.status;
    // Through the CSSOM: a `style` attribute would be refused by the CSP
    // (`tests/browser/composer.test.mjs` proves that is not theoretical).
    node.style.setProperty("--sent", String(chip.percent));
  }
  const remove = node.querySelector("button");
  if (!chip.removable) {
    remove.remove();
    return node;
  }
  remove.dataset.unstage = chip.key;
  remove.dataset.kind = chip.kind;
  remove.setAttribute("aria-label", chip.removeLabel);
  return node;
}

/** Rebuild a list only when what it shows changed, so focus is not lost on every frame. */
function replaceIfChanged(list, key, build) {
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.replaceChildren(...build());
}

/**
 * Copy the context view model into the page. Verified manually in a browser.
 *
 * @param {object} vm From `contextViewModel`.
 * @param {Record<string, HTMLElement>} el Elements from `index.html`, by `data-role`.
 */
export function renderContext(vm, el) {
  Object.assign(el.app.dataset, {
    // What the backend declares: `context.css` hides the rest (slice 4).
    context: vm.context,
    sidebarHidden: String(vm.sidebar.hidden),
    sidebarOpen: String(vm.sidebar.sheetOpen),
    trayEmpty: String(vm.tray.empty),
  });
  el["sidebar-toggle"].setAttribute("aria-expanded", String(!vm.sidebar.hidden));
  el["sidebar-label"].textContent = vm.sidebar.toggleLabel;
  el["sidebar-btn"].setAttribute("aria-expanded", String(vm.sidebar.sheetOpen));
  el["skills-refresh"].setAttribute("aria-busy", String(vm.refresh.busy));
  el["skills-note"].hidden = vm.note === null;
  el["skills-note"].textContent = vm.note ?? "";
  replaceIfChanged(el["skills-list"], JSON.stringify(vm.skills), () =>
    vm.skills.map((skill) => renderSkill(el["skill-template"], skill)),
  );
  // The phone's sheet carries its own copy of the tray (slice 3).
  for (const prefix of ["tray", "sheet-tray"]) {
    el[`${prefix}-heading`].textContent = vm.tray.heading;
    el[`${prefix}-clear`].hidden = vm.tray.empty || vm.tray.locked;
    el[`${prefix}-empty`].hidden = !vm.tray.empty;
    replaceIfChanged(el[`${prefix}-chips`], JSON.stringify(vm.tray.chips), () =>
      vm.tray.chips.map((chip) => renderChip(el["chip-template"], chip)),
    );
  }
  el["composer-attach"].hidden = !vm.attach.available;
  el["composer-context"].hidden = vm.composer === null;
  el["composer-context-text"].textContent = vm.composer ?? "";
  el["tray-note"].hidden = vm.tray.note === null;
  el["tray-note"].textContent = vm.tray.note ?? "";
}
