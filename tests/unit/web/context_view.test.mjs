// The sidebar and tray as the page shows them (docs/plans/completed/plan-context-tray.md).

import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_TRAY_SKILLS } from "../../../web/core/context.js";
import { contextViewModel } from "../../../web/context_view.js";
import { initialState } from "../../../web/core/state.js";
import { viewModel } from "../../../web/views.js";

const SKILLS = [
  { name: "github", description: "Issues and pull requests." },
  { name: "weather", description: "Forecasts from wttr.in." },
];
const at = (extra = {}) => ({ ...initialState(), skills: { status: "ready", items: SKILLS }, ...extra });

test("skills_listedWithWhetherEachIsInTheTray", () => {
  const vm = contextViewModel(at({ tray: ["weather"] }));

  assert.deepEqual(vm.skills, [
    { name: "github", description: "Issues and pull requests.", added: false, disabled: false },
    { name: "weather", description: "Forecasts from wttr.in.", added: true, disabled: false },
  ]);
});

test("filter_matchesNameOrDescriptionIgnoringCase", () => {
  assert.deepEqual(contextViewModel(at({ query: "WEA" })).skills.map((s) => s.name), ["weather"]);
  assert.deepEqual(contextViewModel(at({ query: "pull" })).skills.map((s) => s.name), ["github"]);
});

test("note_saysWhyTheListIsEmpty", () => {
  const note = (extra) => contextViewModel({ ...initialState(), ...extra }).note;

  assert.equal(note({ skills: { status: "idle", items: [] } }), "Loading skills…");
  assert.equal(note({ skills: { status: "loading", items: [] } }), "Loading skills…");
  assert.match(note({ skills: { status: "failed", items: [] } }), /could not load/i);
  assert.equal(note({ skills: { status: "ready", items: [] } }), "No skills available.");
  assert.equal(note({ skills: { status: "ready", items: SKILLS }, query: "zzz" }), "No skills match.");
  assert.equal(note({ skills: { status: "ready", items: SKILLS } }), null);
});

test("failedRefreshWithSkillsShown_keepsThemAndSaysSo", () => {
  const vm = contextViewModel(at({ skills: { status: "failed", items: SKILLS } }));

  assert.equal(vm.skills.length, 2);
  assert.match(vm.note, /could not load/i);
});

test("refresh_isBusyWhileLoading", () => {
  assert.equal(contextViewModel(at({ skills: { status: "loading", items: SKILLS } })).refresh.busy, true);
  assert.equal(contextViewModel(at()).refresh.busy, false);
});

test("fullTray_disablesSkillsNotInIt", () => {
  const many = Array.from({ length: MAX_TRAY_SKILLS + 1 }, (_, i) => ({ name: `s${i}`, description: "" }));
  const tray = many.slice(0, MAX_TRAY_SKILLS).map((s) => s.name);

  const vm = contextViewModel(at({ skills: { status: "ready", items: many }, tray }));

  assert.equal(vm.skills.at(-1).disabled, true);
  assert.equal(vm.skills[0].disabled, false, "a picked skill can still be taken out");
  assert.match(vm.tray.note, /at most 8/i);
});

test("tray_chipsInPickedOrderWithRemoveLabels", () => {
  const vm = contextViewModel(at({ tray: ["weather", "github"] }));

  assert.deepEqual(vm.tray, {
    empty: false,
    locked: false,
    heading: "Context for your next turn",
    note: null,
    chips: [
      { kind: "skill", folder: false, key: "weather", label: "weather", title: "weather", removeLabel: "Remove weather", removable: true },
      { kind: "skill", folder: false, key: "github", label: "github", title: "github", removeLabel: "Remove github", removable: true },
    ],
  });
});

test("tray_emptyByDefault", () => {
  const vm = contextViewModel(at());

  assert.deepEqual([vm.tray.empty, vm.tray.chips, vm.composer], [true, [], null]);
});

test("tray_duringTheTurnItWentWith_staysShownLocked", () => {
  // The tray empties when the turn starts, at the first tap of a voice turn,
  // while the user is still talking: it must not look lost.
  const vm = contextViewModel(at({ turn: "t", tray: [], turnSkills: ["weather"] }));

  assert.equal(vm.tray.empty, false);
  assert.equal(vm.tray.locked, true);
  assert.equal(vm.tray.heading, "Context for this turn");
  assert.deepEqual(vm.tray.chips.map((c) => [c.label, c.removable]), [["weather", false]]);
});

test("tray_afterTheTurnEnds_isEmptyAgain", () => {
  assert.equal(contextViewModel(at({ turn: null, turnSkills: ["weather"] })).tray.empty, true);
});

test("tray_pickedForTheNextTurnDuringOne_showsTheNextTurns", () => {
  const vm = contextViewModel(at({ turn: "t", tray: ["github"], turnSkills: ["weather"] }));

  assert.equal(vm.tray.locked, false);
  assert.deepEqual(vm.tray.chips.map((c) => c.label), ["github"]);
});

test("composer_saysWhatGoesWithTheNextMessage", () => {
  assert.equal(contextViewModel(at({ tray: ["weather", "github"] })).composer, "Goes with your next message: $weather $github");
  assert.equal(contextViewModel(at({ turn: "t", turnSkills: ["weather"] })).composer, "Going with this turn: $weather");
});

test("sidebar_hiddenAndSheet", () => {
  assert.deepEqual(contextViewModel(at()).sidebar, { available: true, hidden: false, sheetOpen: false, toggleLabel: "Hide context" });
  assert.equal(contextViewModel(at({ sidebarHidden: true })).sidebar.toggleLabel, "Show context");
  assert.equal(contextViewModel(at({ sidebarOpen: true })).sidebar.sheetOpen, true);
});

test("transcriptEntry_showsTheSkillsItsTurnCarried", () => {
  const entries = [{ id: "t:user", turn: "t", role: "user", text: "rain?", pending: false, interrupted: false, skills: ["weather"] }];

  assert.deepEqual(viewModel({ ...initialState(), entries }).entries[0].skills, ["weather"]);
});

test("transcriptEntry_withSavedJunkSkills_showsOnlyNames", () => {
  const entries = [{ id: "t:user", turn: "t", role: "user", text: "x", pending: false, interrupted: false, skills: ["ok", 3, null] }];

  assert.deepEqual(viewModel({ ...initialState(), entries }).entries[0].skills, ["ok"]);
  const plain = [{ ...entries[0], skills: undefined }];
  assert.deepEqual(viewModel({ ...initialState(), entries: plain }).entries[0].skills, []);
});

test("tray_filesComeAfterSkillsByNameWithTheirPathAsTitle", () => {
  const vm = contextViewModel(at({ tray: ["weather"], trayFiles: ["/data/vault/notes/a.md"] }));

  assert.deepEqual(vm.tray.chips[1], {
    kind: "file", folder: false, key: "/data/vault/notes/a.md", label: "a.md", title: "/data/vault/notes/a.md", removeLabel: "Remove a.md", removable: true,
  });
  assert.equal(vm.composer, "Goes with your next message: $weather a.md");
});

test("tray_lockedDuringATurnThatCarriedOnlyFiles", () => {
  const vm = contextViewModel(at({ turn: "t", turnFiles: ["/r/a.md"] }));

  assert.equal(vm.tray.locked, true);
  assert.deepEqual(vm.tray.chips.map((c) => c.label), ["a.md"]);
});

test("tray_fullOfFiles_saysSo", () => {
  const trayFiles = Array.from({ length: 20 }, (_, i) => `/r/${i}.md`);

  assert.match(contextViewModel(at({ trayFiles })).tray.note, /at most 20 files/i);
});

test("tray_aFolderChipShowsItsNameWithASlash", () => {
  const vm = contextViewModel(at({ trayFiles: ["/data/vault/notes/"] }));

  assert.deepEqual(vm.tray.chips[0], {
    kind: "file", folder: true, key: "/data/vault/notes/", label: "notes/", title: "/data/vault/notes/", removeLabel: "Remove notes/", removable: true,
  });
  assert.equal(vm.composer, "Goes with your next message: notes/");
});

test("transcriptEntry_folderChipsKeepTheirPath", () => {
  const entries = [{ id: "t:user", turn: "t", role: "user", text: "look", pending: false, interrupted: false, files: ["/data/vault/notes/"] }];

  assert.deepEqual(viewModel({ ...initialState(), entries }).entries[0].files, ["/data/vault/notes/"]);
});

test("transcriptEntry_anAttachment_isNamedLikeAReference", () => {
  // The tray chip went with the message; the entry is all that is left to
  // say what the turn carried.
  const entries = [{ id: "t:user", turn: "t", role: "user", text: "look", pending: false, interrupted: false, attachments: ["Post_chiefs_run.gpx"] }];

  assert.deepEqual(viewModel({ ...initialState(), entries }).entries[0].attachments, ["Post_chiefs_run.gpx"]);
});

test("transcriptEntry_anAttachmentFromStorage_keepsOnlyNames", () => {
  // Saved entries come back from storage and may hold anything.
  const entries = [{ id: "t:user", turn: "t", role: "user", text: "look", pending: false, interrupted: false, attachments: [{ bad: 1 }, "ok.md"] }];

  assert.deepEqual(viewModel({ ...initialState(), entries }).entries[0].attachments, ["ok.md"]);
});

const uploading = (over = {}) => ({
  ref: "r1",
  id: "abc123XYZ",
  name: "notes.md",
  bytes: 100,
  status: "stored",
  sent: 100,
  ...over,
});

test("uploadChip_aStoredFile_isItsOwnKindOfChip", () => {
  // A referenced note and an attached one are the same name on the same
  // chip, and behave differently: the agent can edit one and not the other.
  const vm = contextViewModel(at({ attachments: [uploading()] }));

  const [chip] = vm.tray.chips;
  assert.equal(chip.kind, "upload");
  assert.equal(chip.label, "notes.md");
  assert.match(chip.title, /copy/i);
});

test("uploadChip_aFileReference_saysItIsTheLiveFile", () => {
  const vm = contextViewModel(at({ trayFiles: ["/data/vault/a.md"] }));

  assert.equal(vm.tray.chips[0].kind, "file");
  assert.equal(vm.tray.chips[0].title, "/data/vault/a.md");
});

test("uploadChip_whileSending_showsHowFarItHasGot", () => {
  const vm = contextViewModel(at({ attachments: [uploading({ status: "sending", sent: 25 })] }));

  const [chip] = vm.tray.chips;
  assert.equal(chip.status, "sending");
  assert.equal(chip.percent, 25);
});

test("uploadChip_beforeAnIdIsIssued_showsNoProgressYet", () => {
  const vm = contextViewModel(at({ attachments: [uploading({ status: "offering", sent: 0 })] }));

  assert.equal(vm.tray.chips[0].percent, 0);
});

test("uploadChip_anEmptyFileBeingSent_doesNotDivideByZero", () => {
  const vm = contextViewModel(at({ attachments: [uploading({ bytes: 0, sent: 0, status: "sending" })] }));

  assert.equal(vm.tray.chips[0].percent, 0);
});

test("uploadChip_oneThatFailed_saysWhyInsteadOfAPercentage", () => {
  const failed = uploading({ status: "failed", problem: "That file is too large." });
  const vm = contextViewModel(at({ attachments: [failed] }));

  const [chip] = vm.tray.chips;
  assert.equal(chip.status, "failed");
  assert.match(chip.title, /too large/);
});

test("uploadChips_comeAfterTheSkillsAndFiles", () => {
  const vm = contextViewModel(
    at({ tray: ["weather"], trayFiles: ["/a.md"], attachments: [uploading()] }),
  );

  assert.deepEqual(
    vm.tray.chips.map((chip) => chip.kind),
    ["skill", "file", "upload"],
  );
});

test("trayNote_aFullSetOfUploads_saysSo", () => {
  const full = Array.from({ length: 10 }, (_, n) => uploading({ ref: `r${n}` }));

  assert.match(contextViewModel(at({ attachments: full })).tray.note, /10 files/);
});

test("composerLine_withAnUpload_namesIt", () => {
  const vm = contextViewModel(at({ attachments: [uploading()] }));

  assert.match(vm.composer, /notes\.md/);
});

test("paperclip_withoutTheCapability_isNotOffered", () => {
  // The bridge has no store, so a file could never be sent.
  const vm = contextViewModel(at());

  assert.equal(vm.attach.available, false);
});

test("paperclip_withTheCapability_isOffered", () => {
  const vm = contextViewModel(at({ capabilities: { skills: true, files: true, attachments: true } }));

  assert.equal(vm.attach.available, true);
});

test("paperclip_whileATurnIsLocked_isNotOffered", () => {
  // The tray belongs to the turn in flight; a file added now would be lost.
  const vm = contextViewModel(
    at({
      capabilities: { skills: true, files: true, attachments: true },
      turn: "t-1",
      turnFiles: ["/a.md"],
    }),
  );

  assert.equal(vm.attach.available, false);
});
