import {copyFileSync, mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {afterEach, describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const {checkPackagedFont} = require('../scripts/check-packaged-font.cjs');
const source = fileURLToPath(new URL('../src/assets/fonts/noto-sans-sc/NotoSansSC-variable.woff2', import.meta.url));
const license = fileURLToPath(new URL('../src/assets/fonts/noto-sans-sc/OFL.txt', import.meta.url));
const reportSource = fileURLToPath(new URL('../src/assets/fonts/noto-sans-sc/NotoSansSC-report.ttf', import.meta.url));
const figureSource = fileURLToPath(new URL('../src/assets/fonts/ibm-plex-mono/', import.meta.url));
const FIGURE_FILES = ['IBMPlexMono-Regular.woff2', 'IBMPlexMono-SemiBold.woff2', 'IBMPlexMono-Bold.woff2', 'IBMPlexMono-Regular.ttf', 'OFL.txt'];
const dirs: string[] = [];
function fixture() {
  const base = mkdtempSync(join(tmpdir(), 'foundry-packed-font-'));
  dirs.push(base);
  const app = join(base, 'FA Foundry.app');
  const reportFolder = join(app, 'Contents/Resources/fonts');
  mkdirSync(reportFolder, {recursive:true});
  const font = join(reportFolder, 'NotoSansSC-variable.woff2');
  copyFileSync(source, font);
  copyFileSync(license, join(reportFolder, 'OFL.txt'));
  copyFileSync(reportSource, join(reportFolder, 'NotoSansSC-report.ttf'));
  const figureFolder = join(reportFolder, 'ibm-plex-mono');
  mkdirSync(figureFolder, {recursive:true});
  for (const name of FIGURE_FILES) copyFileSync(join(figureSource, name), join(figureFolder, name));
  return {app, font, reportFont:join(reportFolder, 'NotoSansSC-report.ttf'), figureFolder};
}
afterEach(() => { for (const dir of dirs.splice(0)) rmSync(dir, {recursive:true, force:true}); });

describe('packaged report fonts', () => {
  it('checks the approved report fonts and all four figure faces', () => {
    const {app} = fixture();
    expect(checkPackagedFont(app)).toMatchObject({
      status: 'passed', bytes: 8490924, figureFonts: 4,
      sha256: '97a715fad95d3cacf4838b1ffedb123d2f1bf0f6bbd726c73e147dcaf317869f',
      reportFontSha256: '6be463a594186ebe9484b210103e52d34a23e6c2b0cf4830641353c069b99d0a',
    });
  });

  it('requires a regular offline HTML/PDF font beside the Word font', () => {
    const {app, font} = fixture();
    writeFileSync(font, 'wOF2');
    expect(() => checkPackagedFont(app)).toThrow('HTML/PDF font differs');
    rmSync(font);
    expect(() => checkPackagedFont(app)).toThrow('HTML/PDF font missing');
    symlinkSync(source, font);
    expect(() => checkPackagedFont(app)).toThrow('regular bundled file');
  });

  it('refuses a missing or modified IBM Plex Mono export face', () => {
    const {app, figureFolder} = fixture();
    writeFileSync(join(figureFolder, 'IBMPlexMono-Regular.ttf'), 'invalid');
    expect(() => checkPackagedFont(app)).toThrow("differs from the publisher's file");
    rmSync(join(figureFolder, 'IBMPlexMono-Bold.woff2'));
    copyFileSync(join(figureSource, 'IBMPlexMono-Regular.ttf'), join(figureFolder, 'IBMPlexMono-Regular.ttf'));
    expect(() => checkPackagedFont(app)).toThrow('Packaged figure font missing');
  });

  it('refuses a removed or altered font license', () => {
    const {app, figureFolder} = fixture();
    rmSync(join(figureFolder, 'OFL.txt'));
    expect(() => checkPackagedFont(app)).toThrow('figure font license missing');
    writeFileSync(join(figureFolder, '..', 'OFL.txt'), 'invalid');
    expect(() => checkPackagedFont(app)).toThrow('report font license differs');
  });

  it('refuses truncated, missing or external Word embedding fonts', () => {
    const {app, reportFont} = fixture();
    writeFileSync(reportFont, 'invalid');
    expect(() => checkPackagedFont(app)).toThrow('report font differs');
    rmSync(reportFont);
    expect(() => checkPackagedFont(app)).toThrow('Packaged report font missing');
    symlinkSync(reportSource, reportFont);
    expect(() => checkPackagedFont(app)).toThrow('regular bundled file');
  });
});
