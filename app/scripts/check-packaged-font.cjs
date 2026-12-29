#!/usr/bin/env node
// Validate the final .app resource tree, after electron-builder copied filters.
// Also usable as electron-builder's afterPack hook; no runtime is started.
const {createHash} = require('node:crypto');
const {lstatSync, readFileSync} = require('node:fs');
const {join, resolve} = require('node:path');
const {license, output} = require('../src/assets/fonts/noto-sans-sc/manifest.json');
const reportFont = require('../src/assets/fonts/noto-sans-sc/report-font.json');
const figureFont = require('../src/assets/fonts/ibm-plex-mono/manifest.json');

function checkBundled(path, bytes, sha256, label) {
  let stat;
  try { stat = lstatSync(path); }
  catch (error) { throw new Error(`Packaged ${label} missing: ${path}`, {cause:error}); }
  if (!stat.isFile()) throw new Error(`Packaged ${label} must be a regular bundled file: ${path}`);
  const digest = createHash('sha256').update(readFileSync(path)).digest('hex');
  if (stat.size !== bytes || digest !== sha256) {
    throw new Error(`Packaged ${label} differs from the publisher's file: ${path}`);
  }
}

function checkPackagedFont(appPath) {
  const fonts = join(resolve(appPath), 'Contents/Resources/fonts');
  const fontPath = join(fonts, output.file);
  checkBundled(fontPath, output.bytes, output.sha256, 'HTML/PDF font');
  const reportFontPath = join(fonts, reportFont.file);
  checkBundled(reportFontPath, reportFont.bytes, reportFont.sha256, 'report font');
  checkBundled(join(fonts, 'OFL.txt'), readFileSync(join(__dirname, '../src/assets/fonts/noto-sans-sc/OFL.txt')).length, license.sha256, 'report font license');
  // IBM Plex Mono for report exports: the three WOFF2 faces HTML and PDF embed, and the TrueType face Word embeds.
  const figureFolder = join(fonts, 'ibm-plex-mono');
  for (const face of [...figureFont.faces, figureFont.word]) checkBundled(join(figureFolder, face.file), face.bytes, face.sha256, 'figure font');
  checkBundled(join(figureFolder, figureFont.license.file), readFileSync(join(__dirname, '../src/assets/fonts/ibm-plex-mono', figureFont.license.file)).length, figureFont.license.sha256, 'figure font license');
  return {
    status: 'passed', appPath: resolve(appPath), fontPath, bytes: output.bytes, sha256: output.sha256,
    reportFontPath, reportFontSha256: reportFont.sha256, figureFonts: figureFont.faces.length + 1,
  };
}

async function afterPack(context) {
  if (context.electronPlatformName !== 'darwin') return;
  const result = checkPackagedFont(join(context.appOutDir, context.packager.appInfo.productFilename + '.app'));
  console.log(JSON.stringify({check:'packaged_report_fonts', ...result}));
}
module.exports = afterPack;
module.exports.checkPackagedFont = checkPackagedFont;

if (require.main === module) {
  try {
    if (process.argv.length !== 3) throw new Error('Usage: node app/scripts/check-packaged-font.cjs /absolute/path/FA\u00a0Foundry.app');
    console.log(JSON.stringify(checkPackagedFont(process.argv[2])));
  } catch (error) {
    console.error(JSON.stringify({status:'failed', error:error.message}));
    process.exitCode = 1;
  }
}
