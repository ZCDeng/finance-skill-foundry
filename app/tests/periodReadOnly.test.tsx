// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { PageContent } from '../src/web/Pages.js';
import { pages, type PageId } from '../src/web/menu.js';
import type { Workspace } from '../src/web/api.js';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

function old(id:PageId) {
  const period={id:'v1',version:1,period:'2026-08',task_id:'monthly'};
  return {period,periods:{windows:[{...period,id:'v2',version:2},period],tasks:[]},readOnly:true,go:vi.fn(),
    task:{id:'monthly',period:'2026-08'},session:{user:{role:'manager'}},page:pages.find(p=>p.id===id),
    basis:{status:'confirmed'},api:{},state:{runs:[],analyses:[],drafts:[],datasets:[]},board:null} as unknown as Workspace;
}

it('历史版收费明细和收缴只读版本接口，不加载任务当前口径、不提供写入口',async()=>{
  const fetch=vi.fn(async(_url:string)=>new Response(JSON.stringify({
    details:[{id:'archived',name:'八月原始账单',row_count:9}],runs:[],caliber:null,
  })));
  vi.stubGlobal('fetch',fetch);
  for(const page of ['data/details','ops/collection'] as const) {
    const {unmount}=render(<PageContent w={old(page)}/>);
    expect(await screen.findByText(/八月原始账单/)).toBeTruthy();
    expect(screen.queryByRole('button',{name:/导入|确认|计算|添加资料/})).toBeNull();
    unmount();
  }
  expect(fetch.mock.calls.map(c=>c[0])).toEqual(['/api/period-results/v1/billing','/api/period-results/v1/billing']);
});

it('历史版不挂载没有历史记录的导入、处理和配置页面',()=>{
  const fetch=vi.fn();
  vi.stubGlobal('fetch',fetch);
  for(const page of ['data/prepare','data/issues','data/background','close/roll','close/legacy','fin/scope'] as const){
    const {unmount}=render(<PageContent w={old(page)}/>);
    expect(screen.getByText(/此功能仅在当前版本可用/)).toBeTruthy();
    unmount();
  }
  expect(fetch).not.toHaveBeenCalled();
});

it('旧版草稿仅供获授权的桌面成员只读查看，公开链接不回退草稿',()=>{
  const w=old('reports/drafts');
  w.reports=[];
  w.state!.drafts=[{id:'draft-a',title:'原始稿',body:'保留的草稿内容',publication_status:'draft'}] as NonNullable<Workspace['state']>['drafts'];
  const {rerender}=render(<PageContent w={w}/>);
  expect(screen.getByText('保留的草稿内容')).toBeTruthy();
  expect(screen.queryByRole('button',{name:/保存|签发/})).toBeNull();
  rerender(<PageContent w={{...w,mobile:true}}/>);
  expect(screen.queryByText('保留的草稿内容')).toBeNull();
  rerender(<PageContent w={{...w,session:{...w.session,user:{id:'other',role:'viewer'}}}}/>);
  expect(screen.queryByText('保留的草稿内容')).toBeNull();
});
