// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { WebApp } from '../src/web/WebApp.js';

vi.mock('../src/lib/webBridge.js',async importOriginal=>({
  ...await importOriginal<typeof import('../src/lib/webBridge.js')>(),
  webSession:async()=>({user:{id:'m',role:'manager'},workspaceId:'west',csrfToken:'test'}),
}));

afterEach(()=>{cleanup();vi.unstubAllGlobals();history.replaceState({},'','/');});

it('财务概览可从所选运行打开和关闭 CSV 单行来源，未返回原件时不冒充工作簿',async()=>{
  const sourceLocatorOpen=vi.fn().mockResolvedValue({ok:true,value:{status:'ok',viewer:'snapshot',
    locator:{source_row:7,kind:'csv',dataset_id:'actual'},snapshot:{name:'实际数据.csv',row:{项目:'物业费',金额:'123.45'}}}});
  vi.stubGlobal('foundry',{tasks:async()=>({ok:true,value:[{id:'month',title:'月度账套',period:'2026-08'}]}),sourceLocatorOpen});
  vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:vi.fn(),removeEventListener:vi.fn()}));
  const data:Record<string,unknown>={
    '/api/period-results':{windows:[{id:'a',period:'2026-08',version:1,task_id:'month',close_status:'external_closed'}],tasks:[]},
    '/api/period-results/a/basis':{status:'confirmed',items:{},fields:{}},
    '/api/period-results/a/publications':{publications:[]},
    '/api/period-results/a/view':{dashboard:null,state:{analyses:[{id:'pnl',operation:'metric'}],runs:[
      {id:'r',analysis_id:'pnl',execution_status:'succeeded',result:{rows:[{revenue:'123.45',scenario:'actual'}]}}]}},
  };
  vi.stubGlobal('fetch',vi.fn(async (url:string)=>({ok:true,json:async()=>data[url]})));
  history.replaceState({},'','/w/west/p/2026-08/fin?version=1');
  render(<WebApp/>);
  fireEvent.click(await screen.findByText('123.45',{}, {timeout:8000}));
  expect(sourceLocatorOpen).toHaveBeenCalledWith('month',{run_id:'r',row:0,column:'revenue'});
  const source=within(await screen.findByRole('complementary',{name:'数字来源'},{timeout:8000}));
  expect(source.getByText('物业费')).toBeTruthy();
  expect(source.getByText(/实际数据.csv.*7/)).toBeTruthy();
  fireEvent.click(source.getByRole('button',{name:'关闭来源'}));
  expect(screen.queryByText('物业费')).toBeNull();
},20000);

it('模型不可用时保留问题和期间引用供重试，仍可手工打开原始行列',async()=>{
  const sourceLocatorOpen=vi.fn().mockResolvedValue({ok:true,value:{viewer:'snapshot',status:'ok',locator:{source_row:3},
    snapshot:{name:'利润.csv',row:{核对:'原始利润'}}}});
  const agentContext=vi.fn().mockResolvedValue({ok:true,value:{
    periodResultId:'v2',scene:'variance',labels:['利润'],warnings:[],fingerprint:'receipt',
  }});
  const harnessOpen=vi.fn().mockResolvedValue({ok:false,message:'尚未配置可用模型'});
  const agentSend=vi.fn();
  vi.stubGlobal('foundry',{tasks:async()=>({ok:true,value:[{id:'month',title:'月度账套',period:'2026-08'}]}),
    sourceLocatorOpen,agentContext,harnessOpen,agentSend});
  vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:vi.fn(),removeEventListener:vi.fn()}));
  const data:Record<string,unknown>={
    '/api/period-results':{windows:[{id:'v2',period:'2026-08',version:2,task_id:'month',close_status:'external_closed'}],tasks:[]},
    '/api/period-results/v2/basis':{status:'confirmed',items:{},fields:{}},
    '/api/period-results/v2/publications':{publications:[]},
    '/api/period-results/v2/view':{dashboard:null,state:{analyses:[{id:'pnl',operation:'metric'}],runs:[
      {id:'r',analysis_id:'pnl',execution_status:'succeeded',result:{rows:[{profit:'45.00',scenario:'actual'}]}}]}},
  };
  vi.stubGlobal('fetch',vi.fn(async (url:string)=>({ok:true,json:async()=>data[url]})));
  history.replaceState({},'','/w/west/p/2026-08/fin?version=2');
  render(<WebApp/>);
  fireEvent.click(await screen.findByText('核对利润',{}, {timeout:8000}));
  await screen.findByText('尚未配置可用模型');
  const context={periodResultId:'v2',scene:'variance',refs:[{kind:'run',runId:'r',row:0,column:'profit'}]};
  expect(agentContext).toHaveBeenCalledWith('month',context);
  expect(harnessOpen.mock.calls[0][2]).toMatchObject({verbatim:expect.stringContaining('闭合'),context:{...context,fingerprint:'receipt'}});
  expect((screen.getByLabelText('未转交的问题') as HTMLTextAreaElement).value).toContain('闭合');
  fireEvent.click(screen.getByText('重新接收为草稿'));
  await screen.findByText('尚未配置可用模型');
  expect(agentContext).toHaveBeenCalledTimes(2);
  expect(agentContext).toHaveBeenLastCalledWith('month',context);
  expect(harnessOpen.mock.calls[1][2].submit).toBe(false);
  fireEvent.click(screen.getByText('45.00'));
  expect(sourceLocatorOpen).toHaveBeenCalledWith('month',{run_id:'r',row:0,column:'profit'});
  expect(await screen.findByText('原始利润')).toBeTruthy();
  expect(agentSend).not.toHaveBeenCalled();
},20000);
