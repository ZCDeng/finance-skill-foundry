import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { AnalysisState, OverviewTask } from '../src/bridge.js';
import { Home } from '../src/web/Home.js';
import type { Workspace } from '../src/web/api.js';
import { progressFor, reconciliation } from '../src/web/analysis.js';

function workspace(role = 'viewer'): Workspace {
  const cards = ['收缴率', '营业利润', '内部试算'].map((title,i) => ({
    title, id: String(i), kind:'figure', state: i===2?'pinned':'accepted', run_id:String(i),
    select:{match:{scenario:'actual'},column:'value'},
    recomputed:{before:{display:['80%','28 元'][i]},after:{display:['90%','109 元'][i]},changed:true},
  }));
  const runs = cards.map((c,i)=>({id:c.run_id,analysis_id:'a'+i,theme: i===0?'operations':'finance',
    created_at:'2026-08-31',bindings:{},execution_status:'succeeded',
    result:{columns:[{name:"value",type:"VARCHAR"}],rows:[{scenario:'actual',value:['90','109','888'][i],unit:i===0?'%':'元'}]}}));
  return { session:{user:{role}}, period:{id:'v2'}, task:{id:'month'}, api:{}, readOnly:role==='viewer',
    state:{runs,drafts:[],analyses:[],datasets:[]}, board:{cards}, basis:{status:'confirmed',proposal:{id:'new'}},
    progress:{todo:[{kind:'structure',text:'核对导入列'}, {kind:'exceptions',text:'应收差异 17 元'}]} } as unknown as Workspace;
}

describe('月度窗口的首页与进度',()=>{
  it('只读三句话包含认可数字和真实变化，先财务后经营，不披露草稿、内部待办或待审数字',()=>{
    const html=renderToStaticMarkup(<Home w={workspace()}/>);
    const brief=html.slice(html.indexOf('本月三句话'),html.indexOf('关键数字'));
    expect(brief).toContain('109');
    expect(brief).toContain('28');
    expect(brief).toContain('90');
    expect(brief.indexOf('营业利润')).toBeLessThan(brief.indexOf('收缴率'));
    expect(html).not.toMatch(/内部试算|888|核对导入列|应收差异|张看板卡片/);
  });
  it('经理复提期间经营分析仍可运行，待办和第三句保留待审批、导入及核对差异',()=>{
    const html=renderToStaticMarkup(<Home w={workspace('manager')}/>);
    const brief=html.slice(html.indexOf('本月三句话'),html.indexOf('关键数字'));
    expect(html).not.toContain('等待财务基数');
    expect(brief).toContain('财务基数');
    expect(brief).toContain('核对导入列');
    expect(brief).toContain('应收差异 17 元');
  });
  it('区分未核对、仍有差异、已处置，旧口径运行不算新口径下的已完成',()=>{
    const row = {blocks:[{key:'controls',state:'done'}, {key:'exceptions',items:[
      {attention:true},{attention:true},{attention:true},{attention:true},
    ]}]} as OverviewTask;
    expect(reconciliation()).toBe('未运行核对');
    expect(reconciliation(row)).toBe('核对有 4 处差异，已处置 4 处');
    row.blocks![1].items![0]={text:'待处理',blocking:true};
    expect(reconciliation(row)).toBe('核对有 4 处差异，已处置 3 处');
    const stale={analyses:[{id:'a',operation:'scenario'}],runs:[{analysis_id:'a',basis_outdated:true,
      execution_status:'succeeded',result:{scenario_kind:'collection_health'}}],drafts:[]} as unknown as AnalysisState;
    expect(progressFor(stale,[],true,true,false)[2].done).toBe(false);
  });
});
