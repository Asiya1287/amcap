import React, { useState } from 'react';
import './artifact-downloads.css';

const agentUrl = (import.meta.env.VITE_AGENT_URL || 'http://127.0.0.1:8001').replace(/\/$/, '');

export default function ArtifactDownloads({ task, userId }) {
  const [error, setError] = useState('');
  const [downloading, setDownloading] = useState('');
  const artifacts = task?.artifacts || [];
  if (!artifacts.length) return null;

  async function download(file) {
    setError('');
    setDownloading(file.id);
    try {
      const response = await fetch(
        `${agentUrl}/v1/tasks/${encodeURIComponent(task.id)}/artifacts/${encodeURIComponent(file.id)}?user_id=${encodeURIComponent(userId)}`
      );
      if (!response.ok) throw new Error('This file is unavailable. Run the task again to regenerate it.');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = file.name;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError(e.message || 'Download failed. Please retry.');
    } finally {
      setDownloading('');
    }
  }

  return <section className="artifact-downloads" aria-label="Generated files">
    <h4>Generated files</h4>
    {artifacts.map(file => <div className="artifact-row" key={file.id}>
      <span>{file.name} <small>({Math.max(1, Math.ceil(file.size / 1024))} KB)</small></span>
      <button type="button" className="quiet" disabled={downloading === file.id} onClick={() => download(file)}>
        {downloading === file.id ? 'Downloading…' : 'Download'}
      </button>
    </div>)}
    {error && <p role="alert">{error}</p>}
  </section>;
}
