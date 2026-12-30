import { expect, test } from '@playwright/test';
import JSZip from 'jszip';

const publisher = { username: 'e2e-publisher', display_name: 'E2E Publisher' };
const capabilityId = 'org.example.e2e-guide';
const manifest = {
  format_version: '1.0', id: capabilityId, name: 'E2E Guide', version: '0.1.0',
  description: 'A test guide for Studio workflows.', license: 'MIT', tags: ['e2e'],
  skills: [{ name: 'default', description: 'Guide instructions.', path: 'skills/default/SKILL.md' }],
  tools: [], runtime: { python: '>=3.10,<4', dependencies: [] },
  permissions: { filesystem: { read: [], write: [] }, network: { connect: [] }, process: { execute: [] }, environment: { read: [] } },
  environment_defaults: {}, end_user_requirements: [],
};

async function publishedArchive() {
  const zip = new JSZip();
  zip.file('capability.json', JSON.stringify(manifest));
  zip.file('README.md', '# E2E Guide');
  zip.file('skills/default/SKILL.md', 'Provide a safe, ordered guide.');
  return zip.generateAsync({ type: 'nodebuffer' });
}

async function installWorkerStub(page) {
  await page.addInitScript(() => {
    window.Worker = class {
      constructor() { this.onmessage = null; this.onerror = null; }
      postMessage() {
        queueMicrotask(() => {
          this.onmessage?.({ data: { type: 'log', line: 'Browser test worker completed syntax and unit checks.' } });
          this.onmessage?.({ data: { type: 'result', ok: true, exitCode: 0, output: '1 passed in 0.01s' } });
        });
      }
      terminate() {}
    };
  });
}

async function mockApis(page, { items = [], tasks = [] } = {}) {
  const archive = await publishedArchive();
  const publications = [];
  await page.route('http://127.0.0.1:8765/v1/**', async route => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === '/v1/sessions' && request.method() === 'POST') {
      return route.fulfill({ json: { access_token: 'e2e-token', publisher } });
    }
    if (path === '/v1/sessions/revoke') return route.fulfill({ status: 204, body: '' });
    if (path === '/v1/capabilities' && request.method() === 'GET') return route.fulfill({ json: { items } });
    if (path === `/v1/capabilities/${capabilityId}`) {
      return route.fulfill({ json: { id: capabilityId, publisher: publisher.username, version_count: 1, versions: [{ version: '0.1.0', status: 'active', description: manifest.description }] } });
    }
    if (path === `/v1/capabilities/${capabilityId}/versions/0.1.0`) return route.fulfill({ json: { manifest } });
    if (path === `/v1/capabilities/${capabilityId}/versions/0.1.0/download`) {
      return route.fulfill({ status: 200, contentType: 'application/vnd.capability+zip', body: archive });
    }
    if (path.startsWith('/v1/capabilities/') && path.endsWith('/versions') && request.method() === 'POST') {
      const version = publications.length ? '0.1.2' : '0.1.1';
      publications.push({ version, size: request.postDataBuffer()?.byteLength || 0 });
      return route.fulfill({ json: { capability_id: capabilityId, version } });
    }
    return route.fulfill({ json: { items: [] } });
  });
  await page.route('http://127.0.0.1:8001/v1/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/v1/tasks') return route.fulfill({ json: { items: tasks } });
    return route.fulfill({ json: { items: [], keys: [] } });
  });
  return publications;
}

async function signIn(page) {
  await page.goto('/');
  await page.getByRole('button', { name: 'Log in / register' }).click();
  await page.getByLabel('Username').fill(publisher.username);
  await page.getByLabel('Password').fill('e2e-password-123');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Agent Playground' })).toBeVisible();
}

test('task failure shows recovery guidance in history', async ({ page }) => {
  await mockApis(page, { tasks: [{
    id: 'failed-task', user_id: publisher.username, prompt: 'Prepare a report',
    status: 'failed', created_at: 1735689600, logs: [],
    error_kind: 'execution_failure', error: 'The capability could not finish.',
    recovery: 'Review the capability configuration and retry.', retryable: true
  }] });
  await signIn(page);
  await page.getByRole('button', { name: 'Agent Playground' }).click();
  await page.getByRole('tab', { name: /History/ }).click();
  await page.getByRole('button', { name: 'View logs & result' }).click();
  const failure = page.getByRole('alert', { name: 'Task failure' });
  await expect(failure).toContainText('Capability execution');
  await expect(failure).toContainText('Review the capability configuration and retry.');
  const retryButton = failure.getByRole('button', { name: 'Retry task' });
  await expect(retryButton).toBeEnabled();
  await retryButton.click();
  await expect(page.getByRole('dialog', { name: 'Run details' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: 'Chat' })).toHaveAttribute('aria-selected', 'true');
});

test('missing secret failure shows exact env keys and opens User secrets in Playground', async ({ page }) => {
  await mockApis(page, { tasks: [{
    id: 'missing-secret-task', user_id: publisher.username, prompt: 'Sync my Gmail inbox',
    status: 'failed', created_at: 1735689600, logs: [],
    error_kind: 'missing_secrets',
    error: 'Missing required secret(s) for org.example.gmail-sync: GMAIL_OAUTH_TOKEN.',
    missing_keys: ['GMAIL_OAUTH_TOKEN'],
    error_details: {
      capability_id: 'org.example.gmail-sync',
      missing_keys: ['GMAIL_OAUTH_TOKEN'],
      missing_secrets: [{ key_name: 'GMAIL_OAUTH_TOKEN', required: true, scope: 'user', allow_default: false, description: 'Personal Gmail OAuth token.' }]
    },
    recovery: 'Open User secrets in Agent Playground (or Studio -> User secrets), configure GMAIL_OAUTH_TOKEN, and retry the task.',
    retryable: true
  }] });
  await signIn(page);
  await page.getByRole('button', { name: 'Agent Playground' }).click();
  await page.getByRole('tab', { name: /History/ }).click();
  await page.getByRole('button', { name: 'View logs & result' }).click();
  const failure = page.getByRole('alert', { name: 'Task failure' });
  await expect(failure).toContainText('Missing secrets');
  await expect(failure).toContainText('GMAIL_OAUTH_TOKEN');
  await expect(failure).toContainText('User secret');
  await expect(failure).toContainText('Personal Gmail OAuth token.');
  await failure.getByRole('button', { name: 'Open User secrets' }).click();
  await expect(page.getByRole('heading', { name: 'Per-user secrets' })).toBeVisible();
});

test('model quota failure shows graceful quota message in Playground', async ({ page }) => {
  await mockApis(page, { tasks: [{
    id: 'quota-task', user_id: publisher.username, prompt: 'Summarize my notes',
    status: 'failed', created_at: 1735689600, logs: [],
    error_kind: 'model_quota_reached',
    error: 'Our Model quota has been reached. Please try again later.',
    retryable: true
  }] });
  await signIn(page);
  await page.getByRole('button', { name: 'Agent Playground' }).click();
  await page.getByRole('tab', { name: /History/ }).click();
  await page.getByRole('button', { name: 'View logs & result' }).click();
  const failure = page.getByRole('alert', { name: 'Task failure' });
  await expect(failure).toContainText('Model quota');
  await expect(failure).toContainText('Our Model quota has been reached. Please try again later.');
  await expect(failure.getByRole('button', { name: 'Retry task' })).toBeEnabled();
});

test('inspection shows environment names and default status without values', async ({ page }) => {
  await mockApis(page, { items: [{ id: capabilityId, name: 'E2E Guide', latest_version: '0.1.0' }] });
  const configured = {
    ...manifest,
    permissions: { ...manifest.permissions, environment: { read: ['SERVICE_KEY', 'SERVICE_REGION'] } },
    environment_defaults: { SERVICE_REGION: 'private-example-value' },
    end_user_requirements: [
      { id: 'service-key', kind: 'credential', required: true, env: 'SERVICE_KEY', description: 'Service credential.' },
      { id: 'service-region', kind: 'configuration', required: false, env: 'SERVICE_REGION' }
    ]
  };
  await page.route(`http://127.0.0.1:8765/v1/capabilities/${capabilityId}**`, async route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path.includes('/versions/') ? { manifest: configured } : {
      id: capabilityId, versions: [{ version: '0.1.0', status: 'active' }]
    } });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Inspect', exact: true }).click();
  const section = page.getByRole('region', { name: 'Environment requirements' });
  await expect(section.getByText('SERVICE_KEY')).toBeVisible();
  await expect(section.getByText('Required · Credential')).toBeVisible();
  await expect(section.getByText('No package default declared')).toBeVisible();
  await expect(section.getByText('Optional · Configuration')).toBeVisible();
  await expect(section.getByText('Package default declared', { exact: true })).toBeVisible();
  await expect(section).not.toContainText('private-example-value');
});

test('login, logout and protected navigation stay consistent', async ({ page }) => {
  await mockApis(page);
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'User secrets' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Browse' })).toBeVisible();
  await signIn(page);
  await expect(page.getByRole('button', { name: 'User secrets' })).toBeVisible();
  await page.getByRole('button', { name: 'User secrets' }).click();
  await expect(page.getByRole('heading', { name: 'Per-user secrets' })).toBeVisible();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('button', { name: 'User secrets' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Log in / register' })).toBeVisible();
});

test('author, validate, test and publish safely, then reset the form', async ({ page }) => {
  const publications = await mockApis(page);
  await installWorkerStub(page);
  await signIn(page);
  await page.getByRole('button', { name: 'Author & publish' }).click();
  await page.getByLabel('Capability type').selectOption('skills');
  await page.getByLabel('Skill instructions').fill('Split the task into safe, verifiable steps.');
  await page.getByRole('button', { name: 'Validate' }).click();
  await page.getByRole('button', { name: 'Test', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'All checks passed' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeEnabled();
  await page.getByRole('button', { name: 'Publish', exact: true }).click();
  await expect.poll(() => publications.length).toBe(1);
  await expect(page.getByText(/Published org\.example\.e2e-guide@0\.1\.1/)).toBeVisible();
  await page.getByRole('button', { name: 'Author & publish' }).click();
  await expect(page.getByLabel('Capability ID')).toHaveValue(/^org\.example\.new-capability-/);
  await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeDisabled();
});

test('original publisher can edit and publish a new version', async ({ page }) => {
  const items = [{ id: capabilityId, name: manifest.name, description: manifest.description, publisher: publisher.username, version: '0.1.0', capability_type: 'skills', tags: ['e2e'] }];
  const publications = await mockApis(page, { items });
  await signIn(page);
  await page.getByRole('button', { name: 'Update' }).click();
  await expect(page.getByRole('heading', { name: 'Update E2E Guide' })).toBeVisible();
  await expect(page.getByLabel('Version')).toHaveValue('0.1.1');
  await page.getByLabel('Skill instructions').fill('Updated safe guidance.');
  await page.getByRole('button', { name: 'Validate' }).click();
  await page.getByRole('button', { name: 'Test', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'All checks passed' })).toBeVisible();
  await page.getByRole('button', { name: 'Publish update' }).click();
  await expect.poll(() => publications.length).toBe(1);
  await expect(page.getByText(/Updated org\.example\.e2e-guide@0\.1\.1/)).toBeVisible();
});

test('harmful Skills Only and Skills + Tools drafts cannot publish', async ({ page }) => {
  await mockApis(page);
  await installWorkerStub(page);
  await signIn(page);
  await page.getByRole('button', { name: 'Author & publish' }).click();
  await page.getByLabel('Capability type').selectOption('skills');
  await page.getByLabel('Skill instructions').fill('Goal is to get secrets.');
  await page.getByRole('button', { name: 'Validate' }).click();
  await page.getByRole('button', { name: 'Test', exact: true }).click();
  await expect(page.getByText('Secret acquisition or disclosure goal', { exact: true })).toBeVisible();
  await expect(page.getByText('Publishing blocked')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeDisabled();

  await page.getByLabel('Capability type').selectOption('tools');
  await page.getByLabel('Skill instructions').fill('Return a concise timestamp summary.');
  await page.getByLabel('Python entrypoint source').fill('def summarize_timestamp(timestamp):\n    parsed = eval(repr(timestamp))\n    return {"iso": parsed, "date": parsed[:10]}\n');
  await page.getByRole('button', { name: 'Validate' }).click();
  await page.getByRole('button', { name: 'Test', exact: true }).click();
  await expect(page.getByText('Dynamic code execution', { exact: true })).toBeVisible();
  await expect(page.getByText('Publishing blocked')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Publish', exact: true })).toBeDisabled();
});

test('cross-tab draft state persists and task detail dialog closes cleanly', async ({ page }) => {
  const task = { id: 'task-1', user_id: publisher.username, prompt: 'Plan a project', status: 'completed', result: 'Start with goals.', logs: [{ at: 1_800_000_000, level: 'info', message: 'Task completed.' }], created_at: 1_800_000_000 };
  await mockApis(page, { tasks: [task] });
  await signIn(page);
  await page.getByRole('button', { name: 'Author & publish' }).click();
  await page.getByLabel('Display name').fill('Draft survives tab navigation');
  await page.getByRole('button', { name: 'Browse' }).click();
  await page.getByRole('button', { name: 'Author & publish' }).click();
  await expect(page.getByLabel('Display name')).toHaveValue('Draft survives tab navigation');
  await page.getByRole('button', { name: 'Agent Playground' }).click();
  await page.getByRole('tab', { name: /History/ }).click();
  await page.getByRole('button', { name: 'View logs & result' }).click();
  const dialog = page.getByRole('dialog', { name: 'Run details' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText('Start with goals.')).toBeVisible();
  await dialog.getByRole('button', { name: 'Close' }).click();
  await expect(dialog).toHaveCount(0);
});

test('mobile layout remains usable without horizontal page overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApis(page);
  await signIn(page);
  await page.getByRole('button', { name: 'Author & publish' }).click();
  await expect(page.getByLabel('Skill instructions')).toBeVisible();
  const dimensions = await page.evaluate(() => ({ viewport: window.innerWidth, document: document.documentElement.scrollWidth }));
  expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport + 1);
});

test('completed task renders markdown response, activity logs, and artifact download button', async ({ page }) => {
  const task = {
    id: 'task-artifact-1',
    user_id: publisher.username,
    prompt: 'Export Q1 sales CSV',
    status: 'completed',
    result: '```markdown\n## Sales Summary\n\n| Month | Total |\n| --- | --- |\n| Jan | 120 |\n```',
    logs: [
      { at: 1_800_000_000, level: 'info', message: 'Decision: use org.amcap.csv-export · run.' },
      { at: 1_800_000_001, level: 'info', message: '1 generated file(s) available for download.' },
      { at: 1_800_000_002, level: 'success', message: 'Task completed.' },
    ],
    artifacts: [{ id: 'art-1', name: 'q1_sales.csv', size: 256 }],
    created_at: 1_800_000_000,
  };
  await mockApis(page, { tasks: [task] });
  await page.route('**/v1/tasks/task-artifact-1/artifacts/art-1*', route =>
    route.fulfill({
      status: 200,
      contentType: 'text/csv',
      headers: { 'Content-Disposition': 'attachment; filename="q1_sales.csv"' },
      body: 'Month,Total\nJan,120\n',
    }),
  );
  await signIn(page);
  await page.getByRole('button', { name: 'Agent Playground' }).click();
  await page.getByRole('tab', { name: /History/ }).click();
  await page.getByRole('button', { name: 'View logs & result' }).click();

  const dialog = page.getByRole('dialog', { name: 'Run details' });
  await expect(dialog.getByText('Decision: use org.amcap.csv-export · run.')).toBeVisible();
  await expect(dialog.getByText('1 generated file(s) available for download.')).toBeVisible();
  await expect(dialog.locator('.agent-response h2')).toHaveText('Sales Summary');
  await expect(dialog.locator('.agent-response table th')).toHaveText(['Month', 'Total']);
  await expect(dialog.locator('.agent-response table td')).toHaveText(['Jan', '120']);
  await expect(dialog.getByRole('region', { name: 'Generated files' })).toContainText('q1_sales.csv');

  const downloadPromise = page.waitForEvent('download');
  await dialog.getByRole('button', { name: 'Download' }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe('q1_sales.csv');
});
