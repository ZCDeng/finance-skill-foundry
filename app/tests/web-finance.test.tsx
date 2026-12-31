// @vitest-environment jsdom
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AnalysisRun, AnalysisState } from '../src/bridge.js';
import { FinanceOverview } from '../src/web/Finance.js';
import { topVariances } from '../src/web/analysis.js';
import type { Workspace } from '../src/web/api.js';

afterEach(cleanup);

function engine() {
  const python = resolve('../.venv/bin/python');
  return JSON.parse(execFileSync(existsSync(python) ? python : 'python3', ['-c', `
import json
from foundry.finance_metrics import evaluate_metric
from foundry.finance_variance import explain_variance, price_quantity_bridge
facts = {"rows": [
    dict(ledger="L1", organization="西区", period="2026-08", currency="CNY", unit="万元",
         scenario=scenario, management_account=account, amount=str(amount),
         source={"dataset_id":scenario,"row_index":i})
    for scenario, amounts in [("actual",[120,70,20]),("budget",[100,60,15])]
    for i,(account,amount) in enumerate(zip(["revenue","cost","expense"],amounts))]}
products = [dict(scenario=s, product="甲", organization="东区", price=p, quantity=q,
                 unit="万元", currency="CNY", quantity_unit="件")
            for s,p,q in [("budget","10","10"),("actual","11","12")]]
print(json.dumps([evaluate_metric(facts,{}), explain_variance(facts,{}),
    price_quantity_bridge(products,{"method":"base_weights_with_interaction"}),
    price_quantity_bridge(products,{"method":"volume_mix_price"})]))
`], {cwd:resolve('..'),encoding:'utf8'})) as NonNullable<AnalysisRun['result']>[];
}

function workspace() {
  const [pnl,profit,volume,basket] = engine();
  const state = {
    analyses:[{id:'m',operation:'metric',finance_spec:{metric:{kind:'management_pnl'}}},
      {id:'v',operation:'variance'},{id:'q',operation:'variance',finance_spec:{kind:'price_quantity'}},
      {id:'b',operation:'variance',finance_spec:{kind:'price_quantity',method:'volume_mix_price'}}],
    runs:[['m',pnl],['v',profit],['q',volume],['b',basket]].map(([analysis_id,result])=>({
      analysis_id,id:analysis_id+'1',result,execution_status:'succeeded',
    })),
  } as unknown as AnalysisState;
  return {state,task:{id:'month'},page:{section:'fin'},session:{user:{role:'analyst'}},
    openSource:vi.fn(),ask:vi.fn(),go:vi.fn()} as unknown as Workspace & {state:AnalysisState};
}

describe('财务概览与真实财务引擎',()=>{
  it('读取横向管理损益并保留情景、组织、单位和原始行列',()=>{
    const w=workspace();
    render(<FinanceOverview w={w}/>);
    const summary=within(screen.getByRole('table',{name:'管理利润表摘要'}));
    const actual=summary.getByRole('row',{name:/西区.*实际/});
    for(const [i,amount] of ['120','70','20','30'].entries()){
      fireEvent.click(within(actual).getByRole('button',{name:amount}));
      expect(w.openSource).toHaveBeenLastCalledWith({run_id:'m1',row:0,column:['revenue','cost','expense','profit'][i]});
    }
    expect(actual.textContent).toContain('万元');
    fireEvent.click(summary.getByRole('button',{name:'25'}));
    expect(w.openSource).toHaveBeenLastCalledWith({run_id:'m1',row:1,column:'profit'});
    expect(w.ask).not.toHaveBeenCalled();
  });
  it('取不同分析的最近成功结果，重跑、失败、非预算比较不挤占前五项',()=>{
    const {state}=workspace();
    const q=state.runs[2];
    state.runs.push({...q,id:'q2'},{...q,id:'q3',execution_status:'failed'});
    state.analyses.push({...state.analyses[1],id:'prior',finance_spec:{baseline_scenario:'prior'}});
    state.runs.push({...q,id:'prior1',analysis_id:'prior',result:{...q.result!,rows:[{variance:'999',baseline_scenario:'prior'}]}});
    expect(topVariances(state).map(r=>[r.run.id,r.index,r.column])).toEqual([
      ['q2',0,'total_variance'],['b1',0,'total_variance'],['v1',0,'profit_impact'],['v1',1,'profit_impact'],['v1',2,'profit_impact'],
    ]);
  });
  it('成本增加与利润影响分列，原始价、量、结构与交互项均可定位',()=>{
    const w=workspace();
    render(<FinanceOverview w={w}/>);
    const table=within(screen.getByRole('table',{name:'金额最大的五项预实差异'}));
    const cost=within(table.getByRole('row',{name:/营业成本/}));
    for(const [label,column] of [['10','amount_change'],['-10','profit_impact']]){
      fireEvent.click(cost.getByRole('button',{name:label}));
      expect(w.openSource).toHaveBeenLastCalledWith({run_id:'v1',row:1,column});
    }
    for(const [run_id,columns] of [['q1',['quantity_contribution','price_contribution','interaction']],['b1',['volume_contribution','mix_contribution','price_contribution']]] as const){
      for(const column of columns){
        const button=table.getAllByRole('button').find(b=>b.dataset.run===run_id && b.dataset.column===column);
        fireEvent.click(button!);
        expect(w.openSource).toHaveBeenLastCalledWith({run_id,row:0,column});
      }
    }
    fireEvent.click(cost.getByRole('button',{name:'为什么'}));
    expect(w.ask).toHaveBeenCalledWith(expect.stringMatching(/闭合.*残差/),undefined,{
      context:{scene:'variance',refs:[{kind:'run',runId:'v1',row:1,column:'profit_impact'}]},
    });
  });
});

it('两份版本引用同一结果时使用最后一次的定位，并统一元与万元排序',()=>{
  const {state}=workspace();
  const [,profit,quantity]=state.runs;
  const one={...profit,id:'first',output_hash:'hash',result:{...profit.result!,rows:[{profit_impact:'1.1',unit:'万元'}]}};
  state.analyses.push({...state.analyses[1],id:'copy'});
  state.runs=[one,{...one,id:'same',analysis_id:'copy'},{...one,id:'new'},
    {...quantity,id:'other',result:{...quantity.result!,rows:[{total_variance:'10000',unit:'元'},{total_variance:'50000',currency:'USD'}]}}];
  expect(topVariances(state,'CNY').map(v=>v.run.id)).toEqual(['new','other']);
});
