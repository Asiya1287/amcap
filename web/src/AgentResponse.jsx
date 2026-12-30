import React from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import './agent-response.css';

function unwrapMarkdownFence(text) {
  const trimmed = text.trim();
  const match = trimmed.match(/^```(?:markdown|md)\s*\n([\s\S]*?)\n```$/i);
  return match ? match[1].trim() : text;
}

export default function AgentResponse({ value }) {
  if (value == null || value === '') return <div className="agent-response">No result returned.</div>;
  if (typeof value !== 'string') {
    return <div className="agent-response"><pre>{JSON.stringify(value, null, 2)}</pre></div>;
  }
  return <div className="agent-response">
    <Markdown remarkPlugins={[remarkGfm]} components={{
      a: ({ href, children }) => /^https?:\/\//i.test(href || '')
        ? <a href={href} target="_blank" rel="noreferrer">{children}</a>
        : <code>{children}</code>,
      img: ({ alt }) => <span className="response-image-label">{alt || 'Generated image'}</span>,
    }}>{unwrapMarkdownFence(value)}</Markdown>
  </div>;
}
