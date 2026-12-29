import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CHANNELS } from '../electron/ipc/contract.js';

const read = (rel: string) => readFileSync(new URL(rel, import.meta.url), 'utf8');
const builder = read('../electron-builder.yml');
const scripts = JSON.parse(read('../package.json')).scripts;
const resources = '/A/FA Foundry.app/Contents/Resources';
const originalResources = Object.getOwnPropertyDescriptor(process, 'resourcesPath');

// Exercise main's actual resolution and startup order without loading Electron.
const desktop = vi.hoisted(() => ({
  app: {
    isPackaged: true, getAppPath: vi.fn(), getPath: vi.fn(() => '/user/app'),
    requestSingleInstanceLock: vi.fn(), hasSingleInstanceLock: vi.fn(), quit: vi.fn(),
    on: vi.fn(), whenReady: vi.fn(async () => undefined),
  },
  files: new Set<string>(), agent: vi.fn(), register: vi.fn(), focus: vi.fn(), send: vi.fn(), theme: { themeSource: 'system' },
}));
vi.mock('node:fs', async load => ({
  ...await load<typeof import('node:fs')>(), existsSync: (path: string) => desktop.files.has(path),
}));
vi.mock('electron', () => ({
  app: desktop.app, nativeTheme: desktop.theme, safeStorage: {},
  session: { defaultSession: { webRequest: { onHeadersReceived: vi.fn() } } },
  BrowserWindow: class {
    webContents = { send: desktop.send };
    static getAllWindows() { return [{ isMinimized: () => false, focus: desktop.focus }]; }
    on() {}
    once() {}
    loadFile() {}
    loadURL() {}
  },
}));
vi.mock('../electron/ipc/register.js', () => ({ registerIpc: desktop.register }));
vi.mock('../electron/agent/host.js', () => ({ AgentHost: desktop.agent }));
vi.mock('../electron/credentials.js', () => ({ providerStore: () => ({}) }));

describe('desktop startup', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    vi.stubEnv('FOUNDRY_BIN', undefined);
    vi.stubEnv('FOUNDRY_FORMULATOR_BIN', undefined);
    Object.defineProperty(process, 'resourcesPath', { configurable: true, value: resources });
    desktop.app.isPackaged = true;
    desktop.app.getAppPath.mockImplementation(() => desktop.app.isPackaged ? resources + '/app.asar' : '/repo/app');
    desktop.app.requestSingleInstanceLock.mockReturnValue(true);
    desktop.app.hasSingleInstanceLock.mockReturnValue(true);
    desktop.files.clear();
    desktop.register.mockImplementation(() => ({
      cli: process.env.FOUNDRY_BIN, formulator: process.env.FOUNDRY_FORMULATOR_BIN, shutdown: vi.fn(),
    }));
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    if (originalResources) Object.defineProperty(process, 'resourcesPath', originalResources);
    else Reflect.deleteProperty(process, 'resourcesPath');
  });

  it.each([true, false])('names both real executables before IPC registration (packaged=%s)', async packaged => {
    desktop.app.isPackaged = packaged;
    const dir = packaged ? resources : '/repo/app/extra';
    const cli = join(dir, 'foundry/foundry');
    const formulator = join(dir, 'formulator/data_formulator');
    desktop.files.add(cli);
    desktop.files.add(formulator);
    await import('../electron/main.js');
    expect(desktop.register).toHaveBeenCalledOnce();
    expect(desktop.register.mock.results[0].value).toMatchObject({ cli, formulator });
    expect(desktop.app.requestSingleInstanceLock).toHaveBeenCalledBefore(desktop.app.whenReady);
    expect(desktop.app.whenReady).toHaveBeenCalledBefore(desktop.app.getPath);
    const { host } = desktop.register.mock.calls[0][1];
    expect(host).toBe(desktop.agent.mock.instances[0]);
    desktop.agent.mock.calls[0][0].onExit();
    expect(desktop.send).toHaveBeenCalledExactlyOnceWith(CHANNELS.harnessExited);
    const focus = desktop.app.on.mock.calls.find(([event]) => event === 'second-instance')![1];
    focus();
    expect(desktop.focus).toHaveBeenCalledOnce();
  });

  it('keeps both explicit operator overrides', async () => {
    vi.stubEnv('FOUNDRY_BIN', '/custom/foundry');
    vi.stubEnv('FOUNDRY_FORMULATOR_BIN', '/custom/formulator');
    await import('../electron/main.js');
    expect(desktop.register.mock.results[0].value).toMatchObject({ cli: '/custom/foundry', formulator: '/custom/formulator' });
  });

  it('permits PATH fallback only in an unstaged development checkout', async () => {
    desktop.app.isPackaged = false;
    await import('../electron/main.js');
    expect(desktop.register.mock.results[0].value).toMatchObject({ cli: undefined, formulator: undefined });
  });

  it('binds missing packaged executables to their intended paths so PATH cannot hide a broken bundle', async () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    try {
      await import('../electron/main.js');
      expect(desktop.register.mock.results[0].value).toMatchObject({
        cli: resources + '/foundry/foundry', formulator: resources + '/formulator/data_formulator',
      });
    } finally {
      error.mockRestore();
    }
  });

  it('quits the losing instance without reading user data or registering IPC, even if ready fires', async () => {
    desktop.app.requestSingleInstanceLock.mockReturnValue(false);
    desktop.app.hasSingleInstanceLock.mockReturnValue(false);
    await import('../electron/main.js');
    expect(desktop.app.quit).toHaveBeenCalledOnce();
    expect(desktop.app.getPath).not.toHaveBeenCalled();
    expect(desktop.register).not.toHaveBeenCalled();
  });
});

describe('desktop packaging', () => {
  it.each(['foundry', 'formulator'])('ships the complete frozen %s tree beside the archive', name => {
    const block = builder.split('  - from: extra/' + name + '\n')[1]?.split(/\n(?:  - from:|\S)/)[0];
    expect(block).toContain('to: ' + name);
    expect(block).toContain("'**/*'");
    expect(block).not.toMatch(/!.*\.(?:ts|map)\b/);
  });

  it('does not stage a second conversation runtime or ship the retired plugin', () => {
    expect(builder).not.toMatch(/(?:from|to):\s*[^\n]*(?:\bdsh\b|harness-client)/);
    expect(scripts).not.toHaveProperty('harness');
    expect(scripts).not.toHaveProperty('harness:check');
  });

  it.each(['package', 'package:signed', 'dist'])('checks frozen executables and the connector before %s', target => {
    const steps = scripts[target].split(/\s*&&\s*/);
    const pack = steps.findIndex((step: string) => step.startsWith('electron-builder '));
    expect(pack).toBeGreaterThan(0);
    expect(steps.slice(0, pack)).toEqual(expect.arrayContaining([
      'npm run foundry:check', 'npm run formulator:check', 'npm run formulator:gate', 'npm run clean:electron', 'npm run build',
    ]));
    expect(steps.indexOf('npm run clean:electron')).toBeLessThan(steps.indexOf('npm run build'));
    expect(scripts[target]).not.toContain('harness');
  });

  it('runs the bundle guard and refuses credential files in the frozen tree', () => {
    expect(builder).toMatch(/^afterPack: scripts\/check-packaged-bundle\.cjs$/m);
    const { checkFrozenBundle } = createRequire(import.meta.url)('../scripts/check-packaged-bundle.cjs');
    const folder = mkdtempSync(join(tmpdir(), 'fa-frozen-'));
    try {
      const files = ['.env', '.env.local', 'SERVICE_API_KEY.txt'];
      for (const file of files) writeFileSync(join(folder, file), '');
      const problems: string[] = [];
      checkFrozenBundle(folder, 'formulator', problems);
      for (const file of files) expect(problems).toContain('credential file: ' + file);
    } finally {
      rmSync(folder, { recursive: true, force: true });
    }
  });
});

describe('the freezing script', () => {
  it('loads financial methods from the bundled kit without scanning the user skill directory', () => {
    const builtins = read('../../foundry/agent_server/builtins.py');
    expect(builtins).toContain('LocalSkillLoader(str(method_root()), scan_subdir=True)');
    expect(builtins).not.toContain('Path.home()');
  });

  it('ships the whole resources tree, not a data collection', () => {
    // PyInstaller's data collector skips `.py` files, and
    // `resources/formulator-plugin` holds nothing else. A bundle built with
    // `--collect-data foundry` comes out missing it, and then every command
    // fails at import -- including ones that never touch Formulator, because
    // `cli.py` resolves that path at module scope.
    // Scoped to the argv the script actually passes: the prose above it names
    // `--collect-data` in order to say why it is not used, and an assertion over
    // the whole file would forbid explaining that.
    const script = read('../scripts/build-foundry.mjs');
    const argv = script.slice(script.indexOf("'--noconfirm'"), script.indexOf('{ stdio:', script.indexOf("'--noconfirm'")));
    expect(argv).toContain("'--add-data'");
    expect(argv).not.toContain("'--collect-data'");
    expect(argv).toContain("'--collect-all'");
    expect(argv).toContain("'duckdb'");
  });

  it('runs the kit\'s own done-gate before calling it built', () => {
    // `probe` drives a whole fixture period through the library. A bundle that
    // imports but cannot read a workbook, open DuckDB or find its own fixtures
    // fails here rather than in front of an operator.
    const script = read('../scripts/build-foundry.mjs');
    expect(script).toContain("'probe'");
    expect(script).toMatch(/execFileSync\(BIN, \['agent-serve', '--var', [^\n]*'--self-test'\]/);
    expect(script).toContain("PATH: '/usr/bin:/bin'");
  });
});

describe('the Formulator freeze', () => {
  it('carries the kit, because a frozen app ignores PYTHONPATH', () => {
    // `DF_PLUGIN_DIR` names a loose `.py` that Data Formulator imports by path.
    // A frozen app can do that and still not satisfy the file's own `foundry`
    // imports from outside itself -- which produces a bundle that serves pages
    // and offers no locked-catalog connector, silently.
    const script = read('../scripts/build-formulator.mjs');
    const argv = script.slice(script.indexOf("'--noconfirm'"), script.indexOf('{ stdio:', script.indexOf("'--noconfirm'")));
    const loader = read('../../foundry/resources/formulator-plugin/locked_catalog_data_loader.py');
    const imports = [...loader.matchAll(/^from (foundry\.\w+) import /gm)].map(match => match[1]);
    expect(imports.length).toBeGreaterThan(0);
    for (const module of imports) expect(argv).toContain("'--hidden-import', '" + module + "'");
    expect(argv).toMatch(/'--exclude-module',\s*'foundry\.agent_server'/);
    expect(argv).toContain('...resourceArgs');
    expect(argv).toContain("'duckdb'");
    expect(argv).toContain("'openpyxl'");
  });

  it('collects what is reached from strings rather than imported', () => {
    // The thirteen data loaders, litellm's provider configs, and tiktoken's
    // encoding plugin. None is visible to static analysis; each fails in its own
    // way and only one of them is loud.
    const script = read('../scripts/build-formulator.mjs');
    const argv = script.slice(script.indexOf("'--noconfirm'"), script.indexOf('{ stdio:', script.indexOf("'--noconfirm'")));
    expect(argv).toContain("'--collect-submodules',\n    'data_formulator'");
    expect(argv).toContain("'litellm'");
    expect(argv).toContain("'tiktoken_ext'");
  });

  it('puts freeze_support before the import, not after', () => {
    // The sandbox spawns worker processes and macOS re-executes this script in
    // the child. An import at module scope runs again there before
    // `freeze_support()` can say "you are the worker", and the app relaunches
    // itself instead of starting one.
    const script = read('../scripts/build-formulator.mjs');
    const shim = script.slice(script.indexOf('const entry ='), script.indexOf("console.log('freezing"));
    expect(shim.indexOf('freeze_support()')).toBeLessThan(shim.indexOf('from data_formulator.app import'));
  });

  it('has a gate that asks the server, not just the port', () => {
    // A bundle without the kit starts, serves, answers a health check and passes
    // the identity gate, and offers no locked-catalog connector at all.
    const gate = read('../scripts/gate-formulator.mjs');
    expect(gate).toContain('/api/data-loaders');
    expect(gate).toContain('locked_catalog');
    expect(gate).toContain("PATH: '/usr/bin:/bin'");
  });
});
