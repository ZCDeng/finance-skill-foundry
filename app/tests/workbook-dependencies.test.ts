import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect,it } from 'vitest';

it('只使用开源 Univer，不引入 Pro 或旧版查看器服务',()=>{
  const lock=JSON.parse(readFileSync(resolve(process.cwd(),'package-lock.json'),'utf8'));
  const paths=Object.keys(lock.packages);
  expect(paths).toContain('node_modules/@univerjs/sheets');
  expect(paths.filter(p=>/(?:^|\/)node_modules\/(?:@univerjs-pro\/|dsh-univer-)/.test(p))).toEqual([]);
});
