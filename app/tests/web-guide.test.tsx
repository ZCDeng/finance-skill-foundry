// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, expect, it, vi} from 'vitest';
import type {Workspace} from '../src/web/api.js';
import {Guide, lessons} from '../src/web/Guide.js';
import {GuideContext} from '../src/web/guidance/contract.js';
import {findPlans} from '../src/web/guidance/plans.js';
import {pages, type Role} from '../src/web/menu.js';

function show(role: Role, article?: string, overrides: Partial<Workspace> = {}) {
  const guide = {start:vi.fn(),launch:vi.fn(),reject:vi.fn()};
  const sample = {period:'2026-08',version:0,sample:true,task_id:'aug'};
  const w = {page:pages.find(p=>p.id==='guide'),session:{user:{id:'person',role},workspaceId:'example'},
    period:sample,periods:{windows:[sample],tasks:[]},task:{id:'aug'},basis:{status:'confirmed'},
    go:vi.fn(),ask:vi.fn(),readOnly:role==='viewer'||role==='admin',mobile:false,...overrides} as Workspace;
  history.replaceState({},'',article ? '/guide?article='+article : '/guide');
  render(<GuideContext.Provider value={guide}><Guide w={w}/></GuideContext.Provider>);
  return {w,guide};
}
function search(value:string) {
  fireEvent.change(screen.getByRole('searchbox',{name:'搜索指南'}),{target:{value}});
}
function opened() {
  return within(document.querySelector<HTMLElement>('.wa-guide-topics > details[open]')!);
}
afterEach(()=>{cleanup();history.replaceState({},'','/');});

it('覆盖菜单中每个可直接打开的页面，保留原有业务帮助编号',()=>{
  const destinations = new Set(lessons.flatMap(l=>[l.appliesTo,...l.related??[]]));
  expect([...destinations].sort()).toEqual(pages.map(p=>p.id).filter(id=>id!=='guide'&&!id.includes(':')).sort());
  const ids = lessons.map(l=>l.id);
  expect(new Set(ids).size).toBe(ids.length);
  expect(ids).toEqual(expect.arrayContaining(['data-safety','data-checklist','billing-detail','contract-to-cash',
    'controls','evidence','formula-health','month-close','report-review','rollforward','scope','statuses',
    'page-close','page-datasets','page-results','page-operations','page-dashboard','page-drafts','excel-writeback']));
});

it('按多个关键词跨章节查询，清除后保留原章节，查找示例不发送对话',()=>{
  const {w,guide}=show('analyst');
  fireEvent.click(screen.getByRole('button',{name:'导入与整改'}));
  search('收缴偏差   账单');
  fireEvent.click(opened().getByRole('button',{name:'查看收缴偏差最大的项目及实际账单'}));
  expect(guide.launch).toHaveBeenCalledWith('查看收缴偏差最大的项目及实际账单');
  expect(guide.start).not.toHaveBeenCalled();
  expect(w.ask).not.toHaveBeenCalled();
  search('找不到的功能');
  expect(screen.getByText(/没有找到对应说明/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'清空搜索'}));
  expect(screen.getByRole('heading',{name:'导入与整改'})).toBeTruthy();
  search('T3 合同');
  expect(opened().getByText(/T3 是物业服务合同台账/)).toBeTruthy();
});

it('从帮助链接打开对应段落，示例与真实引导解析器的目标一致',async()=>{
  const {w,guide}=show('manager','sequence');
  const query=lessons.find(l=>l.id==='sequence')!.examples![0];
  fireEvent.click(opened().getByRole('button',{name:query}));
  const plans=await findPlans(w,guide.launch.mock.calls[0][0]);
  expect(plans[0].steps.map(s=>s.page)).toEqual(['fin/basis','ops/aging','reports']);
  fireEvent.click(opened().getByRole('button',{name:/财务分析.*财务基数/}));
  expect(w.go).toHaveBeenCalledWith('fin/basis');
});

it('可打开华宸十二课与回款练习，经营会路线按基数状态分流',()=>{
  const {guide}=show('manager','practice');
  expect(opened().getByRole('combobox',{name:'练习课程'}).querySelectorAll('option')).toHaveLength(12);
  fireEvent.click(opened().getByRole('button',{name:'开始回款练习'}));
  expect(guide.start.mock.calls[0][0].steps[0].exercise).toBe('issue');
  fireEvent.click(opened().getByRole('button',{name:'准备经营汇报'}));
  expect(guide.start.mock.calls[1][0].steps).toEqual(expect.arrayContaining([expect.objectContaining({page:'ops/gap'})]));
  cleanup();
  const second=show('analyst','practice',{basis:undefined});
  fireEvent.click(opened().getByRole('button',{name:'先核对财务基数'}));
  expect(second.w.go).toHaveBeenCalledWith('fin/basis');
  fireEvent.click(opened().getByRole('button',{name:'准备经营汇报'}));
  expect(second.guide.start.mock.calls[0][0].steps.at(-1).kind).toBe('brief');
  expect(second.guide.start.mock.calls[0][0].steps).not.toContainEqual(expect.objectContaining({page:'ops/gap'}));
});

it('管理员可直接打开管理助手，不能从指南启动财务操作引导',()=>{
  const {w}=show('admin','admin-assistant');
  fireEvent.click(opened().getByRole('button',{name:'打开管理助手'}));
  expect(w.ask).toHaveBeenCalledWith();
  search('收缴偏差 账单');
  expect(opened().queryByRole('button')).toBeNull();
});

it('支持同义词和英文检索，优先打开匹配标题，旧链接不覆盖搜索结果',()=>{
  show('manager','review-snapshot');
  expect(opened().getByText(/快照包含全部分组/)).toBeTruthy();
  search('数据治理 核销');
  expect(opened().getByText(/分派整改、复查原记录/)).toBeTruthy();
  search('ＡＧＥＮＴ 附件');
  expect(opened().getByText(/添加附件、引用修订/)).toBeTruthy();
  search('模板下载');
  expect(opened().getByText(/首次导入前先下载标准模板/)).toBeTruthy();
});

it('只读角色看得到说明，只能进入获授权的页面',()=>{
  const {w}=show('viewer','members');
  expect(opened().getByText(/当前身份为只读查看者/)).toBeTruthy();
  expect(opened().queryByRole('button')).toBeNull();
  search('只读查看 手机');
  fireEvent.click(opened().getByRole('button',{name:'汇报 › 看板'}));
  expect(w.go).toHaveBeenCalledWith('reports');
});

it.each([{mobile:true},{readOnly:true},{period:undefined,task:undefined}])('受限环境提供文字示例，不启动引导 %o',options=>{
  show('manager','gap',options);
  expect(opened().getByText(/查看收缴偏差最大的项目及实际账单/)).toBeTruthy();
  expect(opened().queryByRole('button',{name:'查看收缴偏差最大的项目及实际账单'})).toBeNull();
});
