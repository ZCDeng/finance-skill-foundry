#!/usr/bin/env node
// Validate that a packed .app carries everything it runs, on a Mac that has nothing else.
//
// electron-builder's afterPack hook, after the font check, and usable by hand on an
// installed app. No runtime is started: this reads the tree. What a clean machine
// does with that tree is `tools/verify_standalone_bundle.cjs`.
//
// Every entry below is something a release went out without, or would have gone out
// without silently: the app starts, and one screen never works.
const {createHash} = require('node:crypto');
const {closeSync, existsSync, lstatSync, openSync, readdirSync, readFileSync, readSync, realpathSync} = require('node:fs');
const {join, relative, resolve} = require('node:path');
const {checkPackagedFont} = require('./check-packaged-font.cjs');

/** Files and directories under Contents/Resources, and who reads them. */
const REQUIRED = [
  // The frozen CLI and the resources tree `foundry/resources.py` resolves into.
  'foundry/foundry',
  ...['demo_pack', 'fixtures', 'method', 'tool_contracts', 'formulator-plugin', 'templates', 'data_templates']
    .map((name) => `foundry/_internal/foundry/resources/${name}/`),
  'foundry/_internal/foundry/resources/method/FOUNDRY.md',
  'foundry/_internal/foundry/resources/formulator-plugin/locked_catalog_data_loader.py',
  ...['analysis_tools', 'finance_tools', 'period_tools', 'f3_tools', 'seat_rosters', 'shortcuts']
    .map((name) => `foundry/_internal/foundry/resources/tool_contracts/${name}.json`),
  // Data Formulator and the frontend `app.py` serves from `__file__`.
  'formulator/data_formulator',
  'formulator/_internal/data_formulator/dist/index.html',
  'formulator/_internal/foundry/',
  // Font licenses beside the fonts (OFL §2). The figure license is hash-checked.
  'fonts/OFL.txt',
  'fonts/asap-sharp/OFL.txt',
];

/**
 * What the main process `require`s from the archive. electron-builder copies the
 * production `node_modules` in on its own; a change to `files` or to how the main
 * process is built could quietly stop that, and only report import would notice.
 */
const ASAR_REQUIRED = [
  'dist-electron/main.js',
  'dist-electron/preload.js',
  'dist-electron/agent/host.js',
  'dist-electron/agent/client.js',
  'dist-electron/reports/worker.js',
  'dist-vite/index.html',
  'node_modules/pdfjs-dist/legacy/build/pdf.mjs',
  'node_modules/mammoth/package.json',
  'node_modules/docx/package.json',
  'node_modules/linkedom/package.json',
  'node_modules/@modelcontextprotocol/sdk/package.json',
];

/** The renderer's faces, which Vite renames with a hash: one prefix per file `fonts.css` names. */
const RENDERER_FONTS = [
  'NotoSansSC-variable',
  'asap-000',
  'asap-001',
  'asap-002',
  'IBMPlexMono-Regular',
  'IBMPlexMono-SemiBold',
  'IBMPlexMono-Bold',
];

const CPU_X86_64 = 0x01000007;
const CPU_ARM64 = 0x0100000c;
const CPU_NAMES = {[CPU_X86_64]: 'x86_64', [CPU_ARM64]: 'arm64'};

/** The architectures of a Mach-O file, or null when it is not one. */
function machoArchs(path) {
  const fd = Buffer.isBuffer(path) ? null : openSync(path, 'r');
  const read = (target, offset) => fd === null
    ? path.copy(target, 0, offset, offset + target.length)
    : readSync(fd, target, 0, target.length, offset);
  try {
    const head = Buffer.alloc(8);
    if (read(head, 0) < 8) return null;
    const magicBE = head.readUInt32BE(0);
    if (magicBE === 0xcafebabe || magicBE === 0xcafebabf) {
      // Java class files share this magic; their second word is a version, far above any arch count.
      const count = head.readUInt32BE(4);
      if (count === 0 || count > 16) return null;
      const size = magicBE === 0xcafebabe ? 20 : 32;
      const table = Buffer.alloc(count * size);
      if (read(table, 8) !== table.length) return [];
      return Array.from({length: count}, (_, i) => table.readUInt32BE(i * size));
    }
    if (magicBE === 0xbebafeca || magicBE === 0xbfbafeca) {
      // A fat header written little-endian. Nothing produces these, but nothing forbids them.
      const count = head.readUInt32LE(4);
      if (count === 0 || count > 16) return null;
      const size = magicBE === 0xbebafeca ? 20 : 32;
      const table = Buffer.alloc(count * size);
      if (read(table, 8) !== table.length) return [];
      return Array.from({length: count}, (_, i) => table.readUInt32LE(i * size));
    }
    const magicLE = head.readUInt32LE(0);
    if (magicLE === 0xfeedfacf || magicLE === 0xfeedface) return [head.readUInt32LE(4)];
    // Big-endian thin files (PowerPC, say): the same magic, byte-swapped, and a big-endian CPU type.
    if (magicBE === 0xfeedfacf || magicBE === 0xfeedface) return [head.readUInt32BE(4)];
    return null;
  } finally {
    if (fd !== null) closeSync(fd);
  }
}

// The pre-migration release had 13,204 + 23 + 326 regular files in the
// retired runtime, plugin and CLI. Count logical bytes, excluding symlinks.
const BASELINE = {files: 13553, bytes: 360054864 + 453479 + 71706172, formulator: 743961802};
const MIB = 2 ** 20;
const RETIRED = /(?:^|\/)(?:dsh(?:-plugin|-univer-[^/]*)?|@deepseek-ai\/dsh[^/]*|finance-skill-foundry-dsh|@univerjs(?:-pro)?|harness-client|dist-electron\/harness)(?:\/|$)/i;
const CDN = /(?:https?:)?\/\/(?:[\w.-]*cdn[\w.-]*|(?:[\w.-]+\.)?(?:unpkg\.com|jsdelivr\.net|fonts\.googleapis\.com|gstatic\.com|cloudfront\.net|esm\.sh|skypack\.dev|use\.typekit\.net|ajax\.googleapis\.com))(?=[:/?#"'\s]|$)/i;
// Inspect code, web content and configuration. Distribution metadata and
// upstream licenses can cite hosting sites without loading anything from them.
const WEB_ASSET = /\.(?:html?|[cm]?jsx?|tsx?|css|json|svg|xml|webmanifest|py|txt|ya?ml|toml|map|ini|conf)$/i;

function checkPath(name, problems) {
  if (RETIRED.test(name)) problems.push(`retired runtime: ${name}`);
  if (/_API_KEY|(?:^|\/)\.env(?:\.|$)/i.test(name)) problems.push(`credential file: ${name}`);
}

function checkWebAsset(name, bytes, problems) {
  const text = bytes.toString('utf8').replaceAll('\\/', '/');
  const remoteTag = /<(?:link|script|img|iframe|source|embed)\b[^>]{0,512}?\b(?:href|src)\s*=\s*["']?(?:https?:)?\/\//i;
  const remoteCss = /(?:\burl\(\s*["']?|@import\s+["'])(?:https?:)?\/\//;
  if (CDN.test(text) || remoteTag.test(text) || remoteCss.test(text)) problems.push(`external CDN URL: ${name}`);
}

function checkArch(name, archs, problems) {
  if (archs.length !== 1 || archs[0] !== CPU_ARM64) {
    const labels = archs.map((cpu) => CPU_NAMES[cpu] ?? `0x${cpu.toString(16)}`);
    problems.push(`not arm64: ${name} (${labels.join(', ')})`);
  }
}

// Scan names even for empty directories and symlinks. Keep the two frozen
// trees separate from the shell so staging and afterPack run the same checks.
function scanTree(root, problems, skip = new Set(), resources) {
  const stats = {files: 0, bytes: 0, machO: 0};
  const resolved = realpathSync(root);
  function walk(dir) {
    for (const entry of readdirSync(dir, {withFileTypes: true})) {
      const path = join(dir, entry.name);
      if (skip.has(path)) continue;
      const name = relative(root, path);
      checkPath(name, problems);
      if (entry.isDirectory()) walk(path);
      else if (entry.isSymbolicLink()) {
        if (relative(resolved, realpathSync(path)).startsWith('..')) problems.push(`external symlink: ${name}`);
      } else if (entry.isFile()) {
        stats.files++;
        const bytes = lstatSync(path).size;
        stats.bytes += bytes;
        if (resources && name.startsWith('Contents/Resources/')) {
          resources.bytes += bytes;
          resources.files++;
        }
        const archs = machoArchs(path);
        if (archs) {
          stats.machO++;
          checkArch(name, archs, problems);
        }
        if (WEB_ASSET.test(name)) checkWebAsset(name, readFileSync(path), problems);
      }
    }
  }
  walk(root);
  return stats;
}

function checkTokenizer(root, problems) {
  const cache = join(root, '_internal/foundry/resources/tiktoken_cache');
  // A changed file and a rewritten packaged checksum list must fail together.
  const source = join(__dirname, '../../foundry/resources/tiktoken_cache');
  const file = (name) => {
    const path = join(cache, name);
    if (!lstatSync(path).isFile()) throw new Error(`not a bundled tokenizer file: ${name}`);
    return readFileSync(path);
  };
  try {
    const manifest = readFileSync(join(source, 'SHA256SUMS'), 'utf8');
    if (!lstatSync(cache).isDirectory() || file('SHA256SUMS').toString('utf8') !== manifest) {
      throw new Error('unexpected cache directory or SHA256SUMS');
    }
    const entries = manifest.trim().split(/\r?\n/);
    if (entries.length !== 2 || readdirSync(cache).length !== 3) throw new Error('expected both offline encodings');
    for (const line of entries) {
      const [, expected, name] = /^([a-f0-9]{64})\s+([a-f0-9]{40})$/.exec(line) ?? [];
      if (!name || createHash('sha256').update(file(name)).digest('hex') !== expected) {
        throw new Error(`SHA-256 mismatch: ${name ?? 'invalid manifest'}`);
      }
    }
  } catch (error) {
    problems.push(`offline tiktoken_cache: ${error.message}`);
  }
}

function checkFrozenBundle(root, kind, problems) {
  const stats = scanTree(root, problems);
  const cli = kind === 'foundry';
  const bin = join(root, cli ? 'foundry' : 'data_formulator');
  if (!existsSync(bin) || !lstatSync(bin).isFile() || !machoArchs(bin)) problems.push(`not Mach-O: ${bin}`);
  if (cli) {
    checkTokenizer(root, problems);
    if (stats.bytes > 155 * MIB) problems.push('foundry exceeds 155 MiB');
    stats.removedFiles = BASELINE.files - stats.files;
    stats.savedBytes = BASELINE.bytes - stats.bytes;
    if (stats.removedFiles < 12000 || stats.savedBytes < 255 * MIB) problems.push('expected savings of 12,000 files and 255 MiB');
  } else {
    if (stats.bytes > BASELINE.formulator + 5 * MIB) problems.push('formulator grew by more than 5 MiB');
    for (const name of ['agentscope', 'foundry/agent_server', 'foundry/resources/tiktoken_cache']) {
      if (existsSync(join(root, '_internal', name))) problems.push(`unexpected agent files in formulator: ${name}`);
    }
  }
  return stats;
}

function checkArchive(archive, problems) {
  // Keep this import lazy. CI freezes the Python CLI without npm dependencies.
  const asar = require('@electron/asar');
  const entries = new Set();
  let machO = 0;
  for (const raw of asar.listPackage(archive, {isPack: false})) {
    const name = raw.replaceAll('\\', '/').replace(/^\//, '');
    checkPath(name, problems);
    const stat = asar.statFile(archive, name, false);
    if (!('size' in stat)) continue;
    entries.add(name);
    if (stat.unpacked) {
      // The archive stores a pointer. The unpacked tree is scanned separately.
      if (!existsSync(join(archive + '.unpacked', name))) problems.push(`missing unpacked entry: ${name}`);
      continue;
    }
    const bytes = asar.extractFile(archive, name);
    const archs = machoArchs(bytes);
    if (archs) {
      checkArch(`app.asar/${name}`, archs, problems);
      machO++;
    }
    if (WEB_ASSET.test(name)) checkWebAsset(`app.asar/${name}`, bytes, problems);
  }
  for (const entry of ASAR_REQUIRED) if (!entries.has(entry)) problems.push(`missing in app.asar: ${entry}`);
  const fonts = [...entries].filter((entry) => entry.startsWith('dist-vite/') && entry.endsWith('.woff2'));
  for (const face of RENDERER_FONTS) {
    const file = fonts.find((entry) => entry.split('/').pop().startsWith(`${face}-`) || entry.endsWith(`/${face}.woff2`));
    if (!file) problems.push(`renderer font not in app.asar: ${face}.woff2`);
    else if (face === 'NotoSansSC-variable') {
      const {output} = require('../src/assets/fonts/noto-sans-sc/manifest.json');
      const bytes = asar.extractFile(archive, file);
      if (bytes.length !== output.bytes || createHash('sha256').update(bytes).digest('hex') !== output.sha256) {
        problems.push(`renderer font differs from the approved offline font: ${file}`);
      }
    }
  }
  return machO;
}

function checkPackagedBundle(appPath) {
  const app = resolve(appPath);
  const resources = join(app, 'Contents/Resources');
  const problems = [];

  for (const entry of REQUIRED) {
    const wantDir = entry.endsWith('/');
    try {
      const stat = lstatSync(join(resources, entry));
      if (wantDir ? !stat.isDirectory() : !stat.isFile()) problems.push(`not a ${wantDir ? 'directory' : 'file'}: ${entry}`);
    } catch {
      problems.push(`missing: ${entry}`);
    }
  }

  const frozen = {};
  const dirs = new Set();
  for (const kind of ['foundry', 'formulator']) {
    const root = join(resources, kind);
    if (!existsSync(root) || !lstatSync(root).isDirectory()) {
      problems.push(`missing bundled directory: ${kind}`);
      continue;
    }
    dirs.add(root);
    frozen[kind] = checkFrozenBundle(root, kind, problems);
  }
  const totals = {files: 0, bytes: 0};
  const shell = scanTree(app, problems, dirs, totals);
  let count = shell.machO;
  for (const stats of Object.values(frozen)) {
    count += stats.machO;
    totals.files += stats.files;
    totals.bytes += stats.bytes;
  }
  const executable = join(app, 'Contents/MacOS', require('../package.json').productName);
  if (!existsSync(executable) || !machoArchs(executable)) problems.push('missing Mach-O app executable');
  try {
    count += checkArchive(join(resources, 'app.asar'), problems);
  } catch (error) {
    problems.push(`app.asar unreadable: ${error.message}`);
  }
  if (problems.length) throw new Error(`Packaged bundle is incomplete:\n  ${problems.join('\n  ')}`);
  return {status: 'passed', appPath: app, required: REQUIRED.length + ASAR_REQUIRED.length, rendererFonts: RENDERER_FONTS.length, machO: count, resources: totals, frozen};
}

async function afterPack(context) {
  if (context.electronPlatformName !== 'darwin') return;
  const app = join(context.appOutDir, context.packager.appInfo.productFilename + '.app');
  console.log(JSON.stringify({check: 'packaged_report_fonts', ...checkPackagedFont(app)}));
  console.log(JSON.stringify({check: 'packaged_bundle', ...checkPackagedBundle(app)}));
}
module.exports = afterPack;
module.exports.checkPackagedBundle = checkPackagedBundle;
module.exports.machoArchs = machoArchs;
module.exports.checkFrozenBundle = checkFrozenBundle;

if (require.main === module) {
  try {
    if (process.argv.length !== 3) throw new Error('Usage: node app/scripts/check-packaged-bundle.cjs /absolute/path/FA\u00a0Foundry.app');
    console.log(JSON.stringify(checkPackagedFont(process.argv[2])));
    console.log(JSON.stringify(checkPackagedBundle(process.argv[2])));
  } catch (error) {
    console.error(JSON.stringify({status: 'failed', error: error.message}));
    process.exitCode = 1;
  }
}
