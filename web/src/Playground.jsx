import React, { useCallback, useEffect, useState } from 'react';
import TaskFailure from './TaskFailure.jsx';
import ArtifactDownloads from './ArtifactDownloads.jsx';
import AgentResponse from './AgentResponse.jsx';

const agentUrl = (import.meta.env.VITE_AGENT_URL || 'http://127.0.0.1:8001').replace(/\/$/, '');
async function request(path, options = {}) {
  let response;
  try { response = await fetch(`${agentUrl}${path}`, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } }); }
  catch { throw new Error(`Agent runtime is unavailable at ${agentUrl}. Start the Agent API and retry.`); }
  const data = response.status === 204 ? {} : await response.json();
  if (!response.ok) { const error = new Error(data.error || `Agent API request failed (${response.status})`); error.status = response.status; error.data = data; throw error; }
  return data;
}

const statusLabel = status => (status || 'unknown').replaceAll('_', ' ');
const displayResult = value => typeof value === 'string' ? value : JSON.stringify(value, null, 2) ?? String(value ?? 'No result returned.');
function EventList({ logs = [] }) {
  return logs.length ? <ol className="task-event-list">{logs.map((event, index) => <li className={`task-event ${event.level || 'info'}`} key={index}><span className="task-event-mark" aria-hidden="true"/><span>{event.message}</span><time>{new Date(event.at * 1000).toLocaleTimeString()}</time></li>)}</ol> : <p className="history-progress">Waiting for the agent to start…</p>;
}

export default function Playground({ publisher, onLogin, onOpenSecrets }) {
  const userId = publisher?.username || '';
  const [prompt, setPrompt] = useState(''); const [autoApprove, setAutoApprove] = useState(false);
  const [tasks, setTasks] = useState([]); const [approvals, setApprovals] = useState([]); const [installed, setInstalled] = useState([]);
  const [view, setView] = useState('run'); const [activeTaskId, setActiveTaskId] = useState('');
  const [selectedTask, setSelectedTask] = useState(null); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const [upgradingId, setUpgradingId] = useState('');
  const activeTask = tasks.find(item => item.id === activeTaskId);
  const refreshTasks = useCallback(async () => {
    if (!userId) { setTasks([]); return; }
    const result = await request(`/v1/tasks?user_id=${encodeURIComponent(userId)}`);
    setTasks((result.items || []).filter(item => item.user_id === userId).sort((a, b) => (b.created_at || 0) - (a.created_at || 0)));
  }, [userId]);
  const refreshApprovals = useCallback(async () => {
    if (!userId) { setApprovals([]); return; }
    const result = await request('/v1/approvals');
    setApprovals((result.items || []).filter(item => item.user_id === userId && item.status === 'pending'));
  }, [userId]);
  const refreshInstalled = useCallback(async () => {
    if (!userId) { setInstalled([]); return; }
    const result = await request(`/v1/installed?user_id=${encodeURIComponent(userId)}`);
    setInstalled((result.items || []).filter(item => item.id).sort((a, b) => a.name.localeCompare(b.name)));
  }, [userId]);
  const refresh = useCallback(async () => {
    if (!userId) return;
    try { await Promise.all([refreshTasks(), refreshApprovals(), refreshInstalled()]); setError(''); } catch (e) { setError(e.message); }
  }, [userId, refreshTasks, refreshApprovals, refreshInstalled]);
  useEffect(() => {
    setTasks([]); setApprovals([]); setInstalled([]); setError(''); setActiveTaskId(''); setSelectedTask(null);
    if (!userId) return undefined;
    refresh(); const timer = setInterval(refresh, 1800); return () => clearInterval(timer);
  }, [userId, refresh]);
  const run = async event => {
    event.preventDefault(); if (!userId) return;
    setError(''); setBusy(true);
    try {
      const started = await request('/v1/tasks', { method: 'POST', body: JSON.stringify({ user_id: userId, prompt: prompt.trim(), auto_approve: autoApprove }) });
      setActiveTaskId(started.id); setPrompt(''); setView('run'); await Promise.all([refreshTasks(), refreshInstalled()]);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const retryTask = async task => {
    if (!task?.prompt || !userId) return;
    setError(''); setBusy(true);
    try {
      const started = await request('/v1/tasks', { method: 'POST', body: JSON.stringify({ user_id: userId, prompt: task.prompt, auto_approve: autoApprove }) });
      setSelectedTask(null); setActiveTaskId(started.id); setView('run'); await refreshTasks();
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const decide = async (id, decision) => { try { await request(`/v1/approvals/${id}/decision`, { method: 'POST', body: JSON.stringify({ decision }) }); await refreshApprovals(); } catch (e) { setError(e.message); } };
  const upgrade = async item => {
    setError(''); setUpgradingId(item.id);
    const path = `/v1/installed/${encodeURIComponent(item.id)}/upgrade`;
    const send = (approved_permissions = [], acknowledge_escalation = false) => request(path, { method: 'POST', body: JSON.stringify({ user_id: userId, approved_permissions, acknowledge_escalation }) });
    try {
      try { await send(); }
      catch (e) {
        const permissions = e.data?.permissions;
        if (e.status !== 409 || !Array.isArray(permissions)) throw e;
        const approved = window.confirm(`Version ${item.latest_version} requests additional permissions:\n\n${permissions.join('\n')}\n\nApprove these permissions and upgrade for ${userId}?`);
        if (!approved) return;
        await send(permissions, true);
      }
      await refreshInstalled();
    } catch (e) { setError(e.message); }
    finally { setUpgradingId(''); }
  };

  return <section className="panel playground">
    <div className="playground-heading"><div><small className="eyebrow">LOCAL AGENT RUNTIME</small><h2>Agent Playground</h2><p>Try a task against the registry and run published capabilities with your local agent. Auto mode can discover and install a matching capability.</p></div>{userId && <div className="playground-identity"><span className="online-dot"/><span><small>RUNNING AS</small><b>{userId}</b></span></div>}</div>
    {!userId ? <div className="playground-signin"><div><h3>Sign in to use the Playground</h3><p>Tasks and run history are scoped to your account.</p></div><button type="button" onClick={onLogin}>Sign in</button></div> : <>
      {error && <div className="notice error" role="alert">{error}</div>}
      <div className="playground-tabs" role="tablist" aria-label="Playground views"><button type="button" role="tab" aria-selected={view === 'run'} className={view === 'run' ? 'active' : ''} onClick={() => setView('run')}>Chat</button><button type="button" role="tab" aria-selected={view === 'history'} className={view === 'history' ? 'active' : ''} onClick={() => { setView('history'); refreshTasks(); }}>History <span>{tasks.length}</span></button><button type="button" role="tab" aria-selected={view === 'installed'} className={view === 'installed' ? 'active' : ''} onClick={() => { setView('installed'); refreshInstalled(); }}>Installed Capabilities <span>{installed.length}</span></button></div>
      {view === 'run' ? <>
        <form className="playground-form" onSubmit={run}><label>What would you like the agent to do?<textarea rows="3" required value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="Describe the task in your own words…"/></label><div className="playground-form-footer"><label className="check-row"><input type="checkbox" checked={autoApprove} onChange={e => setAutoApprove(e.target.checked)}/> Automatically approve requested permissions for this task</label><button disabled={busy || !prompt.trim()}>{busy ? 'Submitting…' : 'Run task'}</button></div></form>
        {activeTask && <section className="task-live-panel" aria-live="polite"><div className="task-live-head"><div><small className="eyebrow">AGENT ACTIVITY</small><h3>{activeTask.status === 'completed' ? 'Task complete' : activeTask.status === 'failed' ? 'Task failed' : 'Working on your task'}</h3></div><span className={`badge task-status ${activeTask.status}`}>{statusLabel(activeTask.status)}</span></div><p className="task-live-prompt">{activeTask.prompt}</p><EventList logs={activeTask.logs}/>{activeTask.status === 'completed' && <div className="task-answer"><small>AGENT RESPONSE</small><AgentResponse value={activeTask.result}/><ArtifactDownloads task={activeTask} userId={userId}/></div>}<TaskFailure task={activeTask} busy={busy} onRetry={()=>retryTask(activeTask)} onConfigureSecrets={onOpenSecrets}/> </section>}
        {approvals.length > 0 && <section className="approval-list"><div className="history-heading"><div><small className="eyebrow">ACTION REQUIRED</small><h3>Permission requests</h3></div></div>{approvals.map(item => <article key={item.id}><div><b>{item.capability_id || 'Capability'} requests access</b><ul>{item.permissions.map(scope => <li key={scope}><code>{scope}</code></li>)}</ul></div><div className="approval-actions"><button onClick={() => decide(item.id, 'approve')}>Approve requested permissions</button><button className="quiet" onClick={() => decide(item.id, 'reject')}>Reject</button></div></article>)}</section>}
      </> : view === 'history' ? <section className="playground-history" aria-live="polite"><div className="history-heading"><div><small className="eyebrow">YOUR ACTIVITY</small><h3>History</h3><p>Your recent tasks as <b>{userId}</b></p></div><button type="button" className="quiet" onClick={refreshTasks}>Refresh history</button></div>{tasks.length ? <div className="history-list">{tasks.map(item => <article className="history-item" key={item.id}><div className="history-item-head"><span className={`badge task-status ${item.status}`}>{statusLabel(item.status)}</span><time>{item.created_at ? new Date(item.created_at * 1000).toLocaleString() : 'Just now'}</time></div><p className="history-prompt">{item.prompt}</p><button type="button" className="quiet" onClick={() => setSelectedTask(item)}>View logs &amp; result</button></article>)}</div> : <div className="history-empty"><span className="history-empty-icon" aria-hidden="true">↗</span><b>No runs yet</b><p>Tasks you submit will appear here with their status and result.</p></div>}</section> : <section className="playground-history installed-capabilities" aria-live="polite"><div className="history-heading"><div><small className="eyebrow">LOCAL INSTALLATIONS</small><h3>Installed Capabilities</h3><p>Capabilities currently installed for <b>{userId}</b>.</p></div><button type="button" className="quiet" onClick={refreshInstalled}>Refresh installed</button></div>{installed.length ? <div className="installed-capability-list">{installed.map(item => <article className="installed-capability" key={item.id}><div className="installed-capability-heading"><div><small>{item.type}</small><h4>{item.name}</h4></div><span className="badge">Installed v{item.version}</span></div><p>{item.description || 'No description supplied.'}</p><div className="installed-capability-meta"><code>{item.id}</code><span>Latest available v{item.latest_version || item.version}</span><span>Installed {item.installed_at ? new Date(item.installed_at * 1000).toLocaleDateString() : 'recently'}</span></div>{item.upgrade_available && <button type="button" disabled={upgradingId === item.id} onClick={() => upgrade(item)}>{upgradingId === item.id ? 'Upgrading…' : `Upgrade to v${item.latest_version}`}</button>}</article>)}</div> : <div className="history-empty"><span className="history-empty-icon" aria-hidden="true">＋</span><b>No capabilities installed</b><p>Run a chat task that needs a capability, or install one before using Manual Mode.</p></div>}</section>}
      {selectedTask && <div className="task-modal-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) setSelectedTask(null); }}><section className="task-modal" role="dialog" aria-modal="true" aria-labelledby="task-modal-title"><div className="task-modal-head"><div><small className="eyebrow">TASK DETAILS</small><h3 id="task-modal-title">Run details</h3></div><button type="button" className="quiet" onClick={() => setSelectedTask(null)}>Close</button></div><p className="history-prompt">{selectedTask.prompt}</p><div className="task-modal-status"><span className={`badge task-status ${selectedTask.status}`}>{statusLabel(selectedTask.status)}</span><time>{new Date(selectedTask.created_at * 1000).toLocaleString()}</time></div><h4>Agent activity</h4><EventList logs={selectedTask.logs}/> {selectedTask.error ? <TaskFailure task={selectedTask} busy={busy} onRetry={()=>retryTask(selectedTask)} onConfigureSecrets={onOpenSecrets ? () => { setSelectedTask(null); onOpenSecrets(); } : undefined}/> : <><h4>Result</h4><div className="task-answer"><AgentResponse value={selectedTask.result || 'This task is still running.'}/></div></>} <ArtifactDownloads task={selectedTask} userId={userId}/> {selectedTask.tool_output != null && <details className="raw-tool-output"><summary>Structured tool output</summary><pre>{displayResult(selectedTask.tool_output)}</pre></details>}</section></div>}
    </>}
  </section>;
}
