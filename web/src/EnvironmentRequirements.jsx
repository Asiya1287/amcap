import React from 'react';

export function environmentEntries(manifest = {}) {
  const defaults = manifest.environment_defaults || {};
  const requirements = Array.isArray(manifest.end_user_requirements) ? manifest.end_user_requirements : [];
  const reads = manifest.permissions?.environment?.read || [];
  const names = [...new Set([...reads, ...Object.keys(defaults), ...requirements.map(item => item.env).filter(Boolean)])].sort();
  return names.map(name => {
    const entries = requirements.filter(item => item.env === name);
    const hasDefault = Object.hasOwn(defaults, name) && defaults[name] !== null;
    const required = entries.some(item => item.required === true);
    const optional = entries.some(item => item.required === false);
    return { name, status: required ? 'Required' : optional ? 'Optional' : 'Not specified',
      hasDefault, credential: entries.some(item => item.kind === 'credential'),
      descriptions: entries.map(item => item.description).filter(Boolean) };
  });
}

export default function EnvironmentRequirements({ manifest }) {
  const entries = environmentEntries(manifest || {});
  return <section className="environment-requirements" aria-label="Environment requirements">
    <h4>Environment requirements</h4>
    {entries.length === 0 ? <p>No environment keys declared.</p> : <>
      <p>Configure credential values in User secrets. Values are never displayed here.</p>
      <ul>{entries.map(entry => <li key={entry.name}>
        <code>{entry.name}</code>
        <span>{entry.status} · {entry.credential ? 'Credential' : 'Configuration'}</span>
        <span>{entry.hasDefault ? 'Package default declared' : 'No package default declared'}</span>
        {entry.descriptions.length > 0 && <small>{entry.descriptions.join(' ')}</small>}
      </li>)}</ul>
    </>}
  </section>;
}
