#!/usr/bin/env node
/**
 * Stage the runtime the FA Foundry harness runs on into `extra/dsh/`.
 *
 * The tree is not in version control: it is ~280MB across tens of thousands of
 * files, and what is reproducible is the version in the pin, not the bytes. Run
 * this once after `npm install`; `npm run package` checks for it and stops
 * rather than building an app whose workbench never starts.
 *
 * The version is read from the kit's own `dsh-plugin/package.json`
 * (`dsh.foundry.harness`) rather than restated here. That file already declares
 * the tool roster, the profiles and the presets; the harness it runs on belongs
 * beside them, and a second copy of the number is a second thing to keep true.
 *
 *   node scripts/fetch-harness.mjs           stage it
 *   node scripts/fetch-harness.mjs --check   verify without touching anything
 *   node scripts/fetch-harness.mjs --refresh-local  refresh checked local assets; no npm
 */

import { execFileSync } from 'node:child_process';
import { adaptClient } from './adapt-harness-client.mjs';
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const APP = join(HERE, '..');
const KIT = join(APP, '..');
const PLUGIN_DIR = join(KIT, 'dsh-plugin');
const STAGE = join(APP, 'extra', 'dsh');
const PIN_FILE = join(STAGE, 'PIN');

const kit = JSON.parse(readFileSync(join(PLUGIN_DIR, 'package.json'), 'utf8'));
const harness = kit.dsh.foundry.harness;
const PIN = `${harness.package}@${harness.version}`;
// The rc.2 boot calls Cordis 4.0's HMR/config-watch APIs. Its published ^
// ranges also admit the incompatible 4.1/1.1 plugin family on a cold install.
const HARNESS_OVERRIDES = harness.overrides ?? {};

function pinOnDisk() {
  if (!existsSync(PIN_FILE)) return null;
  const line = readFileSync(PIN_FILE, 'utf8').split('\n').find((row) => row.startsWith('pin:'));
  return line ? line.slice(4).trim() : null;
}

function checkDependencyPins(modules, problems, visited = new Set()) {
  if (!existsSync(modules)) return;
  const canonical = realpathSync(modules);
  if (visited.has(canonical)) return;
  visited.add(canonical);
  const packageDirs = [];
  for (const entry of readdirSync(modules, { withFileTypes: true })) {
    if (entry.name.startsWith('.') || (!entry.isDirectory() && !entry.isSymbolicLink())) continue;
    if (entry.name.startsWith('@')) {
      for (const scoped of readdirSync(join(modules, entry.name), { withFileTypes: true })) {
        if (scoped.isDirectory() || scoped.isSymbolicLink()) {
          packageDirs.push([`${entry.name}/${scoped.name}`, join(modules, entry.name, scoped.name)]);
        }
      }
    } else packageDirs.push([entry.name, join(modules, entry.name)]);
  }
  for (const [directoryName, packageDir] of packageDirs) {
    const manifest = join(packageDir, 'package.json');
    if (existsSync(manifest)) {
      const installed = JSON.parse(readFileSync(manifest, 'utf8'));
      const name = Object.hasOwn(HARNESS_OVERRIDES, installed.name) ? installed.name : directoryName;
      const version = HARNESS_OVERRIDES[name];
      if (version && installed.version !== version) {
        problems.push(`harness dependency ${name} at ${relative(STAGE, packageDir)} is staged at ${installed.version}, the kit pins ${version}`);
      }
    }
    // npm may retain a nested copy even when the staging-root version is right.
    // Node resolves that consumer-local copy first, so check the whole tree.
    checkDependencyPins(join(packageDir, 'node_modules'), problems, visited);
  }
}

function check(validateAdapter = true) {
  const problems = [];
  if (!existsSync(join(STAGE, harness.entry))) {
    problems.push(`no runtime entry at extra/dsh/${harness.entry}`);
  }
  const staged = pinOnDisk();
  if (staged !== PIN) problems.push(`staged pin is ${staged ?? 'absent'}, the kit declares ${PIN}`);
  for (const [name, version] of Object.entries(HARNESS_OVERRIDES)) {
    const manifest = join(STAGE, 'node_modules', name, 'package.json');
    if (!existsSync(manifest)) {
      problems.push(`harness dependency ${name} is absent, the kit pins ${version}`);
      continue;
    }
  }
  checkDependencyPins(join(STAGE, 'node_modules'), problems);
  /*
   * The bundle has to be inside the runtime's own tree, not only in the
   * profile. Measured in U10: under `ELECTRON_RUN_AS_NODE` the loader does not
   * resolve the package from the profile at all, and the specifier is imported
   * from the install tree's own copy of the loader -- so this is the copy that
   * makes the boot work in a packaged app, where nothing may write into the
   * bundle at run time.
   */
  if (!existsSync(join(STAGE, 'node_modules', kit.name, 'package.json'))) {
    problems.push(`the period bundle is not staged at extra/dsh/node_modules/${kit.name}`);
  }
  if (existsSync(join(STAGE, 'node_modules', 'dsh-univer-office'))) {
    problems.push('stale dsh-univer-office in extra/dsh/node_modules');
  }
  if (validateAdapter) {
    try { adaptClient(STAGE, {check: true}); } catch (error) { problems.push(String(error.message)); }
  }
  return problems;
}

if (process.argv.includes('--check')) {
  const problems = check();
  if (problems.length === 0) {
    console.log(`harness staged: ${PIN}`);
    process.exit(0);
  }
  for (const problem of problems) console.error(`harness: ${problem}`);
  console.error('run `npm run harness` first');
  process.exit(1);
}

const refreshLocal = process.argv.includes('--refresh-local');
if (refreshLocal) {
  const problems = check(false);
  if (problems.length) throw new Error(`Cannot refresh absent or mismatched runtime: ${problems.join('; ')}`);
}
mkdirSync(STAGE, { recursive: true });
writeFileSync(
  join(STAGE, 'package.json'),
  `${JSON.stringify({ name: 'foundry-harness-stage', private: true, type: 'module', overrides: HARNESS_OVERRIDES }, null, 2)}\n`,
);

console.log(`staging ${PIN} into extra/dsh …`);
// No lifecycle hooks are required by the pinned runtime.
if (!refreshLocal) execFileSync('npm', ['install', PIN, '--no-audit', '--no-fund', '--omit=dev', '--ignore-scripts'], {
  cwd: STAGE,
  stdio: 'inherit',
});

/*
 * A copy rather than a link. A symlink out of the staged tree points at a
 * checkout that a packaged app does not carry, and electron-builder would
 * either follow it into the source directory or ship a dangling name.
 */
const bundleTarget = join(STAGE, 'node_modules', kit.name);
rmSync(bundleTarget, { recursive: true, force: true });
cpSync(PLUGIN_DIR, bundleTarget, {
  recursive: true,
  filter: (src) => !src.endsWith('node_modules') && !src.endsWith('.DS_Store'),
});

adaptClient(STAGE);

writeFileSync(
  PIN_FILE,
  [
    `pin: ${PIN}`,
    `entry: ${harness.entry}`,
    ...Object.entries(HARNESS_OVERRIDES).map(([name, version]) => `override: ${name}@${version}`),
    `bundle: node_modules/${kit.name} (copied from ../../dsh-plugin)`,
    'staged-by: scripts/fetch-harness.mjs',
    '',
    'Not in version control. Regenerate with `npm run harness`.',
    '',
  ].join('\n'),
);

const problems = check();
if (problems.length) {
  for (const problem of problems) console.error(`harness: ${problem}`);
  process.exit(1);
}
console.log(`harness staged: ${PIN}`);
