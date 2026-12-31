// @vitest-environment jsdom
import {cleanup,fireEvent,render,screen} from '@testing-library/react';
import {afterEach,describe,expect,it,vi} from 'vitest';
import {lessons} from '../src/web/Guide.js';
import {Navigation} from '../src/web/Navigation.js';
import {WaitForBasis} from '../src/web/Finance.js';
import {pages, type Page, type Role} from '../src/web/menu.js';
import type {Workspace} from '../src/web/api.js';

function workspace(page:Page,role:Role='admin') {
  return {page,session:{user:{id:'u',role},workspaceId:'office'},tasks:[],periods:{windows:[],tasks:[]},go:vi.fn(),
    basis:{status:'proposed',proposed_by:'小张',pending:['revenue'],fields:{revenue:'营业收入'}}} as unknown as Workspace;
}
afterEach(()=>{cleanup();});
describe('Web 菜单',()=>{
  it('逐个渲染所有已注册路径并检查指南位置',()=>{
    for(const page of pages) {
      const {unmount}=render(<Navigation w={workspace(page)} stale={false} assistant={false} onAssistant={()=>{}}><p>{page.path}</p></Navigation>);
      expect(screen.getByText(page.path)).toBeTruthy();unmount();
    }
    for(const lesson of lessons) expect(pages.some(p=>p.id===lesson.appliesTo)).toBe(true);
  });
  it('试用候选不改变菜单原始顺序',()=>{
    render(<Navigation w={workspace(pages[0])} stale={false} assistant={false} onAssistant={()=>{}}>首页内容</Navigation>);
    const menu=screen.getByLabelText('试用菜单结构');
    expect((menu as HTMLSelectElement).value).toBe('C');
    fireEvent.change(menu,{target:{value:'B'}});expect(screen.queryByText('专题')).toBeNull();
    fireEvent.change(menu,{target:{value:'A'}});expect(screen.getByText('任务')).toBeTruthy();
  });
  it.each([['manager','去确认'],['analyst','去提议']] as const)('未确认时按 %s 身份导航',(role,name)=>{
    const w=workspace(pages.find(p=>p.id==='ops')!,role);
    render(<WaitForBasis w={w}/>);
    expect(screen.getByText(/小张/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button',{name}));expect(w.go).toHaveBeenCalledWith('fin/basis');
  });
});

it.each(['manager', 'analyst'] as const)('lets %s get the blank templates before a first period exists', async role => {
  const { PageContent } = await import('../src/web/Pages.js');
  const w = workspace(pages.find(p => p.id === 'home')!, role);
  const get = vi.fn(async () => new Response(JSON.stringify([
    { code:'T3', name:'物业服务合同台账', version:'1.0', purpose:'合同到收款', sheets:[] },
  ])));
  vi.stubGlobal('fetch',get);
  try {
    const {rerender} = render(<PageContent w={w}/>);
    fireEvent.click(screen.getByRole('button',{name:'下载空白模板'}));
    expect(w.go).toHaveBeenCalledWith('data/prepare');
    rerender(<PageContent w={{...w,page:pages.find(p=>p.id==='data/prepare')!}}/>);
    fireEvent.click(await screen.findByText(/物业服务合同台账/));
    expect(screen.getByRole('link',{name:'下载空白版'}).getAttribute('href')).toBe('/api/import-templates/T3');
    expect(screen.queryByText('下载预填版')).toBeNull();
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith('/api/import-templates',expect.anything());
  } finally { vi.unstubAllGlobals(); }
});
