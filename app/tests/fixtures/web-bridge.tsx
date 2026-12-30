import { StrictMode, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { installWebBridge } from '../../src/bridge.js';
import { createWebBridge } from '../../src/lib/webBridge.js';
import { ConversationPane } from '../../src/views/conversation/ConversationPane.js';
import { BoardPresentation } from '../../src/views/analysis/BoardPresentation.js';
import '../../src/styles/base.css';
import '../../src/views/analysis/Dashboard.css';

const api = createWebBridge();
installWebBridge(api);

function Screen({ task, session }: { task: string; session: string }) {
  const [present, setPresent] = useState(false);
  const [notice, setNotice] = useState('');
  return <main style={{ width: 360, maxWidth: '100%', height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <div>
      <button onClick={async () => {
        const files = await api.analysisAddFiles(task);
        setNotice(files.ok ? files.value.map(file => file.name).join('、') : files.message);
      }}>上传资料</button>
      <button onClick={async () => {
        const result = await api.templatesExport();
        if (!result.ok) setNotice(result.message);
      }}>下载模板</button>
      <button onClick={() => setPresent(true)}>汇报模式</button>
      <output>{notice}</output>
    </div>
    <ConversationPane taskId={task} sessionId={session} onSettings={() => {}} onSource={() => {}}/>
    {present && <BoardPresentation title="月结" said="" cards={[{
      id: 'c', title: '收入', state: 'accepted', select: { match: {} }, kind: 'figure',
      template: null, note: null, run_id: 'r', proposed_by: 'manager', accepted: null,
    }]} slide={card => card.title} onClose={() => setPresent(false)}/>}
  </main>;
}

async function mount() {
  const task = await api.taskNew('WebBridge 测试', '2026-08');
  if (!task.ok) throw Error(task.message);
  const session = await api.agentResume(task.value.id);
  if (!session.ok) throw Error(session.message);
  createRoot(document.getElementById('root')!).render(<StrictMode>
    <Screen task={task.value.id} session={session.value.sessionId}/>
  </StrictMode>);
}

void mount().catch(error => { document.body.textContent = String(error); });
