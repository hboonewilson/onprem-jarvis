// Which client is talking, as `hello` carries it (protocol v12). The values
// are coarse on purpose: a platform and a major version, never a device.
import assert from "node:assert/strict";
import { test } from "node:test";

import { coarseOs, webIdentity } from "../../../../web/core/identity.js";

const IPHONE =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1";
const IPAD =
  "Mozilla/5.0 (iPad; CPU OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1";
const ANDROID =
  "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";
const MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15";
const WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const LINUX = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const CHROMEOS = "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

test("coarseOs_anIPhone_readsTheMajorIosVersion", () => {
  assert.equal(coarseOs(IPHONE), "ios/26");
});

test("coarseOs_anIPad_readsIosFromItsOwnWording", () => {
  // iPadOS says "CPU OS 17_4", not "iPhone OS": the fault being hunted was on
  // a phone, but the plug-in runs on both.
  assert.equal(coarseOs(IPAD), "ios/17");
});

test("coarseOs_anIPhone_isNotReadAsMacOs", () => {
  // Every iOS agent says "like Mac OS X", so the order of the rules is load
  // bearing: read as macos, the one platform that matters would vanish.
  assert.ok(!coarseOs(IPHONE).startsWith("macos"));
});

test("coarseOs_android_readsItsMajorVersion", () => {
  // Android agents also say "Linux", so Android must be read first.
  assert.equal(coarseOs(ANDROID), "android/14");
});

test("coarseOs_windows_readsItsNtVersion", () => {
  assert.equal(coarseOs(WINDOWS), "windows/10");
});

test("coarseOs_macOs_saysNoVersionBecauseSafariFreezesIt", () => {
  // Safari reports 10_15_7 on every Mac, so a version here would be a lie.
  assert.equal(coarseOs(MAC), "macos");
});

test("coarseOs_linux_saysNoVersion", () => {
  assert.equal(coarseOs(LINUX), "linux");
});

test("coarseOs_chromeOs_isNotReadAsLinux", () => {
  assert.equal(coarseOs(CHROMEOS), "chromeos");
});

test("coarseOs_anAgentItCannotRead_saysNothingRatherThanGuessing", () => {
  assert.equal(coarseOs("Secret Browser/1.0"), undefined);
  assert.equal(coarseOs(undefined), undefined);
});

test("coarseOs_keepsOnlyAPlatformAndAMajorVersion", () => {
  // The protocol refuses anything longer or freer than this, and a whole
  // agent string names a device. Nothing read here may carry one.
  for (const agent of [IPHONE, IPAD, ANDROID, MAC, WINDOWS, LINUX, CHROMEOS]) {
    const os = coarseOs(agent);
    assert.match(os, /^[a-z]+(\/\d+)?$/, `${os} is not a coarse platform`);
    assert.ok(os.length <= 32);
  }
});

test("webIdentity_namesThePageAndItsPlatform", () => {
  assert.deepEqual(webIdentity({ navigator: { userAgent: IPHONE } }), { client: "web", os: "ios/26" });
});

test("webIdentity_withoutAReadablePlatform_namesOnlyThePage", () => {
  // An absent field is left out: `hello` refuses an empty one, and the bridge
  // logs a missing field better than it logs "".
  assert.deepEqual(webIdentity({ navigator: { userAgent: "Secret Browser/1.0" } }), { client: "web" });
  assert.deepEqual(webIdentity({}), { client: "web" });
});

test("webIdentity_reportsNoVersionForThePageItself", () => {
  // The bridge serves the page, so the page's version is the bridge's: there
  // is nothing a `client_version` here could tell the log it does not know.
  assert.ok(!("client_version" in webIdentity({ navigator: { userAgent: IPHONE } })));
  assert.ok(!("host" in webIdentity({ navigator: { userAgent: IPHONE } })));
});
