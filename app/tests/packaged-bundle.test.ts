import {cpSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, truncateSync, writeFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {tmpdir} from 'node:os';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {afterEach, describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const {checkPackagedBundle, machoArchs} = require('../scripts/check-packaged-bundle.cjs');
const asar = require('@electron/asar');

const ARM64 = 0x0100000c;
const X86_64 = 0x01000007;

/** A thin 64-bit Mach-O header for one CPU, which is all the check reads. */
function thin(cpu: number): Buffer {
  const head = Buffer.alloc(32);
  head.writeUInt32LE(0xfeedfacf, 0);
  head.writeUInt32LE(cpu, 4);
  return head;
}

function fat(cpus: number[]): Buffer {
  const head = Buffer.alloc(8 + cpus.length * 20);
  head.writeUInt32BE(0xcafebabe, 0);
  head.writeUInt32BE(cpus.length, 4);
  cpus.forEach((cpu, i) => head.writeUInt32BE(cpu, 8 + i * 20));
  return head;
}

const RESOURCE_FILES = [
  'foundry/foundry',
  'foundry/_internal/foundry/resources/method/FOUNDRY.md',
  'formulator/data_formulator',
  'formulator/_internal/data_formulator/dist/index.html',
  'formulator/_internal/foundry/__init__.pyc',
  'foundry/_internal/foundry/resources/formulator-plugin/locked_catalog_data_loader.py',
  ...['analysis_tools', 'finance_tools', 'period_tools', 'f3_tools', 'seat_rosters', 'shortcuts']
    .map((name) => `foundry/_internal/foundry/resources/tool_contracts/${name}.json`),
  'fonts/OFL.txt',
  'fonts/asap-sharp/OFL.txt',
  ...['demo_pack', 'fixtures', 'formulator-plugin', 'templates', 'data_templates']
    .map((name) => `foundry/_internal/foundry/resources/${name}/.keep`),
];

const TOKENIZERS = fileURLToPath(new URL('../../foundry/resources/tiktoken_cache/', import.meta.url));
const NOTO = readFileSync(fileURLToPath(new URL('../src/assets/fonts/noto-sans-sc/NotoSansSC-variable.woff2', import.meta.url)));
const ASAR_FILES: Record<string, string | Buffer> = {
  'dist-electron/main.js': '',
  'dist-electron/preload.js': '',
  'dist-electron/agent/host.js': '',
  'dist-electron/agent/client.js': '',
  'dist-electron/reports/worker.js': '',
  'dist-vite/index.html': '',
  'dist-vite/assets/NotoSansSC-variable-Hx1.woff2': NOTO,
  'node_modules/pdfjs-dist/legacy/build/pdf.mjs': '',
  'node_modules/mammoth/package.json': '{}',
  'node_modules/docx/package.json': '{}',
  'node_modules/linkedom/package.json': '{}',
  'node_modules/@modelcontextprotocol/sdk/package.json': '{}',
  ...Object.fromEntries(
    ['asap-000', 'asap-001', 'asap-002', 'IBMPlexMono-Regular', 'IBMPlexMono-SemiBold', 'IBMPlexMono-Bold']
      .map((face) => [`dist-vite/assets/${face}-Hx1.woff2`, 'wOF2']),
  ),
};

const dirs: string[] = [];
afterEach(() => { for (const dir of dirs.splice(0)) rmSync(dir, {recursive: true, force: true}); });

function put(path: string, content: string | Buffer) {
  mkdirSync(dirname(path), {recursive: true});
  writeFileSync(path, content);
}

async function fixture(options: {asarFiles?: typeof ASAR_FILES} = {}) {
  const base = mkdtempSync(join(tmpdir(), 'foundry-packed-bundle-'));
  dirs.push(base);
  const app = join(base, 'FA Foundry.app');
  const resources = join(app, 'Contents/Resources');
  for (const file of RESOURCE_FILES) put(join(resources, file), '');
  const cache = join(resources, 'foundry/_internal/foundry/resources/tiktoken_cache');
  cpSync(TOKENIZERS, cache, {recursive: true});
  put(join(resources, 'foundry/foundry'), thin(ARM64));
  put(join(resources, 'formulator/data_formulator'), thin(ARM64));
  put(join(app, 'Contents/MacOS/FA Foundry'), thin(ARM64));
  const source = join(base, 'asar-source');
  for (const [file, content] of Object.entries(options.asarFiles ?? ASAR_FILES)) put(join(source, file), content);
  await asar.createPackage(source, join(resources, 'app.asar'));
  return {app, resources, cache};
}

describe('packaged bundle completeness', () => {
  it('reports the two frozen trees separately and accounts for the retired runtime', async () => {
    const {app} = await fixture();
    const result = checkPackagedBundle(app);
    expect(result).toMatchObject({status: 'passed', machO: 3});
    expect(result.frozen.foundry.removedFiles).toBeGreaterThanOrEqual(12000);
    expect(result.frozen.foundry.savedBytes).toBeGreaterThanOrEqual(255 * 2 ** 20);
    expect(result.frozen.formulator.bytes).toBe(thin(ARM64).length);
    expect(result.resources.bytes).toBeGreaterThan(result.frozen.foundry.bytes + result.frozen.formulator.bytes);
    expect(result.resources.files).toBe(result.frozen.foundry.files + result.frozen.formulator.files + 3);
  });

  it('refuses retired resources, including empty directories and both frozen mirrors', async () => {
    const {app, resources} = await fixture();
    for (const dir of ['dsh', 'dsh-plugin', 'foundry/_internal/foundry/resources', 'formulator/_internal/foundry/resources']) {
      const path = dir.includes('/') ? join(dir, 'dsh-plugin') : dir;
      mkdirSync(join(resources, path), {recursive: true});
      expect(() => checkPackagedBundle(app)).toThrow(/retired runtime: .*dsh/);
      rmSync(join(resources, path), {recursive: true});
    }
  });

  it('detects credential files and CDN dependencies both inside the archive and on disk', async () => {
    const {app, resources} = await fixture({asarFiles: {
      ...ASAR_FILES,
      'dist-electron/EXAMPLE_API_KEY.local': 'bad',
      'dist-vite/assets/theme.css': '@import url("//fonts.googleapis.com/css");',
      'dist-electron/harness/host.js': '',
      'dist-vite/assets/native.node': thin(X86_64),
    }});
    put(join(resources, 'formulator/_internal/data_formulator/dist/index.html'), '<script src="https://cdn.example.org/app.js"></script>');
    put(join(resources, 'nested/test_API_KEY.txt'), 'bad');
    expect(() => checkPackagedBundle(app)).toThrow('retired runtime: dist-electron/harness');
    expect(() => checkPackagedBundle(app)).toThrow('credential file: dist-electron/EXAMPLE_API_KEY.local');
    expect(() => checkPackagedBundle(app)).toThrow('credential file: Contents/Resources/nested/test_API_KEY.txt');
    expect(() => checkPackagedBundle(app)).toThrow('external CDN URL: app.asar/dist-vite/assets/theme.css');
    expect(() => checkPackagedBundle(app)).toThrow('external CDN URL: _internal/data_formulator/dist/index.html');
    expect(() => checkPackagedBundle(app)).toThrow('not arm64: app.asar/dist-vite/assets/native.node');
  });

  it('compares tokenizer data and its manifest with the trusted release checksums', async () => {
    const {app, cache} = await fixture();
    const name = readdirSync(cache).find((entry) => entry !== 'SHA256SUMS')!;
    writeFileSync(join(cache, name), 'altered');
    expect(() => checkPackagedBundle(app)).toThrow('SHA-256 mismatch');
    writeFileSync(join(cache, 'SHA256SUMS'), '');
    expect(() => checkPackagedBundle(app)).toThrow('SHA256SUMS');
    cpSync(TOKENIZERS, cache, {recursive: true});
    rmSync(join(cache, name));
    expect(() => checkPackagedBundle(app)).toThrow('offline tiktoken_cache');
    symlinkSync(join(TOKENIZERS, name), join(cache, name));
    expect(() => checkPackagedBundle(app)).toThrow('not a bundled tokenizer file');
  });

  it('keeps agent data out of Formulator and enforces both byte budgets', async () => {
    const {app, resources} = await fixture();
    for (const [kind, bytes] of [['foundry', 155 * 2 ** 20], ['formulator', 715 * 2 ** 20]] as const) {
      const path = join(resources, kind, 'oversized');
      put(path, '');
      truncateSync(path, bytes);
      expect(() => checkPackagedBundle(app)).toThrow(kind === 'foundry' ? 'foundry exceeds' : 'formulator grew');
      rmSync(path);
    }
    mkdirSync(join(resources, 'formulator/_internal/foundry/resources/tiktoken_cache'), {recursive: true});
    expect(() => checkPackagedBundle(app)).toThrow('unexpected agent files in formulator');
  });

  it('counts regular files even when tiny files stay below the byte budget', async () => {
    const {app, resources} = await fixture();
    const root = join(resources, 'foundry');
    for (let i = 0; i < 1554; i++) writeFileSync(join(root, `empty-${i}`), '');
    expect(() => checkPackagedBundle(app)).toThrow('expected savings of 12,000 files');
  });

  it('rejects remote scripts on an arbitrary host and escaped CDN references', async () => {
    const {app, resources} = await fixture();
    put(join(resources, 'index.html'), '<script src="https://assets.example.org/office.js"></script>');
    put(join(resources, 'config.txt'), String.raw`https:\/\/unpkg.com/library`);
    expect(() => checkPackagedBundle(app)).toThrow('external CDN URL: Contents/Resources/index.html');
    expect(() => checkPackagedBundle(app)).toThrow('external CDN URL: Contents/Resources/config.txt');
  });

  it('checks the actual variable font in the renderer archive', async () => {
    const {app} = await fixture({asarFiles: {...ASAR_FILES, 'dist-vite/assets/NotoSansSC-variable-Hx1.woff2': 'wOF2'}});
    expect(() => checkPackagedBundle(app)).toThrow('renderer font differs');
  });

  it('names a missing service binary and a missing resources directory', async () => {
    const {app, resources} = await fixture();
    rmSync(join(resources, 'formulator/data_formulator'));
    rmSync(join(resources, 'foundry/_internal/foundry/resources/demo_pack'), {recursive: true});
    expect(() => checkPackagedBundle(app)).toThrow('missing: foundry/_internal/foundry/resources/demo_pack/');
    expect(() => checkPackagedBundle(app)).toThrow('missing: formulator/data_formulator');
  });

  it('refuses Intel slices in both thin and universal Mach-O files', async () => {
    const {app, resources} = await fixture();
    put(join(resources, 'universal.node'), fat([X86_64, ARM64]));
    expect(() => checkPackagedBundle(app)).toThrow('not arm64: Contents/Resources/universal.node (x86_64, arm64)');
    put(join(resources, 'foundry/extension.so'), thin(X86_64));
    expect(() => checkPackagedBundle(app)).toThrow('not arm64: extension.so (x86_64)');
  });

  it('reads byte-swapped thin and fat headers too', () => {
    const base = mkdtempSync(join(tmpdir(), 'foundry-packed-bundle-'));
    dirs.push(base);
    const ppc = Buffer.alloc(32);
    ppc.writeUInt32BE(0xfeedface, 0);
    ppc.writeUInt32BE(0x00000012, 4);
    writeFileSync(join(base, 'ppc'), ppc);
    expect(machoArchs(join(base, 'ppc'))).toEqual([0x12]);
    const swappedFat = Buffer.alloc(8 + 20);
    swappedFat.writeUInt32BE(0xbebafeca, 0);
    swappedFat.writeUInt32LE(1, 4);
    swappedFat.writeUInt32LE(ARM64, 8);
    writeFileSync(join(base, 'fat'), swappedFat);
    expect(machoArchs(join(base, 'fat'))).toEqual([ARM64]);
  });

  it('does not mistake a Java class file for a universal binary', () => {
    const base = mkdtempSync(join(tmpdir(), 'foundry-packed-bundle-'));
    dirs.push(base);
    const path = join(base, 'A.class');
    const head = Buffer.alloc(8);
    head.writeUInt32BE(0xcafebabe, 0);
    head.writeUInt32BE(0x00000034, 4);
    writeFileSync(path, head);
    expect(machoArchs(path)).toBeNull();
  });

  it('names a main-process dependency missing from the archive', async () => {
    const {'node_modules/pdfjs-dist/legacy/build/pdf.mjs': _, ...rest} = ASAR_FILES;
    const {app} = await fixture({asarFiles: rest});
    expect(() => checkPackagedBundle(app)).toThrow('missing in app.asar: node_modules/pdfjs-dist/legacy/build/pdf.mjs');
  });

  it('refuses a renderer face Vite never emitted', async () => {
    const {'dist-vite/assets/asap-001-Hx1.woff2': _, ...rest} = ASAR_FILES;
    const {app} = await fixture({asarFiles: rest});
    expect(() => checkPackagedBundle(app)).toThrow('renderer font not in app.asar: asap-001.woff2');
  });
});
