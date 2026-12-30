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
