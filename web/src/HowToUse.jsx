import React, { useState } from 'react';
import './guide.css';

const examples = {
  setup: `# Put amcap_client.py beside agent.py
from amcap_client import AMCAPClient

client = AMCAPClient(user_id="developer-1")`,
  manual: `from amcap_client import AMCAPClient

client = AMCAPClient(user_id="developer-1", mode="manual")
# Save the word-count archive locally before this step.
client.install("org.amcap.word-count", archive="word-count.cap")
print(client.list_installed())
print(client.skills("org.amcap.word-count"))
print(client.run("org.amcap.word-count", "run", {"text": "Hello world"}))`,
  auto: `from amcap_client import AMCAPClient

# Optional: approve requested scopes (e.g. filesystem.write:outputs/**)
def approve_permissions(manifest):
    perms = manifest.get("permissions", {})
    scopes = [f"filesystem.write:{p}" for p in perms.get("filesystem", {}).get("write", [])]
    return tuple(scopes)

client = AMCAPClient(user_id="developer-1", mode="auto", permission_approver=approve_permissions)
print(client.discover("word count")["items"])
print(client.run("org.amcap.word-count", "run", {"text": "Hello world"}))`,
  config: `from amcap_client import AMCAPClient

client = AMCAPClient(
    user_id="developer-1",
    mode="auto",
    registry_url="REGISTRY_URL",
    data_dir=".cap_data",
)`,
  framework: `item = next(i for i in client.list_installed() if i["manifest"].get("tools"))
tool = item["manifest"]["tools"][0]
definition = {
    "type": "function",
    "function": {
        "name": tool["name"],
        "description": tool["description"],
        "parameters": tool["input_schema"],
    },
}
# Dispatch a model's tool call after parsing its arguments.
def dispatch(arguments):
    return client.run(item["id"], tool["name"], arguments)`,
};

function Code({ children }) {
  const [status, setStatus] = useState('Copy');
  const copy = async () => {
    try {
      if (navigator.clipboard) await navigator.clipboard.writeText(children);
      else {
        const field = document.createElement('textarea');
        field.value = children;
        field.style.position = 'fixed';
        field.style.opacity = '0';
        document.body.appendChild(field);
        field.select();
        const copied = document.execCommand('copy');
        field.remove();
        if (!copied) throw new Error('Copy unavailable');
      }
      setStatus('Copied');
    } catch { setStatus('Copy failed'); }
    setTimeout(() => setStatus('Copy'), 1800);
  };
  return <div className="guide-code"><button type="button" onClick={copy}>{status}</button><pre><code>{children}</code></pre></div>;
}

export default function HowToUse({ registryUrl }) {
  const [error, setError] = useState('');
  const download = async () => {
    try {
      setError('');
      const response = await fetch(`${import.meta.env.BASE_URL}amcap_client.py`);
      if (!response.ok) throw new Error('Download failed. Please retry.');
      const source = (await response.text()).replace('"__AMCAP_REGISTRY_URL__"', JSON.stringify(registryUrl));
      const url = URL.createObjectURL(new Blob([source], { type: 'text/x-python' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'amcap_client.py';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { setError(e.message || 'Download failed. Please retry.'); }
  };
  return <section className="panel integration-guide">
    <div className="guide-intro"><div><small className="eyebrow">DEVELOPER GUIDE</small><h2>How to Use AMCAP</h2><p>Connect your Python agent to the capability registry.</p></div><button type="button" onClick={download}>Download Module</button></div>
    {error && <p role="alert">{error}</p>}
    <div className="guide-sections">
      <section><h3>1. Set up your project</h3><p>Download the module and place it beside your agent. It includes the AMCAP runtime and requires Python 3.10 or newer.</p><Code>{examples.setup}</Code></section>
      <section><h3>2. Manual Mode</h3><p>Use local installations offline. Download <a href={`${registryUrl}/v1/capabilities/org.amcap.word-count/versions/1.0.1/download`} download="word-count.cap"><code>word-count.cap</code></a> before running this example.</p><Code>{examples.manual}</Code></section>
      <section><h3>3. Auto Mode</h3><p>Discover capabilities and run a tool. The client installs the selected capability when needed. Pass a <code>permission_approver</code> callback returning approved scope strings when a capability requires permissions.</p><Code>{examples.auto}</Code></section>
      <section><h3>4. Configuration</h3><p>The download includes this Studio's registry URL. Set <code>CAP_REGISTRY_URL</code> or <code>CAP_DATA_DIR</code> (or pass <code>registry_url</code> / <code>data_dir</code>) to override defaults. Use a stable user ID and configure credentials in the Playground's User secrets store.</p><Code>{examples.config.replace('REGISTRY_URL', registryUrl)}</Code></section>
      <section><h3>5. Framework integration</h3><p>Provide the tool definition to an OpenAI or Groq tool calling loop. For LangChain, wrap the dispatch function as a tool. Add <code>client.skills(id)</code> to the agent's instructions.</p><Code>{examples.framework}</Code></section>
    </div>
  </section>;
}
