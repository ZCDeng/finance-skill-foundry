import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { expect, it } from 'vitest';

it('keeps the browser source independent of the desktop application', () => {
  const offenders = readdirSync('src', { recursive: true, encoding: 'utf8' })
    .filter((file) => /\.(?:[cm]?[jt]sx?|css)$/.test(file))
    .filter((file) => /\belectron\/|['"]electron['"]/.test(readFileSync(join('src', file), 'utf8')));
  expect(offenders).toEqual([]);
});
