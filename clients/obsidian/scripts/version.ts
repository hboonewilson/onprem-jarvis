/**
 * The plug-in's next version, for `npm run release`.
 *
 * Obsidian and BRAT order plug-in versions as plain `x.y.z` numbers, so only
 * those count: a tag like `v2` or `1.0.0-beta.1` is not a plug-in release.
 */

const PLAIN = /^(\d+)\.(\d+)\.(\d+)$/;

function parse(version: string): number[] | null {
  const match = PLAIN.exec(version);
  return match ? match.slice(1).map(Number) : null;
}

function newer(a: number[], b: number[]): boolean {
  for (let i = 0; i < 3; i++) if (a[i] !== b[i]) return a[i] > b[i];
  return false;
}

/**
 * The patch after the newest of the released tags and the manifest's version.
 *
 * @param tags The repo's release tags.
 * @param manifest `version` in manifest.json; bump it by hand for a minor or major release.
 * @throws {Error} If the manifest's version is not `x.y.z`.
 */
export function nextVersion(tags: string[], manifest: string): string {
  let newest = parse(manifest);
  if (newest === null) throw new Error(`manifest.json version "${manifest}" is not x.y.z.`);
  for (const tag of tags) {
    const version = parse(tag);
    if (version !== null && newer(version, newest)) newest = version;
  }
  const [major, minor, patch] = newest;
  return `${major}.${minor}.${patch + 1}`;
}
