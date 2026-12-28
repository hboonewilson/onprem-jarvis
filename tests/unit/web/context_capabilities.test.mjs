// The page shows only the context affordances the backend declares
// (docs/plans/completed/plan-open-source.md, slice 4). Pure view models, so the
// decision is tested without a DOM; `context.css` keys off `vm.context`.

import assert from "node:assert/strict";
import { test } from "node:test";

import { contextViewModel } from "../../../web/context_view.js";
import { filesViewModel } from "../../../web/files_view.js";
import { initialState } from "../../../web/core/state.js";

const at = (capabilities, extra = {}) => ({ ...initialState(), capabilities, ...extra });
const both = { skills: true, files: true };

test("context_whenBothAreDeclared_isBoth", () => {
  assert.equal(contextViewModel(at(both)).context, "both");
});

test("context_withoutFiles_isSkillsOnly", () => {
  assert.equal(contextViewModel(at({ skills: true, files: false })).context, "skills");
});

test("context_withoutSkills_isFilesOnly", () => {
  assert.equal(contextViewModel(at({ skills: false, files: true })).context, "files");
});

test("context_withNeither_isNone", () => {
  assert.equal(contextViewModel(at({ skills: false, files: false })).context, "none");
});

test("context_withNeither_hasNoSidebarToOffer", () => {
  const vm = contextViewModel(at({ skills: false, files: false }));

  assert.equal(vm.sidebar.available, false);
  assert.equal(contextViewModel(at(both)).sidebar.available, true);
});

test("filterPlaceholder_followsTheTabActuallyShown", () => {
  // With no skills the reducer has already moved the tab, so the filter must agree.
  const vm = filesViewModel(at({ skills: false, files: true }, { tab: "files" }));

  assert.equal(vm.placeholder, "Filter files");
});
