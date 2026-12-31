import React, { useState } from 'react';
import './guide.css';

const examples = {
  setup: `# Folder layout:
#   my-agent/
#   ├── amcap_client.py   <-- downloaded module
#   └── agent.py          <-- your agent script
from amcap_client import AMCAPClient

client = AMCAPClient(user_id="developer-1")`,
  manual: `from amcap_client import AMCAPClient

client = AMCAPClient(user_id="developer-1", mode="manual")
# Place the downloaded .cap file beside agent.py (or pass its full path).
client.install("org.amcap.word-count", archive="org.amcap.word-count-1.0.1.cap")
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
print(client.discover("budget total")["items"])
print(client.run("org.amcap.budget-total", "run", {"prices": [120, 45.5, 19.5], "tax_rate": 0.1}))`,
  config: `from amcap_client import AMCAPClient

client = AMCAPClient(
    user_id="developer-1",
    mode="auto",
    registry_url="REGISTRY_URL",
    data_dir=".cap_data",
)`,
  framework: `from amcap_client import AMCAPClient

client = AMCAPClient(user_id="developer-1", mode="auto")
tool = client.inspect("org.amcap.budget-total")["manifest"]["tools"][0]

# 1. Pass this tool definition to your LLM (OpenAI / Groq)
definition = {
    "type": "function",
    "function": {
        "name": tool["name"],
        "description": tool["description"],
        "parameters": tool["input_schema"],
    },
}

# 2. Call this when the LLM requests the tool
def dispatch(arguments):
    return client.run("org.amcap.budget-total", tool["name"], arguments)

# Test locally without an LLM:
print(dispatch({"prices": [120, 45.5, 19.5], "tax_rate": 0.1}))

# Example with an LLM (OpenAI / Groq compatible):
# import json
# from groq import Groq  # or: from openai import OpenAI
# llm = Groq(api_key="YOUR_GROQ_API_KEY")  # or: OpenAI(api_key="YOUR_OPENAI_API_KEY")
# messages = [{"role": "user", "content": "Calculate total for prices 120, 45.5, 19.5 with 10% tax"}]
# reply = llm.chat.completions.create(model="openai/gpt-oss-120b", messages=messages, tools=[definition]).choices[0].message
# if reply.tool_calls:
#     call = reply.tool_calls[0]
#     result = dispatch(json.loads(call.function.arguments))
#     messages += [reply, {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)}]
#     print(llm.chat.completions.create(model="openai/gpt-oss-120b", messages=messages).choices[0].message.content)`,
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
      <section><h3>1. Set up your project</h3><p>Click <strong>Download Module</strong> to save <code>amcap_client.py</code>, then move it into your project folder in the same directory as <code>agent.py</code> (and run Python 3.10+ from that folder). It bundles the full AMCAP runtime.</p><Code>{examples.setup}</Code></section>
      <section><h3>2. Manual Mode</h3><p>Use local installations offline. Download <a href={`${registryUrl}/v1/capabilities/org.amcap.word-count/versions/1.0.1/download`} download="org.amcap.word-count-1.0.1.cap"><code>org.amcap.word-count-1.0.1.cap</code></a> and place it beside <code>agent.py</code> (or pass its full path to <code>archive</code>).</p><Code>{examples.manual}</Code></section>
      <section><h3>3. Auto Mode</h3><p>No manual <code>.cap</code> download needed: Auto Mode searches the registry and installs capabilities automatically on first run. If a capability requests extra permissions (such as <code>filesystem.write</code>), pass a <code>permission_approver</code> callback that returns the approved scope strings.</p><Code>{examples.auto}</Code></section>
      <section><h3>4. Configuration</h3><p>The download includes this Studio's registry URL. Set <code>CAP_REGISTRY_URL</code> or <code>CAP_DATA_DIR</code> (or pass <code>registry_url</code> / <code>data_dir</code>) to override defaults. Use a stable user ID and configure credentials in the Playground's User secrets store.</p><Code>{examples.config.replace('REGISTRY_URL', registryUrl)}</Code></section>
      <section><h3>5. Framework integration</h3><p>Provide the tool definition to an OpenAI or Groq tool calling loop. For LangChain, wrap the dispatch function as a tool. Add <code>client.skills(id)</code> to the agent's instructions.</p><Code>{examples.framework}</Code></section>
    </div>
  </section>;
}
