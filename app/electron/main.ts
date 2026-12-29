import { app, BrowserWindow, nativeTheme, session, safeStorage } from 'electron';
import { existsSync, mkdirSync, renameSync } from 'node:fs';
import * as path from 'node:path';

import { applyCsp, ownDocument } from './csp.js';
import { FormulatorHost } from './formulator.js';
import { AgentHost } from './agent/host.js';
import { providerStore } from './credentials.js';
import { formulatorBin as packedFormulatorBin, foundryBin as packedFoundryBin, type Layout } from './harness/resources.js';
import { CHANNELS } from './ipc/contract.js';
import { registerIpc } from './ipc/register.js';
import { type Appearance, readAppearance } from './appearance.js';

const isDev = !app.isPackaged;

/**
 * The name this product had before it was called FA Foundry.
 *
 * Electron derives `userData` from the product name, so the rename moved the
 * directory out from under a store that was already there.
 */
const FORMER_PRODUCT = 'Foundry';

/**
 * Carry an existing operator's state across the rename.
 *
 * Two directories and not the whole `userData`: `var` is the store and
 * `harness` is the runtime's home, which is where an operator's provider
 * credentials live. Everything else under there is Chromium's cache, and
 * Chromium writes some of it before this runs -- so moving the parent would
 * either race that or refuse once it existed, and the store would be the thing
 * left behind.
 *
 * Idempotent, and it never overwrites: a destination that already exists is a
 * newer state than the one being carried, and is left alone. A rename that
 * fails leaves the old copy where it is rather than a half-moved one.
 */
function adoptFormerState(): void {
  const dir = app.getPath('userData');
  const former = path.join(path.dirname(dir), FORMER_PRODUCT);
  if (former === dir || !existsSync(former)) return;
  for (const name of ['var', 'harness']) {
    const from = path.join(former, name);
    const to = path.join(dir, name);
    if (!existsSync(from) || existsSync(to)) continue;
    try {
      mkdirSync(dir, { recursive: true });
      renameSync(from, to);
      console.log(`[state] carried ${name} over from ${FORMER_PRODUCT}`);
    } catch (error) {
      console.error(`[state] left ${name} in ${FORMER_PRODUCT}:`, error);
    }
  }
}

/**
 * Where the store is.
 *
 * `FOUNDRY_VAR` is the same variable the harness bundle reads, so one machine
 * runs one store whether the operator came through this window or through a
 * conversation. Absent, the app still opens and every screen shows the refusal
 * the CLI gives, which is more useful than a window that will not start.
 */
function varRoot(): string {
  return process.env.FOUNDRY_VAR ?? path.join(app.getPath('userData'), 'var');
}

/**
 * Tell the kit where the Formulator this app carries is.
 *
 * Set on this process rather than passed per call: `launch-formulator` reads it
 * through the kit's own resolver, and every path that reaches the CLI -- the
 * data screen, a wiring step, a future one -- then agrees about which binary is
 * meant. An operator's own `FOUNDRY_FORMULATOR_BIN` still wins; a build with no
 * staged Formulator sets nothing and the kit falls back to PATH, which is what
 * keeps a checkout working before `npm run formulator` has ever been run.
 *
 * A packaged app never falls back. A bundle missing its own Formulator is a
 * broken build, and on a developer's Mac the PATH fallback would find some other
 * Formulator and hide that; naming the missing path makes the failure say so.
 */
function nameFormulator(here: Layout): void {
  if (process.env.FOUNDRY_FORMULATOR_BIN) return;
  const packed = packedFormulatorBin(here);
  if (here.packaged || existsSync(packed)) process.env.FOUNDRY_FORMULATOR_BIN = packed;
  if (here.packaged && !existsSync(packed)) console.error(`[foundry] this app carries no Formulator at ${packed}`);
}

/**
 * Where this app's own pieces are.
 *
 * `FOUNDRY_DSH_INSTALL` still overrides, for pointing a dev run at a runtime
 * staged somewhere else; without it the staged tree is used, packed or not.
 */
function layout(): Layout {
  return {
    packaged: app.isPackaged,
    appPath: app.getAppPath(),
    resourcesPath: process.resourcesPath,
  };
}

function nameFoundry(here: Layout): void {
  if (process.env.FOUNDRY_BIN) return;
  const packed = packedFoundryBin(here);
  if (here.packaged || existsSync(packed)) process.env.FOUNDRY_BIN = packed;
  if (here.packaged && !existsSync(packed)) console.error(`[foundry] this app carries no foundry at ${packed}`);
}

let mainWindow: BrowserWindow | null = null;
let harness: AgentHost | null = null;
let formulator: FormulatorHost | null = null;
/** Which screen is on top. The renderer is the only source. */
let onTop = '';
let ipc: { shutdown(): void } | null = null;

/** Where the header's appearance switch lands: one file in this app's folder, and the theme every page reads. */
const appearance = {
  folder: () => app.getPath('userData'),
  apply: (value: Appearance) => { nativeTheme.themeSource = value; },
};

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 1080,
    minHeight: 720,
    // Kept empty. The product names itself in its own header; repeating it in
    // the title bar spends the one strip of system chrome on a word already on
    // screen. Electron otherwise mirrors the document title into the window, so
    // the event has to be refused too.
    title: '',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
    },
  });

  mainWindow.on('page-title-updated', (event) => event.preventDefault());
  mainWindow.once('ready-to-show', () => mainWindow?.show());
  // The embedded page is a native view in window coordinates, so it does not
  // follow a resize on its own.
  mainWindow.on('resize', () => {
    const window = mainWindow;
    if (!window) return;
    formulator?.place(window, onTop === 'formulator');
  });

  if (isDev) {
    void mainWindow.loadURL('http://localhost:5273');
  } else {
    void mainWindow.loadFile(path.join(__dirname, '..', 'dist-vite', 'index.html'));
  }
}

/**
 * One instance, because two of them share one profile directory.
 *
 * `installPlugin` rewrites `harness/profiles/web/package.json` on every start,
 * and the harness home is derived from `userData`, which is the same path for
 * every copy of this app. A second launch therefore rewrites that manifest
 * underneath the first one's runtime -- and a reader that catches it mid-write
 * fails to compose the whole plugin tree, which reaches the operator as an
 * unstyled upstream page saying `failed to import loader entry`, naming a
 * bundle that is perfectly fine.
 *
 * The lock is taken before anything is read or written, so the losing process
 * quits without touching the store. The winner is asked to surface itself
 * instead, which is what a second launch was asking for anyway.
 *
 * A different `--user-data-dir` gets its own lock, so a scratch instance still
 * runs beside a real one.
 */
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    const [window] = BrowserWindow.getAllWindows();
    if (!window) return;
    if (window.isMinimized()) window.restore();
    window.focus();
  });
}

void app.whenReady().then(() => {
  // The losing process is on its way out; `whenReady` still fires for it.
  if (!app.hasSingleInstanceLock()) return;
  // Every page in the window follows one appearance: the system's unless the
  // manager picked light or dark in the header (appearance.ts).
  nativeTheme.themeSource = readAppearance(app.getPath('userData'));
  // A packed app takes its Dock icon from the bundle. A dev run is Electron's
  // own binary, so it is told which one to show.
  if (isDev) app.dock?.setIcon(path.join(__dirname, '..', 'resources', 'icon.png'));
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    // Only this app's own documents. The harness page and Formulator are served
    // by child processes over loopback and carry their own headers; rewriting
    // theirs left both with `default-src 'none'` and neither could boot.
    if (!ownDocument(details.url, isDev)) return callback({});
    callback({ responseHeaders: applyCsp(details.responseHeaders ?? {}, isDev) });
  });
  adoptFormerState();
  const here = layout();
  nameFoundry(here);
  nameFormulator(here);
  const userData = app.getPath('userData');
  const host = new AgentHost({
    varRoot: varRoot(), userData, providers: providerStore(userData, safeStorage),
    publish: (id, event) => mainWindow?.webContents.send(CHANNELS.agentEvent, id, event),
    onExit: () => mainWindow?.webContents.send(CHANNELS.harnessExited),
  });
  harness = host;
  formulator = new FormulatorHost();
  ipc = registerIpc({varRoot: varRoot()}, {
    host, formulator, wiring: () => ({state: 'ready'}),
    window: () => mainWindow, remember: screen => { onTop = screen; },
    userData: () => userData,
  }, appearance);
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

/**
 * Put down what this process started.
 *
 * The harness is a child and dies with a kill. Formulator does not: it is
 * spawned in its own session so a CLI killed mid-startup cannot orphan it, which
 * also means it outlives this app unless it is stopped. A survivor holds the
 * window's lease and the port, and the next launch refuses on the pre-flight --
 * so the operator's next period is broken by the last one's exit.
 */
async function shutDown(): Promise<void> {
  harness?.stop();
  const window = mainWindow;
  ipc?.shutdown();
  if (formulator?.running() && window) {
    try {
      await formulator.stop({ varRoot: varRoot() }, window);
    } catch {
      // Already gone, or the kit would not kill what it could not confirm. Its
      // own refusal has been shown; there is nothing further to do on the way out.
    }
  }
}

app.on('window-all-closed', () => {
  void shutDown().then(() => {
    if (process.platform !== 'darwin') app.quit();
  });
});

app.on('before-quit', () => {
  void shutDown();
});
