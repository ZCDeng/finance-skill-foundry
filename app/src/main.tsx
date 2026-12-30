import { installWebBridge } from './bridge.js';
import { createWebBridge } from './lib/webBridge.js';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { MotionConfig } from 'motion/react';

import { App } from './App.js';
import { DirectionProvider } from './components/boardui/foundations/direction.js';
import { ThemeBridge } from './components/boardui/theme/theme-bridge.js';

installWebBridge(createWebBridge());

const host = document.getElementById('root');
if (!host) throw new Error('no #root to mount into');
createRoot(host).render(
  <StrictMode>
    <DirectionProvider locale="zh-CN">
      <MotionConfig reducedMotion="user">
        <ThemeBridge />
        <App />
      </MotionConfig>
    </DirectionProvider>
  </StrictMode>,
);
