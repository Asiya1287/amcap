import React from 'react';

const categories = {
  missing_secrets: 'Missing secrets',
  model_quota_reached: 'Model quota',
  runtime_policy_error: 'Capability policy',
  registry_unavailable: 'Registry connection',
  llm_failure: 'AI service',
  dependency_installation: 'Dependency installation',
  permission_denied: 'Permission request',
  execution_failure: 'Capability execution'
};

export default function TaskFailure({ task, busy, onRetry, onConfigureSecrets }) {
  if (!task?.error) return null;
  const missingKeys = [...new Set([
    ...(Array.isArray(task.missing_keys) ? task.missing_keys : []),
    ...(Array.isArray(task.error_details?.missing_keys) ? task.error_details.missing_keys : []),
    ...(Array.isArray(task.error_details?.missing_env_vars) ? task.error_details.missing_env_vars : [])
  ].filter(key => typeof key === 'string' && /^[A-Za-z_][A-Za-z0-9_]*$/.test(key)))];
  const secretMetaByKey = Object.fromEntries(
    (Array.isArray(task.error_details?.missing_secrets) ? task.error_details.missing_secrets : [])
      .filter(item => item && typeof item.key_name === 'string')
      .map(item => [item.key_name, item])
  );
  return <section className="task-failure" role="alert" aria-label="Task failure">
    <div className="task-failure-heading">
      <span className="task-failure-icon" aria-hidden="true">!</span>
      <div><small>{categories[task.error_kind] || 'Task execution'}</small><h4>Task could not finish</h4></div>
    </div>
    <p>{task.error}</p>
    {missingKeys.length > 0 && <div className="task-failure-next">
      <strong>Missing environment keys</strong>
      <ul>{missingKeys.map(key => {
        const meta = secretMetaByKey[key];
        return <li key={key}>
          <code>{key}</code>
          {meta?.scope && <span> · {meta.scope === 'user' ? 'User secret' : 'System secret'}</span>}
          {meta?.description && <small> — {meta.description}</small>}
        </li>;
      })}</ul>
      <p>Add these exact environment variable names in User secrets, then retry the task.</p>
      {onConfigureSecrets &&
        <button type="button" className="quiet" onClick={onConfigureSecrets}>Open User secrets</button>}
    </div>}
    {task.recovery && <div className="task-failure-next"><strong>Next steps</strong><p>{task.recovery}</p></div>}
    {task.retryable !== false && onRetry &&
      <button type="button" className="quiet" disabled={busy} onClick={onRetry}>{busy ? 'Retrying…' : 'Retry task'}</button>}
  </section>;
}
