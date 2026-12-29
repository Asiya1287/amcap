import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import JSZip from 'jszip';
import Playground from './Playground.jsx';
import EnvironmentRequirements from './EnvironmentRequirements.jsx';
import HowToUse from './HowToUse.jsx';
import { hasBlockingSecurityFindings, scanCapabilityDraft } from './securityScan.js';
import './style.css';

const registry = (import.meta.env.VITE_REGISTRY_URL || 'http://127.0.0.1:8765').replace(/\/$/, '');
const agent = (import.meta.env.VITE_AGENT_URL || 'http://127.0.0.1:8001').replace(/\/$/, '');
const normalizeCapability = (item) => ({ id:item.id||item.capability_id||item.capabilityId||'', publisher:item.publisher||item.publisher_username||item.owner||'', version:item.latest_version||item.version||item.latestVersion||'', name:item.name||item.display_name||item.title||item.id||item.capability_id||'Unnamed capability', description:item.description||item.summary||'', license:item.license||'', status:item.status||'active', published_at:item.published_at||item.publishedAt||'', capability_type:item.capability_type||item.type||((item.tools||[]).length?'tools':'skills'), tags:Array.isArray(item.tags)?item.tags:[] });
const nextPatchVersion = (value) => { const match=/^(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$/.exec(value||''); return match ? `${match[1]}.${match[2]}.${Number(match[3])+1}` : '0.1.0'; };
const api = async (path, options = {}) => {
  const headers = { Accept: 'application/json', ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(localStorage.getItem('amcap-token') ? { Authorization: `Bearer ${localStorage.getItem('amcap-token')}` } : {}), ...options.headers };
  let response;
  try { response = await fetch(`${registry}${path}`, { ...options, headers }); }
  catch { throw new Error(`Registry API is unavailable at ${registry}. Start the registry service and retry.`); }
  const data = response.status === 204 ? {} : await response.json();
  if (!response.ok) throw new Error(data?.error?.message || data?.error || `Request failed (${response.status})`);
  return data;
};

function UserSecrets({ publisher, onLogin }) {
  const userId = publisher?.username || '';
  const [name, setName] = useState(''); const [value, setValue] = useState('');
  const [keys, setKeys] = useState([]); const [error, setError] = useState(''); const [note, setNote] = useState(''); const [busy, setBusy] = useState(false);
  const load = async () => {
    if (!userId) return;
    try { const response = await fetch(`${agent}/v1/secrets?user_id=${encodeURIComponent(userId)}`); const data = await response.json(); if (!response.ok) throw new Error(data.error || `Agent API request failed (${response.status})`); setKeys(data.keys || []); setError(''); }
    catch (e) { setError(e.message); }
  };
  useEffect(() => { setKeys([]); setError(''); if (userId) load(); }, [userId]);
  const save = async event => {
    event.preventDefault(); setBusy(true); setError(''); setNote('');
    try { const response = await fetch(`${agent}/v1/secrets`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_id: userId, name: name.trim(), value }) }); const data = await response.json(); if (!response.ok) throw new Error(data.error || `Could not save secret (${response.status})`); setName(''); setValue(''); setNote(`Saved ${data.name}. The secret value is never shown here.`); await load(); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  if (!userId) return <section className="panel"><h2>Per-user secrets</h2><p>Sign in to manage secrets for your capabilities.</p><button type="button" onClick={onLogin}>Sign in</button></section>;
  return <><section className="panel secrets-panel"><small className="eyebrow">PRIVATE RUNTIME SETTINGS</small><h2>Per-user secrets</h2><p>Secrets are stored for <b>{userId}</b>. Only key names are listed; values stay hidden after saving.</p>{error && <div className="notice error" role="alert">{error}</div>}{note && <div className="notice success" role="status">{note}</div>}<form className="secret-entry-form" onSubmit={save}><label>Environment key<input required pattern="[A-Z_][A-Z0-9_]*" title="Use uppercase letters, numbers, and underscores." placeholder="SIGNING_SECRET" value={name} onChange={e => setName(e.target.value.toUpperCase())}/></label><label>Secret value<input required type="password" autoComplete="new-password" value={value} onChange={e => setValue(e.target.value)} placeholder="Enter a private value"/></label><button disabled={busy || !name.trim() || !value}>{busy ? 'Saving…' : 'Save secret'}</button></form><section className="secret-name-list"><div className="history-heading"><div><h3>Stored keys</h3><p>Use these names in capability credential requirements.</p></div><button type="button" className="quiet" onClick={load}>Refresh</button></div>{keys.length ? <ul>{keys.map(key => <li className="secret-key-item" key={key}><code>{key}</code><span className="secret-key-state">Stored</span></li>)}</ul> : <p>No secrets saved for this account yet.</p>}</section></section><LocalDefaultSecrets/></>;
}

function LocalDefaultSecrets() {
  const [capabilityId, setCapabilityId] = useState(''); const [name, setName] = useState(''); const [value, setValue] = useState('');
  const [keys, setKeys] = useState([]); const [error, setError] = useState(''); const [note, setNote] = useState(''); const [busy, setBusy] = useState(false);
  const load = async () => {
    if (!capabilityId.trim()) return;
    try { const response = await fetch(`${agent}/v1/default-secrets?capability_id=${encodeURIComponent(capabilityId.trim())}`); const data = await response.json(); if (!response.ok) throw new Error(data.error || `Agent API request failed (${response.status})`); setKeys(data.keys || []); setError(''); }
    catch (e) { setError(e.message); }
  };
  const save = async event => {
    event.preventDefault(); setBusy(true); setError(''); setNote('');
    try { const response = await fetch(`${agent}/v1/default-secrets`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ capability_id: capabilityId.trim(), name: name.trim(), value }) }); const data = await response.json(); if (!response.ok) throw new Error(data.error || `Could not save local default (${response.status})`); setName(''); setValue(''); setNote(`Saved local default ${data.name}. Its value is never displayed.`); await load(); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const remove = async key => {
    setError(''); setNote('');
    try { const response = await fetch(`${agent}/v1/default-secrets/delete`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ capability_id: capabilityId.trim(), name: key }) }); const data = await response.json(); if (!response.ok) throw new Error(data.error || `Could not delete local default (${response.status})`); setNote(`Deleted local default ${data.name}.`); await load(); }
    catch (e) { setError(e.message); }
  };
  return <section className="panel secrets-panel local-default-secrets"><small className="eyebrow">LOCAL ENCRYPTED FALLBACK</small><h2>Capability default secrets</h2><p>Stored encrypted on this machine and never published. A user’s own secret takes precedence. Only capability and key names are listed.</p>{error && <div className="notice error" role="alert">{error}</div>}{note && <div className="notice success" role="status">{note}</div>}<form className="secret-entry-form" onSubmit={save}><label>Capability ID<input required value={capabilityId} onChange={e => setCapabilityId(e.target.value)} placeholder="org.example.signed-message"/></label><label>Environment key<input required pattern="[A-Z_][A-Z0-9_]*" title="Use uppercase letters, numbers, and underscores." value={name} onChange={e => setName(e.target.value.toUpperCase())} placeholder="SIGNING_SECRET"/></label><label>Default secret<input required type="password" autoComplete="new-password" value={value} onChange={e => setValue(e.target.value)} placeholder="Enter a local fallback"/></label><button disabled={busy || !capabilityId.trim() || !name.trim() || !value}>{busy ? 'Saving…' : 'Save local default'}</button><button type="button" className="quiet" disabled={!capabilityId.trim()} onClick={load}>Load key names</button></form><section className="secret-name-list"><h3>Local default keys</h3>{keys.length ? <ul>{keys.map(key => <li key={key}><code>{key}</code><button type="button" className="quiet" onClick={() => remove(key)}>Delete</button></li>)}</ul> : <p>No local defaults loaded for this capability.</p>}</section></section>;
}

const createNewDraft = () => ({
  id: `org.example.new-capability-${Date.now()}`,
  name: 'New Capability',
  version: '0.1.0',
  license: 'MIT',
  description: 'A new Python capability.',
  type: 'tools',
  instructions: 'Use this capability guidance to help the user plan a clear, verifiable workflow.',
  tags: 'productivity,example',
  tool: 'run',
  toolDescription: 'Run the capability tool.',
  schema: '{"type":"object","properties":{"message":{"type":"string"}},"additionalProperties":false}',
  defaults: '{}',
  requirements: '[]',
  packages: '',
  source: 'def run(message="hello"):\n    return {"message": message}\n',
  tests: 'from src.tool import run\n\ndef test_run_returns_message():\n    assert run("hello") == {"message": "hello"}\n',
});

function App() {
  const [tab, setTab] = useState('catalog'); const [query, setQuery] = useState(''); const [items, setItems] = useState([]); const [auditItems, setAuditItems] = useState([]); const [catalogFilter,setCatalogFilter]=useState('all');
  const [selected, setSelected] = useState(null); const [error, setError] = useState(''); const [note, setNote] = useState('');
  const [editingCapability,setEditingCapability]=useState(null);
  const [publisher, setPublisher] = useState(JSON.parse(localStorage.getItem('amcap-publisher') || 'null'));
  const [authMode, setAuthMode] = useState('login'); const [form, setForm] = useState({ username: '', password: '', display_name: '' });
  const [draft, setDraft] = useState({ id:'org.example.timestamp-summary', name:'Timestamp Summary', version:'0.1.0', license:'MIT', description:'Parse an ISO timestamp and format a concise date summary.', type:'tools', instructions:'Parse timestamps carefully, preserve timezone information, and provide a concise date summary.', tags:'time,datetime,formatting', tool:'summarize_timestamp', toolDescription:'Parse and format an ISO 8601 timestamp.', schema:'{"type":"object","properties":{"timestamp":{"type":"string","description":"ISO 8601 timestamp"}},"required":["timestamp"],"additionalProperties":false}', defaults:'{"DATE_OUTPUT_FORMAT":"%Y-%m-%d"}', requirements:'[]', packages:'python-dateutil', source:'import os\nfrom dateutil.parser import isoparse\n\ndef summarize_timestamp(timestamp):\n    parsed = isoparse(timestamp)\n    return {"iso": parsed.isoformat(), "date": parsed.strftime(os.environ.get("DATE_OUTPUT_FORMAT", "%Y-%m-%d"))}\n', tests:'from src.tool import summarize_timestamp\n\ndef test_timestamp_summary_uses_default_date_format():\n    result = summarize_timestamp("2026-12-28T10:15:00+00:00")\n    assert result["date"] == "2026-12-28"\n    assert result["iso"].startswith("2026-12-28T10:15:00")\n' });
  const [validatedSignature,setValidatedSignature] = useState(''); const [testedSignature,setTestedSignature] = useState(''); const [testOutput,setTestOutput] = useState(''); const [testing,setTesting] = useState(false); const [testStatus,setTestStatus] = useState('idle'); const [securityFindings,setSecurityFindings] = useState([]);
  const draftSignature=JSON.stringify(draft);
  useEffect(()=>{if(!publisher&&!['catalog','account','guide'].includes(tab)){setTab('catalog');setSelected(null);setEditingCapability(null);}},[publisher,tab]);
  const search = async (q = query) => { try { setError(''); const result = await api(`/v1/capabilities?${new URLSearchParams({ q, limit: '100' })}`); const rows=Array.isArray(result.items)?result.items:Array.isArray(result.results)?result.results:[]; const normalized=await Promise.all(rows.map(async row=>{const item=normalizeCapability(row);if(row.capability_type||row.type||row.manifest)return item;try{const version=await api(`/v1/capabilities/${encodeURIComponent(item.id)}/versions/${encodeURIComponent(item.version)}`);const manifest=version.manifest||{};return {...item,capability_type:(manifest.tools||[]).length?'tools':'skills',tags:Array.isArray(manifest.tags)?manifest.tags:[]};}catch{return item;}})); setItems(normalized.filter(x=>x.id)); } catch (e) { setError(e.message); setItems([]); } };
  useEffect(() => { search(''); }, []);
  useEffect(() => { setValidatedSignature(''); setTestedSignature(''); setTestOutput(''); setTestStatus('idle'); setSecurityFindings([]); }, [draft]);
  const login = async (event) => { event.preventDefault(); try { setError(''); if (authMode === 'register') await api('/v1/publishers/register', { method: 'POST', body: JSON.stringify({ username: form.username, display_name: form.display_name || form.username, password: form.password }) }); const result = await api('/v1/sessions', { method: 'POST', body: JSON.stringify({ username: form.username, password: form.password }) }); localStorage.setItem('amcap-token', result.access_token); localStorage.setItem('amcap-publisher', JSON.stringify(result.publisher)); setPublisher(result.publisher); setForm(current=>({...current,password:''})); setTab('catalog');setSelected(null);setEditingCapability(null);setError('');setNote('Signed in.'); } catch (e) { setError(e.message); } };
  const logout = async () => { try { await api('/v1/sessions/revoke', { method: 'POST' }); } catch {} localStorage.removeItem('amcap-token'); localStorage.removeItem('amcap-publisher'); setPublisher(null);setTab('catalog');setSelected(null);setEditingCapability(null);setError('');setNote(''); };
  const inspect = async (id) => { try { setError(''); const details=await api(`/v1/capabilities/${encodeURIComponent(id)}?limit=100`); const versions=await Promise.all((details.versions||[]).map(async version=>{try{return {...version,manifest:(await api(`/v1/capabilities/${encodeURIComponent(id)}/versions/${encodeURIComponent(version.version)}`)).manifest};}catch{return version;}})); setSelected({...details,versions}); } catch (e) { setError(e.message); } };
  const startUpdate = async (item) => {
    try {
      if (!publisher) throw new Error('Sign in with the original publisher account to update this capability.');
      if (item.publisher?.toLowerCase() !== publisher.username?.toLowerCase()) throw new Error('Only the original publisher can update this capability.');
      setError(''); setNote('Loading the latest published version…');
      const details=await api(`/v1/capabilities/${encodeURIComponent(item.id)}?limit=1`);
      const latest=details.versions?.find(version=>version.version===item.version)||details.versions?.find(version=>version.status==='active')||details.versions?.[0];
      if (!latest) throw new Error('This capability has no published version to update.');
      const response=await fetch(`${registry}/v1/capabilities/${encodeURIComponent(item.id)}/versions/${encodeURIComponent(latest.version)}/download`,{headers:{Accept:'application/vnd.capability+zip'}});
      if (!response.ok) throw new Error(`Could not download the published package (${response.status}).`);
      const archive=await JSZip.loadAsync(await response.blob());
      const manifestFile=archive.file('capability.json');
      if (!manifestFile) throw new Error('The published archive is missing capability.json.');
      const manifest=JSON.parse(await manifestFile.async('string'));
      const skill=manifest.skills?.[0];
      const skillFile=skill?.path&&archive.file(skill.path);
      if (!skillFile) throw new Error('The Studio cannot edit this package because it has no readable skill instructions.');
      const instructions=(await skillFile.async('string')).replace(/^# Using .*\r?\n\r?\n/,'').trim();
      const tool=manifest.tools?.[0];
      let source='', tests='', sourcePath='src/tool.py', testPaths=[];
      if (tool) {
        const implementation=String(tool.implementation||'src/tool.py:run');
        sourcePath=implementation.split(':')[0];
        const sourceFile=archive.file(sourcePath);
        if (!sourceFile) throw new Error(`The Studio cannot edit this package because ${sourcePath} is missing.`);
        source=await sourceFile.async('string');
        testPaths=Object.keys(archive.files).filter(path=>/^tests\/test[^/]*\.py$/.test(path)&&!archive.files[path].dir).sort();
        tests=(await Promise.all(testPaths.map(path=>archive.file(path).async('string')))).join('\n\n');
      }
      setEditingCapability({id:item.id,version:latest.version,publisher:item.publisher,manifest,archive,skillPath:skill.path,sourcePath,testPaths});
      setDraft({id:manifest.id,name:manifest.name,version:nextPatchVersion(latest.version),license:manifest.license||'MIT',description:manifest.description||'',type:tool?'tools':'skills',instructions,tags:Array.isArray(manifest.tags)?manifest.tags.join(', '):'',tool:tool?.name||'run',toolDescription:tool?.description||'',schema:JSON.stringify(tool?.input_schema||{type:'object',properties:{},additionalProperties:false},null,2),defaults:JSON.stringify(manifest.environment_defaults||{},null,2),requirements:JSON.stringify(manifest.end_user_requirements||[],null,2),packages:(manifest.runtime?.dependencies||[]).join('\n'),source,tests});
      setTestStatus('idle'); setTestOutput(''); setValidatedSignature(''); setTestedSignature(''); setTab('author'); setSelected(null);
      setNote(`Updating ${manifest.name} from ${latest.version}. New version ${nextPatchVersion(latest.version)} is prefilled; review, validate, test, then publish.`);
    } catch (e) { setError(e.message); setNote(''); }
  };
  const publish = async (event) => { event.preventDefault(); const id = event.currentTarget.capabilityId.value.trim(); const file = event.currentTarget.archive.files[0]; if (!file) return setError('Choose a validated .cap archive.'); try { setError(''); const response = await fetch(`${registry}/v1/capabilities/${encodeURIComponent(id)}/versions`, { method: 'POST', headers: { Authorization: `Bearer ${localStorage.getItem('amcap-token')}`, 'Content-Type': 'application/vnd.capability+zip', Accept: 'application/json' }, body: file }); const result = await response.json(); if (!response.ok) throw new Error(result?.error?.message || `Publish failed (${response.status})`); setNote(`Published ${result.capability_id} ${result.version}.`); } catch (e) { setError(e.message); } };
  const makeArchive = async () => {
    if (!/^[a-z0-9]+(?:[.-][a-z0-9]+)*$/.test(draft.id)) throw new Error('Capability ID must use lowercase ASCII segments separated by dots or hyphens.');
    const defaults = JSON.parse(draft.defaults); const schema = JSON.parse(draft.schema); const requirements = JSON.parse(draft.requirements);
    if (!defaults || Array.isArray(defaults) || typeof defaults !== 'object') throw new Error('Default environment values must be a JSON object.');
    if (!Array.isArray(requirements)) throw new Error('End-user requirements must be a JSON array.');
    const environmentReads = [...new Set([...Object.keys(defaults), ...requirements.filter(item => item?.kind === 'credential' && item.env).map(item => item.env)])];
    const tags = [...new Set(draft.tags.split(',').map(tag=>tag.trim().toLowerCase()).filter(Boolean))];
    if (tags.some(tag=>!/^[a-z0-9][a-z0-9-]{0,39}$/.test(tag))) throw new Error('Tags must be lowercase words with numbers or hyphens.');
    if (draft.type === 'tools' && (!schema || typeof schema !== 'object' || schema.type !== 'object')) throw new Error('Tool input schema must be a JSON object schema.');
    if (!draft.instructions.trim()) throw new Error('Skill instructions are required.');
    if (draft.type === 'tools' && !draft.source.includes(`def ${draft.tool}(`)) throw new Error(`Source must define ${draft.tool}(...).`);
    if (draft.type === 'tools' && !/^[A-Za-z_][A-Za-z0-9_]*$/.test(draft.tool)) throw new Error('Tool name must be a valid Python function name.');
    if (!/^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$/.test(draft.version)) throw new Error('Version must use semantic version format.');
    if (Object.values(defaults).some(value=>!['string','number','boolean'].includes(typeof value))) throw new Error('Default environment values must be strings, numbers, or booleans.');
    const dependencies=draft.packages.split(/[\n,]/).map(value=>value.trim()).filter(Boolean);
    const original=editingCapability?.manifest;
    const originalSkills=original?.skills||[];
    const originalTools=original?.tools||[];
    const skillPath=editingCapability?.skillPath||originalSkills[0]?.path||'skills/default/SKILL.md';
    const sourcePath=editingCapability?.sourcePath||'src/tool.py';
    const testPaths=editingCapability?.testPaths||[];
    const skills=editingCapability&&originalSkills.length?[{...originalSkills[0],description:`Instructions for ${draft.name}.`,path:skillPath},...originalSkills.slice(1)]:[{name:'default',description:`Instructions for ${draft.name}.`,path:skillPath}];
    const tools=draft.type==='tools'?[{...(originalTools[0]||{}),name:draft.tool,description:draft.toolDescription,implementation:`${sourcePath}:${draft.tool}`,input_schema:schema},...(editingCapability?originalTools.slice(1):[])]:[];
    const manifest={...(original||{}),format_version:'1.0',id:draft.id,name:draft.name,version:draft.version,description:draft.description,license:draft.license,tags,skills,tools,runtime:{...(original?.runtime||{}),python:original?.runtime?.python||'>=3.10,<4',dependencies:draft.type==='tools'?dependencies:[]},permissions:{filesystem:original?.permissions?.filesystem||{read:[],write:[]},network:original?.permissions?.network||{connect:[]},process:original?.permissions?.process||{execute:[]},environment:{...(original?.permissions?.environment||{}),read:draft.type==='tools'?environmentReads:[]}},environment_defaults:draft.type==='tools'?defaults:{},end_user_requirements:draft.type==='tools'?requirements:[]};
    const zip=new JSZip();
    if(editingCapability?.archive){
      const replacedPaths=new Set(['capability.json',skillPath,'README.md']);
      if(draft.type==='tools'){replacedPaths.add(sourcePath);for(const path of testPaths)replacedPaths.add(path);}
      else{for(const tool of originalTools){const path=String(tool.implementation||'').split(':')[0];if(path)replacedPaths.add(path);}for(const path of testPaths)replacedPaths.add(path);}
      for(const [path,file] of Object.entries(editingCapability.archive.files)){if(!file.dir&&!replacedPaths.has(path))zip.file(path,await file.async('uint8array'));}
    }
    zip.file('capability.json',JSON.stringify(manifest,null,2)+'\n');
    const readme=editingCapability?.archive?.file('README.md');
    zip.file('README.md',readme?await readme.async('string'):`# ${draft.name}\n\nAuthored with AMCap Web Studio.\n`);
    zip.file(skillPath,`# Using ${draft.name}\n\n${draft.instructions.trim()}\n`);
    if(draft.type==='tools'){zip.file(sourcePath,draft.source);zip.file(testPaths[0]||'tests/test_tool.py',draft.tests);}
    return {manifest, blob:await zip.generateAsync({type:'blob'})};
  };
  const validateDraft = async () => { try { await makeArchive(); setValidatedSignature(draftSignature); setTestedSignature(''); setError(''); setTestOutput(''); setNote('Metadata and package structure validated. Run Test before publishing.'); } catch(e) { setValidatedSignature(''); setTestedSignature(''); setError(e.message); } };
  const runDraftTests = async () => {
    setTesting(true); setTestStatus('running'); setTestedSignature(''); setTestOutput(''); setError('');
    try {
      await makeArchive();
      if (validatedSignature !== draftSignature) throw new Error('Validate this exact draft before running tests.');
      const findings = scanCapabilityDraft(draft);
      setSecurityFindings(findings);
      setTestOutput(findings.length ? `Security scan found ${findings.length} item(s).\n` : 'Security scan completed: no rule-based findings.\n');
      if (draft.type === 'skills') {
        if (!draft.instructions.trim()) throw new Error('Skill instructions are required.');
        if (hasBlockingSecurityFindings(findings)) throw new Error('High or critical security finding detected. Resolve it before publishing.');
        setTestOutput(current => `${current}Skills Only package: instructions are present. No Python tool code is included.`);
        setTestStatus('passed'); setTestedSignature(draftSignature); setNote('Skill instructions and security checks passed.'); return;
      }
      const worker = new Worker(new URL('./testWorker.js', import.meta.url), { type: 'module' });
      const dependencies = draft.packages.split(/[\n,]/).map(value => value.trim()).filter(Boolean);
      const result = await new Promise((resolve, reject) => {
        worker.onmessage = event => {
          if (event.data.type === 'log') { setTestOutput(current => current ? `${current}\n${event.data.line}` : event.data.line); return; }
          resolve(event.data);
        };
        worker.onerror = event => reject(new Error(event.message || 'Browser Python test worker failed.'));
        worker.postMessage({ source: draft.source, tests: draft.tests, dependencies, defaults: JSON.parse(draft.defaults) });
      });
      worker.terminate();
      setTestOutput(current => `${current}\n${result.output || 'No test output.'}`);
      if (!result.ok) throw new Error(`Syntax or unit tests failed (exit ${result.exitCode}).`);
      if (hasBlockingSecurityFindings(findings)) throw new Error('High or critical security finding detected. Resolve it before publishing.');
      setTestStatus('passed'); setTestedSignature(draftSignature); setNote('Security scan, Python syntax checks, and capability unit tests passed.');
    } catch (e) {
      setTestStatus('failed'); setTestOutput(current => current ? `${current}\n${e.message}` : e.message); setError(e.message); setTestedSignature('');
    } finally { setTesting(false); }
  };
  const publishDraft = async () => { try { if (!publisher) throw new Error('Sign in to publish.'); if(editingCapability && editingCapability.id!==draft.id) throw new Error('Capability ID cannot change while updating a published capability.'); if(editingCapability && editingCapability.publisher?.toLowerCase()!==publisher.username?.toLowerCase()) throw new Error('Only the original publisher can publish an update.'); if(validatedSignature!==draftSignature||testedSignature!==draftSignature) throw new Error('Validate and test this exact draft before publishing.'); const currentFindings=scanCapabilityDraft(draft); if(hasBlockingSecurityFindings(currentFindings)) throw new Error('High or critical security finding detected. Resolve it before publishing.'); const {manifest,blob}=await makeArchive(); let publishBlob=blob; let response=await fetch(`${registry}/v1/capabilities/${encodeURIComponent(manifest.id)}/versions`,{method:'POST',headers:{Authorization:`Bearer ${localStorage.getItem('amcap-token')}`,'Content-Type':'application/vnd.capability+zip',Accept:'application/json'},body:publishBlob}); let result=await response.json(); if(!response.ok&&String(result?.error?.message||'').includes("unsupported field 'tags'")){const legacy=structuredClone(manifest);delete legacy.tags;legacy.description=`${legacy.description} Keywords: ${manifest.tags.join(', ')}.`;const zip=await JSZip.loadAsync(blob);zip.file('capability.json',JSON.stringify(legacy,null,2)+'\n');publishBlob=await zip.generateAsync({type:'blob'});response=await fetch(`${registry}/v1/capabilities/${encodeURIComponent(manifest.id)}/versions`,{method:'POST',headers:{Authorization:`Bearer ${localStorage.getItem('amcap-token')}`,'Content-Type':'application/vnd.capability+zip',Accept:'application/json'},body:publishBlob});result=await response.json();} if(!response.ok)throw new Error(result?.error?.message||`Publish failed (${response.status})`); const wasUpdate=Boolean(editingCapability); setEditingCapability(null); setDraft(createNewDraft()); setTestStatus('idle'); setTestOutput(''); setNote(`${wasUpdate?'Updated':'Published'} ${result.capability_id}@${result.version}. A fresh draft is ready when you return to Author & publish.`); setTab('catalog'); await search(''); } catch(e){setError(e.message);} };
  const loadAudit = async () => { try { setError(''); const result = await api('/v1/audit?limit=100'); setAuditItems(result.items || []); } catch (e) { setError(e.message); setAuditItems([]); } };
  const visibleItems=items.filter(item=>catalogFilter==='all'||(catalogFilter==='mine'?Boolean(publisher&&item.publisher?.toLowerCase()===publisher.username?.toLowerCase()):item.capability_type===catalogFilter));
  const navItems=publisher?[['catalog','Browse'],['author','Author & publish'],['playground','Agent Playground'],['secrets','User secrets'],['audit','Audit log'],['guide','How to Use'],['account','Account']]:[['catalog','Browse'],['guide','How to Use'],['account','Log in / register']];
  return <><header className="studio-header"><div className="brand-lockup"><span className="brand-mark">AMCAP</span><div><small>CAPABILITY PLATFORM</small><h1>Capability Studio</h1></div></div><div className="account">{publisher ? <><button type="button" className="profile-chip profile-trigger" aria-label={`Open account details for ${publisher.username}`} onClick={()=>{setTab('account');setSelected(null);setError('');setNote('');}}><span className="avatar" aria-hidden="true">{(publisher.username||'P').slice(0,1).toUpperCase()}</span><span className="profile-copy"><b>{publisher.username}</b><small>View account</small></span></button><button className="signout-button" onClick={logout}>Sign out</button></> : <button onClick={() => setTab('account')}>Log in</button>}</div></header>
    <nav className="studio-nav" aria-label="Studio sections">{navItems.map(([key,label])=><button type="button" aria-current={tab===key?'page':undefined} className={tab===key?'active':''} key={key} onClick={()=>{setTab(key);setSelected(null);setError('');setNote('');if(key==='audit')loadAudit();if(key==='catalog'&&!items.length)search('');}}>{label}</button>)}</nav>
    <main>{error && <div className="notice error">{error}</div>}{note && <div className="notice">{note}</div>}
      {tab==='catalog' && <><section className="platform-intro"><div><small>THE AMCAP CAPABILITY PLATFORM</small><h2>Give your AI agent the tools to get more done.</h2><p>Developers publish reusable capabilities to the registry. Integrate AMCAP with your agent to discover, install, and run them in Auto mode, or manage installed capabilities explicitly in Manual mode.</p></div><div className="platform-steps"><span><b>01</b> Publish capabilities</span><span><b>02</b> Integrate AMCAP</span><span><b>03</b> Run in Auto or Manual mode</span></div></section><section className="search"><input value={query} placeholder="Search capabilities" onChange={e=>setQuery(e.target.value)} onKeyDown={e=>e.key==='Enter'&&search()}/><button onClick={()=>search()}>Search</button></section>{selected ? <section className="details"><button className="quiet" onClick={()=>setSelected(null)}>← Back to catalog</button><div className="detail-hero"><small>CAPABILITY DETAILS</small><h2>{selected.versions?.[0]?.name||selected.id}</h2><p>{selected.versions?.[0]?.description||'No description supplied.'}</p><div className="detail-meta"><span><b>ID</b>{selected.id}</span><span><b>Publisher</b>{selected.publisher||'Unknown'}</span><span><b>Created</b>{selected.created_at?new Date(selected.created_at).toLocaleDateString():'—'}</span><span><b>Versions</b>{selected.version_count??selected.versions?.length??0}</span></div></div><h3>Published versions</h3><div className="version-list">{(selected.versions||[]).map(v=><article className="version-card" key={v.version}><div className="version-head"><h3>Version {v.version}</h3><span className={`badge ${v.status}`}>{v.status}</span></div><p>{v.description||'No description supplied.'}</p><div className="detail-meta"><span><b>License</b>{v.license||'Not specified'}</span><span><b>Published</b>{v.published_at?new Date(v.published_at).toLocaleString():'—'}</span><span><b>Archive size</b>{Number.isFinite(v.size)?`${(v.size/1024).toFixed(1)} KB`:'—'}</span></div><EnvironmentRequirements manifest={v.manifest} onConfigure={()=>{setTab(publisher?'secrets':'account');setSelected(null);setError('');setNote('');}}/>{v.manifest?.tools?.length>0&&<div className="tool-list"><h4>Tools</h4>{v.manifest.tools.map(tool=><div className="tool-row" key={tool.name}><b>{tool.name}</b><span>{tool.description}</span><code>{JSON.stringify(tool.input_schema)}</code></div>)}</div>}</article>)}{!selected.versions?.length&&<p>No published versions.</p>}</div></section> : <section className="catalog-results"><div className="catalog-heading"><div><small>CAPABILITY CATALOG</small><h2>Find the right capabilities</h2><p>Explore reusable skills and tools published by the AMCAP community.</p></div><span className="result-count">{visibleItems.length} {visibleItems.length===1?'capability':'capabilities'}</span></div><div className="filter-tabs" role="tablist" aria-label="Filter capabilities">{[['all','All capabilities'],['tools','Skills + tools'],['skills','Skills only'],['mine','My capabilities']].map(([key,label])=><button type="button" role="tab" aria-selected={catalogFilter===key} className={catalogFilter===key?'active':''} key={key} onClick={()=>setCatalogFilter(key)}>{label}</button>)}</div><div className="grid">{visibleItems.map(x=><article className="cap-card" key={x.id}><div className="cap-card-top"><span className="cap-icon" aria-hidden="true">{(x.name||x.id).slice(0,1).toUpperCase()}</span><span className="badge type-badge">{x.capability_type==='tools'?'Skills + Tools':'Skills Only'}</span></div><h2>{x.name}</h2><p>{x.description||'No description supplied.'}</p>{x.tags.length>0&&<div className="tag-list">{x.tags.slice(0,4).map(tag=><span key={tag}>{tag}</span>)}</div>}<div className="cap-card-meta"><span>By <b>{x.publisher||'Unknown publisher'}</b></span><span>v{x.version||'—'}</span></div><div className="card-foot"><span className={`badge ${x.status}`}>{x.status}</span><div className="card-actions"><button className="quiet" onClick={()=>inspect(x.id)}>Inspect</button>{publisher&&x.publisher?.toLowerCase()===publisher.username?.toLowerCase()&&<button onClick={()=>startUpdate(x)}>Update</button>}</div></div></article>)}{!visibleItems.length&&<div className="catalog-empty"><span aria-hidden="true">⌕</span><h3>{catalogFilter==='mine'?'No capabilities published by you yet':'No capabilities match this filter'}</h3><p>Try another filter or search for a different keyword.</p></div>}</div></section>}</>}
      {publisher&&tab==='author' && <section className="panel author"><div className="section-head"><div><small>PACKAGE FORMAT V1</small><h2>{editingCapability?`Update ${draft.name}`:'Author, validate, test, and publish'}</h2><p className="section-copy">Edit the manifest and Python package, then validate and test this exact draft before publishing.</p></div><div className="actions">{editingCapability&&<button type="button" className="quiet" onClick={()=>{setEditingCapability(null);setDraft(createNewDraft());setTestStatus('idle');setTestOutput('');}}>Cancel update</button>}<button className="quiet" onClick={validateDraft}>Validate</button><button className="quiet" disabled={testing||validatedSignature!==draftSignature} onClick={runDraftTests}>{testing?'Testing…':'Test'}</button><button disabled={validatedSignature!==draftSignature||testedSignature!==draftSignature} onClick={publishDraft}>{editingCapability?'Publish update':'Publish'}</button></div></div>{testStatus!=='idle'&&<section className={`test-report ${testStatus}`} aria-live="polite"><div className="test-report-head"><div><small>SECURITY &amp; TEST CHECKS</small><h3>{testing?'Tests are running':testStatus==='passed'?'All checks passed':'Checks failed'}</h3><p>{testing?'Scanning skill instructions and source, installing declared test dependencies, checking syntax, and running pytest.':testStatus==='passed'?'Syntax and pytest completed successfully. Review the run log below.':'Review the log for the syntax or pytest failure.'}</p></div><div className="test-report-actions"><span className="test-state">{testing?'Running':testStatus==='passed'?'Passed':'Failed'}</span>{testStatus==='passed'&&!testing&&<button type="button" className="quiet log-close" onClick={()=>{setTestStatus('idle');setTestOutput('');}}>Close</button>}</div></div><details open><summary>Test run log</summary><pre className="test-output">{testOutput||'Preparing test runtime…'}</pre></details>{securityFindings.length>0&&<section className="security-findings" aria-label="Security findings"><div className="security-findings-heading"><div><small>STATIC SECURITY REVIEW</small><h4>{securityFindings.length} finding{securityFindings.length===1?'':'s'}</h4></div>{hasBlockingSecurityFindings(securityFindings)&&<span className="security-blocked">Publishing blocked</span>}</div><ul>{securityFindings.map((finding,index)=><li className={`security-finding ${finding.severity}`} key={`${finding.id}-${finding.location}-${index}`}><div><span className={`severity-badge ${finding.severity}`}>{finding.severity}</span><b>{finding.title}</b><code>{finding.location}</code></div><p>{finding.recommendation}</p></li>)}</ul></section>}</section>}<div className="author-grid"><label className="wide">Capability type<select className="capability-type-select" value={draft.type} onChange={e=>setDraft({...draft,type:e.target.value})}><option value="skills">Skills Only</option><option value="tools">Skills + Tools</option></select><small>Choose whether this package provides instructions only or callable tools.</small></label><label>Tags<input value={draft.tags} placeholder="writing, files, productivity" onChange={e=>setDraft({...draft,tags:e.target.value})}/><small>Comma-separated discovery keywords.</small></label>{[['id','Capability ID'],['name','Display name'],['version','Version'],['license','License'],['description','Description'],['tool','Tool name'],['toolDescription','Tool description']].filter(([key])=>draft.type==='tools'||!['tool','toolDescription'].includes(key)).map(([key,label])=><label key={key}>{label}<input disabled={key==='id'&&Boolean(editingCapability)} value={draft[key]} onChange={e=>setDraft({...draft,[key]:e.target.value})}/></label>)}<label className="wide">Skill instructions<textarea rows="5" required value={draft.instructions} onChange={e=>setDraft({...draft,instructions:e.target.value})}/><small>Instructions for agents and users. Do not put executable code here.</small></label>{draft.type==='tools'&&<><label className="wide">Python packages<textarea rows="2" value={draft.packages} onChange={e=>setDraft({...draft,packages:e.target.value})}/><small>Comma or newline separated. Installed in the isolated browser Python runtime for tests.</small></label><label className="wide">Default environment values<textarea rows="3" value={draft.defaults} onChange={e=>setDraft({...draft,defaults:e.target.value})}/><small>JSON object. Package defaults are public metadata, not user secrets.</small></label><label className="wide">End-user requirements<textarea rows="4" value={draft.requirements} onChange={e=>setDraft({...draft,requirements:e.target.value})}/><small>JSON array. Credential entries declare required secret environment names; keep credential values in User secrets.</small></label><label className="wide">Tool input schema<textarea rows="5" value={draft.schema} onChange={e=>setDraft({...draft,schema:e.target.value})}/><small>JSON Schema object passed to the capability tool.</small></label><label className="wide code-field">Python entrypoint source<textarea rows="12" spellCheck="false" value={draft.source} onChange={e=>setDraft({...draft,source:e.target.value})}/></label><label className="wide code-field">Unit tests<textarea rows="8" spellCheck="false" value={draft.tests} onChange={e=>setDraft({...draft,tests:e.target.value})}/><small>Pytest tests run in a disposable browser Python runtime.</small></label></>}</div><div className="publish-hint">Publishing is enabled after the current draft passes both Validate and Test. The registry independently validates the uploaded archive.</div></section>}
      {tab==='guide' && <HowToUse registryUrl={registry}/>}
      {publisher&&tab==='playground' && <Playground key={publisher.username} publisher={publisher} onLogin={()=>setTab('account')} onOpenSecrets={()=>setTab('secrets')}/>}
      {publisher&&tab==='secrets' && <UserSecrets publisher={publisher} onLogin={()=>setTab('account')}/>}
      {publisher&&tab==='audit' && <section className="panel"><h2>Publisher audit events</h2>{publisher ? auditItems.map(x=><article key={x.id}><b>{x.action}</b><p>{x.occurred_at} · {x.capability_id || 'publisher'} {x.version || ''}</p><code>{JSON.stringify(x.details || {})}</code></article>) : <p>Sign in to view audit events.</p>}</section>}
      {tab==='account' && <section className="panel account-panel">{publisher?<><small className="eyebrow">PUBLISHER PROFILE</small><div className="account-profile"><span className="avatar avatar-large" aria-hidden="true">{(publisher.username||'P').slice(0,1).toUpperCase()}</span><div><h2>{publisher.username}</h2><p>Publish reusable capabilities, then integrate AMCAP with your AI agent to discover, install, and run them in Auto or Manual mode.</p></div></div><div className="profile-details"><div><small>USERNAME</small><b>{publisher.username}</b></div><div><small>DISPLAY NAME</small><b>{publisher.display_name||publisher.name||publisher.username}</b></div><div><small>PUBLISHED CAPABILITIES</small><b>{items.filter(item=>item.publisher===publisher.username).length}</b></div><div><small>STATUS</small><b><span className="online-dot"/>Signed in</b></div></div><button className="quiet signout-wide" onClick={logout}>Sign out</button></>:<><small className="eyebrow">REGISTRY ACCESS</small><h2>{authMode==='login'?'Sign in':'Create publisher account'}</h2><p className="section-copy">Sign in to publish capability packages and review your publisher activity.</p><form onSubmit={login}>{authMode==='register'&&<label>Display name<input value={form.display_name} onChange={e=>setForm({...form,display_name:e.target.value})}/></label>}<label>Username<input required value={form.username} onChange={e=>setForm({...form,username:e.target.value})}/></label><label>Password<input required type="password" value={form.password} onChange={e=>setForm({...form,password:e.target.value})}/></label><button>{authMode==='login'?'Sign in':'Register'}</button><p>{authMode==='login'?'New publisher?':'Already registered?'} <button type="button" className="link" onClick={()=>setAuthMode(authMode==='login'?'register':'login')}>{authMode==='login'?'Create an account':'Sign in'}</button></p></form></>}</section>}
    </main></>;
}
createRoot(document.getElementById('root')).render(<App/>);
