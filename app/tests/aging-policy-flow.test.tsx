// @vitest-environment jsdom
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
import {BuildAging,ProvisionPage} from '../src/web/Aging.js';
import {ProvisionJournals} from '../src/web/ProvisionJournals.js';
import type {Workspace} from '../src/web/api.js';

const workspace=(role='manager')=>({
  session:{user:{id:role,role},workspaceId:'east',csrfToken:'csrf'},
  period:{id:'w1',task_id:'monthly',period:'2026-08',version:1,as_of:'2026-08-31'},
  page:{id:'fin/policy'},go:vi.fn(),refresh:vi.fn(),
}) as unknown as Workspace;
const answer=(body:unknown)=>new Response(JSON.stringify(body));
afterEach(()=>{cleanup();vi.unstubAllGlobals();sessionStorage.clear();});

it('经理按版本修改个人同义词和账龄方案，保留原收缴口径',async()=>{
  const current={confirmed:{version:7},effective:{total_method:'bounded',aging_scheme:'calendar',personal_customer_types:['个人']}};
  const send=vi.fn(async (_url:string,_options:RequestInit)=>answer(current));
  vi.stubGlobal('fetch',send);
  const view=render(<BuildAging w={workspace('analyst')}/>);
  expect(screen.queryByText('确认账龄口径')).toBeNull();
  view.rerender(<BuildAging w={workspace()}/>);
  fireEvent.change(await screen.findByLabelText('账龄分档'),{target:{value:'months'}});
  fireEvent.change(screen.getByLabelText(/个人客户性质/),{target:{value:'个人、自然人,个人'}});
  fireEvent.click(screen.getByText('确认账龄口径'));
  await waitFor(()=>expect(send.mock.calls.length).toBeGreaterThanOrEqual(2));
  expect(JSON.parse(String(send.mock.calls[1][1].body))).toEqual({expected_version:7,params:{
    ...current.effective,aging_scheme:'months',personal_customer_types:['个人','自然人']}});
});

it('历史提案只能带入，留空没有样本的分档，并把来源和调整理由发给服务',async()=>{
  const raw={id:'raw',version:1,status:'proposed',effective_period:'2026-08',requires_policy_mapping:true,
    migration_id:'migration',rates:{owner:{'未满1年':'0.13'}}};
  const bodies:unknown[]=[];
  vi.stubGlobal('fetch',async(url:string,options:RequestInit)=>{
    if(options.body) bodies.push(JSON.parse(String(options.body)));
    return answer(url.endsWith('/aging/base')?{id:'base',as_of:'2026-08-31',buckets:{
      owner:['未到期','当年'],related:['当年'],institution:['not_due']}}:{policies:[raw]});
  });
  render(<ProvisionPage w={workspace()}/>);
  fireEvent.change(await screen.findByLabelText('提案来源'),{target:{value:'raw'}});
  expect(screen.queryByText('确认计提政策')).toBeNull();
  const rate=(name:string)=>screen.getByLabelText(name+'比例') as HTMLInputElement;
  expect(rate('小业主当年').value).toBe('0.13');
  for(const label of ['小业主未到期','关联方当年','机构客户未到期']) {
    expect(rate(label).value).toBe('');
    fireEvent.change(rate(label),{target:{value:'.01'}});
  }
  fireEvent.change(rate('小业主当年'),{target:{value:'.12'}});
  fireEvent.change(screen.getByLabelText('分档补齐与比例调整理由'),{target:{value:'对照当年实际回收调整'}});
  fireEvent.click(screen.getByText('保存补齐后的政策提案'));
  await waitFor(()=>expect(bodies).toHaveLength(1));
  expect(bodies[0]).toMatchObject({source_policy_id:'raw',aging_id:'base',adjustment_reason:'对照当年实际回收调整',
    mapping:{owner:{当年:'未满1年'}},rates:{owner:{当年:'.12'}}});
});

it('分录修改后必须保存，分析师和旧版页面均无确认入口',async()=>{
  const draft={id:'entry',revision:1,status:'pending',debit:'信用减值损失',credit:'坏账准备',
    amount:'10',note:'',source_run_id:'run123',created_at:'2026-08-31'};
  vi.stubGlobal('fetch',async()=>answer({drafts:[draft]}));
  const view=render(<ProvisionJournals w={workspace()}/>);
  const button=await screen.findByRole('button',{name:'确认分录草稿'}) as HTMLButtonElement;
  expect(button.disabled).toBe(false);
  fireEvent.change(screen.getByLabelText('金额（元）'),{target:{value:'11'}});
  expect(button.disabled).toBe(true);
  view.rerender(<ProvisionJournals w={workspace('analyst')}/>);
  expect(screen.queryByText('确认分录草稿')).toBeNull();
  view.rerender(<ProvisionJournals w={{...workspace(),readOnly:true}}/>);
  expect(screen.queryByText('保存修改')).toBeNull();
  expect((screen.getByLabelText('金额（元）') as HTMLInputElement).readOnly).toBe(true);
});
