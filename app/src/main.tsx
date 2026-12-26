import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { MotionConfig } from 'motion/react';

import { App } from './App.js';
import { PreferencesProvider } from './components/Preferences.js';
import { DirectionProvider } from './components/boardui/foundations/direction.js';
import { ThemeBridge } from './components/boardui/theme/theme-bridge.js';

const host = document.getElementById('root');
if (!host) throw new Error('no #root to mount into');
createRoot(host).render(
  <StrictMode>
    <DirectionProvider locale="zh-CN">
      <MotionConfig reducedMotion="user">
        <ThemeBridge />
        <PreferencesProvider>
          <App />
        </PreferencesProvider>
      </MotionConfig>
    </DirectionProvider>
  </StrictMode>,
);
