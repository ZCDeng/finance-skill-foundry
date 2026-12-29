import { type BrowserWindow, type Rectangle, WebContentsView } from 'electron';

// The native surface sits below .fnd-head and .fnd-taskbar in components.css.
const HEADER_HEIGHT = 56;
const TASK_BAR_HEIGHT = 44;
const HIDDEN: Rectangle = { x: 0, y: 0, width: 0, height: 0 };

function bounds(window: BrowserWindow): Rectangle {
  const [width, height] = window.getContentSize();
  const top = HEADER_HEIGHT + TASK_BAR_HEIGHT;
  if (width <= 0 || height <= top) return HIDDEN;
  return { x: 0, y: top, width, height: height - top };
}

/** The leased Formulator reader is the only native child of the desktop window. */
export class Pane {
  private view: WebContentsView | null = null;
  private origin: string | null = null;

  async attach(window: BrowserWindow, url: string): Promise<void> {
    // launch-formulator returns a bare HTTP origin on its own loopback port.
    if (!/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(url)) {
      throw new Error('无效的 Formulator 服务地址。');
    }
    const { origin } = new URL(url);
    if (this.view && this.origin === origin) return;
    if (!this.view) {
      const view = new WebContentsView({
        webPreferences: { nodeIntegration: false, contextIsolation: true, sandbox: true },
      });
      view.setVisible(false);
      view.setBounds(HIDDEN);
      view.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
      const guard = (event: { url: string; preventDefault(): void }) => {
        const pinned = this.origin;
        if (!pinned || (event.url !== pinned && !event.url.startsWith(pinned + '/'))) event.preventDefault();
      };
      view.webContents.on('will-navigate', guard);
      view.webContents.on('will-redirect', guard);
      window.contentView.addChildView(view);
      this.view = view;
    }

    const view = this.view;
    this.origin = origin;
    try {
      await view.webContents.loadURL(origin);
    } catch (error) {
      if (this.view === view && this.origin === origin) this.detach(window);
      throw error;
    }
  }

  place(window: BrowserWindow, visible: boolean): void {
    const view = this.view;
    if (!view) return;
    const rect = visible ? bounds(window) : HIDDEN;
    // A zero-sized native view can retain its painted macOS layer and keyboard focus.
    const drawn = rect.width > 0 && rect.height > 0;
    if (!drawn) {
      if (view.webContents.isFocused()) window.webContents.focus();
      view.setVisible(false);
    }
    view.setBounds(rect);
    if (drawn) view.setVisible(true);
  }

  detach(window: BrowserWindow): void {
    const view = this.view;
    if (!view) return;
    this.view = null;
    this.origin = null;
    window.contentView.removeChildView(view);
    if (!view.webContents.isDestroyed()) view.webContents.close();
  }
}
