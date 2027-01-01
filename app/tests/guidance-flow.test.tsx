// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, expect, it, vi} from 'vitest';
import {pages} from '../src/web/menu.js';
import type { Workspace } from '../src/web/api.js';
import {useGuidance} from '../src/web/guidance/contract.js';
import {GuidedWorkspace,GuideProgress} from '../src/web/guidance/Flow.js';
import {findPlans,view,single,validate} from '../src/web/guidance/plans.js';
import registry from '../../foundry/resources/guided_pages.json';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

const w={page:pages.find(p=>p.id==='fin/basis'),task:{id:'t'},period:{id:'window',period:'2026-08',version:2},
  session:{workspaceId:'w',user:{id:'m',role:'manager'}},basis:{status:'confirmed'},go:vi.fn()} as unknown as Workspace;

function Body() {
  const guide=useGuidance();
  return <><GuideProgress/><button onClick={()=>guide!.start(single(view('fin/basis')))}>开始</button>
    <main data-guide-page="fin/basis"><h2>实际内容</h2></main></>;
}

it('keeps the registry on real pages and never parses an arbitrary destination or cross-period chain',async()=>{
  for(const name of Object.values(registry).flat()) expect(pages.some(p=>p.id===name)).toBe(true);
  expect(()=>validate(w,{page:'admin/models',kind:'page',label:'错误'})).toThrow();
  expect(()=>validate({...w,readOnly:true},view('reports'))).toThrow();
  expect(()=>validate({...w,basis:undefined},view('ops/gap'))).toThrow();
  expect(await findPlans(w,'https://example.invalid/')).toEqual([]);
  await expect(findPlans(w,'请帮我自动发送并签发')).rejects.toThrow(/本人/);
  await expect(findPlans(w,'打开2026年9月回款健康')).rejects.toThrow(/切换/);
  const [plan]=await findPlans(w,'先打开8月财务基数，然后查看应收账龄，再打开看板');
  expect(plan.steps.map(s=>s.page)).toEqual(['fin/basis','ops/aging','reports']);
});

it('a server rejection after a visible destination never counts as completion',async()=>{
  const proof={kind:'page',page:'fin/basis',proof:'signed'};
  const fetch=vi.fn().mockResolvedValueOnce(Response.json(proof))
    .mockResolvedValueOnce(Response.json({detail:'版本已更新'},{status:409}));
  vi.stubGlobal('fetch',fetch);
  render(<GuidedWorkspace w={w} close={vi.fn()} launch={vi.fn()}><Body/></GuidedWorkspace>);
  fireEvent.click(screen.getByText('开始'));
  expect((await screen.findByRole('alert')).textContent).toContain('版本已更新');
  expect(screen.queryByText('完成引导')).toBeNull();
  expect(document.querySelector('.wa-guided-focus')).toBeNull();
});

it('drops a pending navigation when the active period changes',async()=>{
  let finish!:(response:Response)=>void;
  const go=vi.fn();
  vi.stubGlobal('fetch',vi.fn(()=>new Promise<Response>(resolve=>{finish=resolve;})));
  const renderStep=(id:string)=><GuidedWorkspace w={{...w,go,period:{...w.period!,id}}} close={vi.fn()} launch={vi.fn()}><Body/></GuidedWorkspace>;
  const ui=render(renderStep('a'));
  fireEvent.click(screen.getByText('开始'));
  ui.rerender(renderStep('b'));
  finish(Response.json({kind:'page',page:'fin/basis',proof:'signed'}));
  await waitFor(()=>expect(screen.queryByLabelText('操作引导')).toBeNull());
  expect(go).not.toHaveBeenCalled();
});
