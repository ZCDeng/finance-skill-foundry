// @vitest-environment jsdom
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { installWebBridge, type Bridge } from '../src/bridge.js';
import { WebApp } from '../src/web/WebApp.js';
import type { Periods, PeriodView } from '../src/web/api.js';

afterEach(()=>{ cleanup(); vi.unstubAllGlobals(); });

it('keeps listening while operations wait for approval and only then reads the monthly view', async()=>{
  const task={id:'month',kind:'monthly',period:'2026-08',title:'八月',lifecycle_status:'active'};
  const period={id:'aug',task_id:task.id,period:task.period,version:1,close_status:'external_closed'};
  const root='/api/period-results/aug/';
  const responses:Record<string,unknown>={
    '/api/session':{user:{role:'viewer',id:'reader'},workspaceId:'north',csrfToken:'test'},
    '/api/period-results':{windows:[period],tasks:[task]},
    [root+'basis']:{status:'proposed',pending:['revenue'],fields:{},items:{}},
    [root+'publications']:{publications:[]},
    [root+'view']:{state:{datasets:[],runs:[],drafts:[],analyses:[]},dashboard:null,reports:[]},
  };
  const requests:string[]=[];
  vi.stubGlobal('fetch',async(path:string)=>{
    requests.push(path);
    return new Response(JSON.stringify(responses[path] ?? {}),{status:path in responses?200:404});
  });
  let stream:EventSource|undefined;
  vi.stubGlobal('EventSource',class {
    constructor(public url:string){stream=this as unknown as EventSource;}
    close(){stream=undefined;}
  });
  vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:vi.fn(),removeEventListener:vi.fn()}));
  installWebBridge({tasks:async()=>({ok:true,value:[task]})} as unknown as Bridge);
  history.replaceState(null,'','/w/north/p/2026-08/ops?version=1');
  render(<WebApp/>);
  await screen.findByText('等待财务基数');
  expect(requests).not.toContain(root+'view');
  expect(stream?.url).toBe('/api/tasks/month/events');
  responses[root+'basis']={status:'confirmed',pending:[],fields:{},items:{}};
  act(()=>stream?.onmessage?.(new MessageEvent('message',{data:'{"event":"refresh"}'})));
  await waitFor(()=>expect(requests).toContain(root+'view'));
  expect(screen.queryByText('等待财务基数')).toBeNull();
});

it('reads only the selected published window through repeated version changes and rejects a mismatched report link',async()=>{
  const python=resolve('../.venv/bin/python');
  const actual=JSON.parse(execFileSync(existsSync(python)?python:'python3',['app/tests/fixtures/period-windows.py'],{
    cwd:resolve('..'),env:{...process.env,PYTHONPATH:'.'},encoding:'utf8',
  })) as Record<string,unknown>;
  const [second,first]=(actual['/api/period-results'] as Periods).windows;
  const report=(actual['/api/period-results/'+first.id+'/view'] as PeriodView).reports[0];
  const requested:string[]=[];
  let stream:EventSource;
  vi.stubGlobal('EventSource',class {
    constructor(){stream=this as unknown as EventSource;}
    close(){}
  });
  vi.stubGlobal('fetch',async(path:string)=>{
    requested.push(path);
    return new Response(JSON.stringify(actual[path] ?? {}),{status:path in actual?200:404});
  });
  vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:vi.fn(),removeEventListener:vi.fn()}));
  const forbidden = vi.fn(async()=>({ok:false,message:'unscoped task read'}));
  installWebBridge({tasks:async()=>({ok:true,value:actual['/api/tasks']}),analysisState:forbidden,
    financeCall:forbidden,billingCall:forbidden,overview:forbidden} as unknown as Bridge);
  history.replaceState(null,'','/w/north/home?period=2026-08&version=1');
  const {container}=render(<WebApp/>);
  async function home(profit:number, label:string, excluded:string) {
    await waitFor(()=>{
      const brief=container.querySelector('.analysis-brief__lines');
      expect(brief?.textContent).toContain(label);
      expect(brief?.textContent).toContain(String(profit));
      expect(container.textContent).not.toContain(excluded);
    });
  }
  await home(29,'营业利润初稿','调整后');
  const url='/api/period-results/'+first.id+'/view';
  const refresh=url+'?board_only=true';
  actual[refresh]={dashboard:(actual[url] as PeriodView).dashboard};
  async function boardChanged() {
    await act(async()=>stream.onmessage?.(new MessageEvent('message',{data:JSON.stringify({event:'board'})})));
  }
  const since=requested.length;
  await boardChanged();
  expect(requested.slice(since)).toEqual([refresh]);
  actual[refresh]={dashboard:null};
  await boardChanged();
  expect(requested.slice(since)).toEqual([refresh,refresh,url]);
  const select=(id:string)=>fireEvent.change(screen.getByLabelText('期间与版本'),{target:{value:id}});
  select(second.id);
  await home(109,'营业利润调整后','初稿');
  select(first.id);
  await home(29,'营业利润初稿','调整后');
  function open(path:string) {
    history.pushState(null,'',path);
    fireEvent(window,new PopStateEvent('popstate'));
  }
  open('/w/north/p/2026-08/reports?version=1');
  await waitFor(()=>expect(container.querySelector('main')?.textContent).toContain('营业利润初稿'));
  expect(container.textContent).not.toContain('调整后');
  select(second.id);
  await waitFor(()=>expect(container.querySelector('main')?.textContent).toContain('营业利润调整后'));
  expect(container.textContent).not.toContain('初稿');
  open('/w/north/p/2026-08/reports/drafts?version=2&report='+report.id);
  await screen.findByText(/所选期间版本没有这份已签发文稿/);
  expect(requested.some(url=>url.endsWith('/published'))).toBe(false);
  open('/w/north/p/2026-08/reports/drafts?version=1&report='+report.id);
  await waitFor(()=>expect(container.textContent).toContain('签发内容 营业利润初稿'));
  expect(container.textContent).not.toContain('调整后');
  expect(forbidden).not.toHaveBeenCalled();
},30000);
