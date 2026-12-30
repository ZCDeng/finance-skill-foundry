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
