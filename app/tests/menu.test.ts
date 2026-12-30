import { describe,expect,it } from 'vitest';
import inventory from '../../tests/fixtures/tool_inventory_40e357c.json';
import { assistantOnly, menuPath, pages, parsePath, primaryMenu } from '../src/web/menu.js';
import { matchesPage, progressFor, themeOf, topVariances } from '../src/web/analysis.js';
import type { AnalysisRevision, AnalysisRun, AnalysisState } from '../src/bridge.js';

describe('Web 工作空间',()=>{
  it('覆盖清单中每个经理命令、助手工具和快捷命令',()=>{
    const tools=new Set(pages.flatMap(p=>p.tools));
    expect(inventory.rosters.manager_only_commands.filter(name=>!tools.has(name))).toEqual([]);
    expect(Object.values(inventory.tools).flat().filter(name=>!tools.has(name) && !assistantOnly.includes(name) && !name.endsWith('-formulator'))).toEqual([]);
    expect(pages.flatMap(p=>p.shortcuts).sort()).toEqual([...inventory.shortcuts.ids].sort());
    expect(pages.filter(p=>p.section==='close')).toHaveLength(8);
  });
  it('每个页面路径和版本往返一致，拒绝畸形路径',()=>{
    expect(new Set(pages.map(p=>p.path)).size).toBe(pages.length);
    for(const page of pages) {
      const url=new URL(menuPath(page.id,{ws:'华东',period:'2026-08',version:'2',topic:'利润'}),'https://test/');
      expect(parsePath(url)).toMatchObject({page:{id:page.id},period:'2026-08',version:'2'});
    }
    expect(parsePath(new URL('https://test/w/%xx/home'))).toBeNull();
    expect(parsePath(new URL('https://test/?certified_source=a&period=2026-08&version=2'))?.page.id).toBe('me/subscriptions');
  });
  it('三套候选菜单均可达，查看者只有四个业务入口',()=>{
    expect(primaryMenu('C','manager').slice(0,-2)).toEqual(['home','fin','ops','topics','reports','data','close','library','admin']);
    expect(primaryMenu('B','manager')).not.toContain('topics');
    expect(primaryMenu('A','manager')).not.toContain('fin');
    expect(primaryMenu('C','analyst')).not.toContain('admin');
    expect(primaryMenu('C','viewer').slice(0,-2)).toEqual(['home','fin','ops','reports']);
  });
  it('固定场景不串到财务分析，自定义分析读取显式主题',()=>{
    for(const kind of ['cash_13_weeks','receivables_aging','driver_model','linked_statements','collection_health','contract_to_cash']){
      const a={engine:'finance',operation:'scenario',finance_spec:{kind}} as unknown as AnalysisRevision;
      expect(themeOf(a)).toBe('operations');
      for(const page of pages.filter(p=>p.section==='fin')) expect(matchesPage(page.id,a)).toBe(false);
    }
    expect(matchesPage('ops/custom',{theme:'operations',engine:'sql'} as unknown as AnalysisRevision)).toBe(true);
  });
  it('进度只依据成功运行、确认和发布记录',()=>{
    const state={analyses:[{id:'a',operation:'metric',finance_spec:{kind:'management_pnl'}},{id:'b',operation:'variance'}],
      runs:['a','b'].map(analysis_id=>({analysis_id,execution_status:'succeeded'})),drafts:[{publication_status:'draft'}]} as AnalysisState;
    expect(progressFor(state,[],true,false,true).map(s=>s.done)).toEqual([true,false,false,false]);
    expect(progressFor(state,[],true,true,true).map(s=>s.done)).toEqual([true,true,true,false]);
    state.runs[0].execution_status='failed';
    expect(progressFor(state,[],true,true,false)[1].done).toBe(false);
  });
  it('差异排序保留超过浮点精度的原值和原始行号',()=>{
    const run={analysis_id:'a',execution_status:'succeeded',result:{rows:['-21','33333333333333333333.1','-33333333333333333333.2','20','3','5',''].map(variance=>({variance}))}} as unknown as AnalysisRun;
    const state={runs:[run],analyses:[{id:'a',operation:'variance'}]} as AnalysisState;
    expect(topVariances(state).map(r=>r.index)).toEqual([2,1,0,3,5]);
  });
});

it('opens the signed report from both legacy links and the version-specific notification URL',()=>{
  for(const path of ['/?period=2026-08&version=2&report=draft-id','/w/test/p/2026-08/reports/drafts?version=2&report=draft-id']) {
    expect(parsePath(new URL(path,'https://test/'))).toMatchObject({page:{id:'reports/drafts'},period:'2026-08',version:'2'});
  }
});
