/**
 * A fingerprint of the `foundry` package a freeze embeds, plus the script that froze it.
 *
 * Both frozen bundles carry `foundry`: the CLI as its whole program, Formulator
 * so its locked-catalog connector can import. Neither ever looks at the checkout
 * again, so a bundle can be arbitrarily older than the source it was made from.
 * Each build stamps this and each `--check` recomputes it.
 *
 * Path and content, both: a renamed file with identical bytes is a different
 * tree, and `install_presets` walks directories by name.
 */

import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { basename, join, relative, sep } from 'node:path';

export function foundrySourceHash(kit, script) {
  // The CLI freezes the agent extra, including the tokenizer version whose
  // cache keys and checksums the bundled vocabulary files must match.
  return sourceHash(kit, script, new Set())
    .update(readFileSync(join(kit, 'pyproject.toml')))
    .digest('hex');
}

export function formulatorSourceHash(kit, script) {
  return sourceHash(kit, script, new Set(['agent_server', 'resources/tiktoken_cache'])).digest('hex');
}

function sourceHash(kit, script, excluded) {
  const root = join(kit, 'foundry');
  const hash = createHash('sha256');
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) =>
      a.name < b.name ? -1 : 1,
    )) {
      if (entry.name === '__pycache__' || entry.name.endsWith('.pyc')) continue;
      const path = join(dir, entry.name);
      const name = relative(root, path).split(sep).join('/');
      if (excluded.has(name)) continue;
      if (entry.isDirectory()) walk(path);
      else {
        hash.update(name);
        hash.update(readFileSync(path));
      }
    }
  };
  walk(root);
  hash.update(basename(script));
  hash.update(readFileSync(script));
  return hash;
}

/** The fingerprint a stamp recorded, or null when it predates them. */
export function stampedHash(stamp) {
  if (!existsSync(stamp)) return null;
  const line = readFileSync(stamp, 'utf8')
    .split('\n')
    .find((row) => row.startsWith('source: '));
  return line ? line.slice(8).trim() : null;
}
