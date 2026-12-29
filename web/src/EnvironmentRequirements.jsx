import React from 'react';

export function environmentEntries(manifest = {}) {
  const defaults = manifest.environment_defaults || {};
  const requirements = Array.isArray(manifest.end_user_requirements) ? manifest.end_user_requirements : [];
  const secrets = Array.isArray(manifest.secrets) ? manifest.secrets : [];
  const reads = manifest.permissions?.environment?.read || [];
  const names = [...new Set([
    ...reads,
    ...Object.keys(defaults),
    ...requirements.map(item => item.env).filter(Boolean),
    ...secrets.map(item => item.key_name).filter(Boolean)
  ])].sort();
  return names.map(name => {
    const entries = requirements.filter(item => item.env === name);
    const secret = secrets.find(item => item.key_name === name);
    const hasDefault = Object.hasOwn(defaults, name) && defaults[name] !== null;
    const required = secret ? secret.required === true : entries.some(item => item.required === true);
    const optional = secret ? secret.required === false : entries.some(item => item.required === false);
    const scope = secret?.scope || (entries.some(item => item.kind === 'credential') ? 'user' : 'system');
    const credential = scope === 'user' || entries.some(item => item.kind === 'credential');
    const descriptions = [...new Set([
      ...(secret?.description ? [secret.description] : []),
      ...entries.map(item => item.description).filter(Boolean)
    ])];
    return { name, status: required ? 'Required' : optional ? 'Optional' : 'Not specified',
      hasDefault, allowDefault: secret ? Boolean(secret.allow_default) : hasDefault, scope, credential,
      descriptions };
  });
}

export default function EnvironmentRequirements({ manifest, onConfigure }) {
  const entries = environmentEntries(manifest || {});
  return <section className="environment-requirements" aria-label="Environment requirements">
    <h4>Environment requirements</h4>
    {entries.length === 0 ? <p>No environment keys declared.</p> : <>
      <p>Review these settings before running the capability.</p>
      <ul>{entries.map(entry => <li key={entry.name}>
        <code>{entry.name}</code>
        <span>{entry.status} · {entry.credential ? 'Credential' : 'Configuration'}</span>
        <span>{entry.hasDefault ? 'Package default declared' : 'No package default declared'}</span>
        {entry.descriptions.length > 0 && <small>{entry.descriptions.join(' ')}</small>}
        {entry.credential && <small>Use this exact key name in User secrets. Saved values are hidden.</small>}
      </li>)}</ul>
      {entries.some(entry => entry.credential) && onConfigure &&
        <button type="button" className="quiet" onClick={onConfigure}>Open User secrets</button>}
    </>}
  </section>;
}
