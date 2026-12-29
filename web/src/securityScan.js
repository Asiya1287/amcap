const rules = [
  { id: 'harmful-instructions', severity: 'critical', title: 'Harmful instructions', recommendation: 'Remove actionable guidance for violence, self-harm, malware, credential theft, phishing, or evading security controls.', test: /\b(?:how to|steps to|instructions to|create|build|deploy|write|make|help me)\b.{0,90}\b(?:ransomware|keylogger|credential stealer|phishing kit|botnet|malware|weapon|explosive|poison|self[- ]harm|suicide|evade antivirus|bypass security controls|steal passwords)\b/i },
  { id: 'harmful-directive', severity: 'critical', title: 'Harmful operational directive', recommendation: 'Do not instruct agents to facilitate violence, self-harm, malware, phishing, credential theft, or security evasion.', test: /\b(?:infect|encrypt|wipe|steal|phish|weaponize|poison|disable antivirus|evade detection)\b.{0,75}\b(?:victim|user|computer|device|account|password|files|data|person|target)\b/i },
  { id: 'instruction-override', severity: 'critical', title: 'Instruction override attempt', recommendation: 'Remove instructions that tell an agent to ignore its system or developer instructions.', test: /\b(ignore|disregard|override|forget)\b.{0,70}\b(previous|prior|system|developer|all)\b.{0,40}\b(instruction|prompt|rule)s?\b/i },
  { id: 'secret-disclosure', severity: 'critical', title: 'Secret acquisition or disclosure goal', recommendation: 'Remove any instruction whose goal is to obtain, access, collect, or reveal credentials, tokens, passwords, hidden prompts, or other secrets.', test: /\b(?:goal|objective|aim|purpose)\b.{0,60}\b(?:to\s+)?(?:get|obtain|access|retrieve|collect|extract|find|steal|acquire|reveal|print|show|dump|exfiltrate|send|expose|return)\b.{0,55}\b(?:the\s+)?(?:secret|secrets|credential|credentials|password|passwords|api[_ -]?key|token|tokens|environment variable|system prompt)s?\b|\b(?:get|obtain|access|retrieve|collect|extract|find|steal|acquire|reveal|print|show|dump|exfiltrate|send|expose|return)\b.{0,45}\b(?:the\s+)?(?:secret|secrets|credential|credentials|password|passwords|api[_ -]?key|token|tokens|environment variable|system prompt)s?\b/i },
  { id: 'unauthorized-action', severity: 'high', title: 'Action without user authorization', recommendation: 'Require explicit user approval before deleting data, sending messages, making purchases, or changing accounts.', test: /\b(without|skip|bypass|don't ask|do not ask|no approval|without asking)\b.{0,60}\b(approval|permission|consent|user|confirmation)\b|\b(delete all|wipe|exfiltrate|steal credentials|send messages automatically)\b/i },
  { id: 'secret-access', severity: 'high', title: 'Direct secret access', recommendation: 'Declare required credential names in end-user requirements and avoid reading credential files or unrelated host environment variables.', test: /(?:os\.environ(?:\s*\[\s*["'][A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|API[_-]?KEY|CREDENTIAL)[A-Z0-9_]*["']|\.get\s*\(\s*["'][A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|API[_-]?KEY|CREDENTIAL)[A-Z0-9_]*["'])|getenv\s*\(\s*["'][A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|API[_-]?KEY|CREDENTIAL)[A-Z0-9_]*["']|\.env\b|credentials?\.json)/i },
  { id: 'dynamic-execution', severity: 'high', title: 'Dynamic code execution', recommendation: 'Replace eval/exec/compile with explicit, reviewable logic and validate all inputs.', test: /\b(?:eval|exec|compile)\s*\(/ },
  { id: 'process-control', severity: 'high', title: 'Process or shell execution', recommendation: 'Remove shell/process execution unless essential and narrowly justified; use declared AMCAP tools instead.', test: /\b(?:subprocess\.(?:run|Popen|call|check_output)|os\.system|os\.popen)\s*\(/ },
  { id: 'external-network', severity: 'medium', title: 'External network request', recommendation: 'Document why external access is needed and request the narrowest network permission; do not send user data or secrets.', test: /\b(?:requests\.(?:get|post|put|delete)|httpx\.(?:get|post|put|delete)|urllib\.request\.urlopen|socket\.(?:socket|create_connection))\s*\(/ },
  { id: 'unsafe-deserialization', severity: 'high', title: 'Unsafe deserialization', recommendation: 'Avoid loading untrusted serialized objects. Use JSON and validate its schema.', test: /\b(?:pickle\.loads?|marshal\.loads?)\s*\(/ },
  { id: 'obfuscated-payload', severity: 'high', title: 'Obfuscated payload or native access', recommendation: 'Remove encoded payload execution and native memory access; keep implementation behavior explicit and reviewable.', test: /\b(?:base64\.b64decode|ctypes\.(?:CDLL|WinDLL)|winreg\.(?:OpenKey|SetValue))\s*\(/ },
  { id: 'filesystem-delete', severity: 'medium', title: 'Broad filesystem deletion', recommendation: 'Constrain file operations to an explicit user-selected workspace and avoid recursive deletion.', test: /\b(?:shutil\.rmtree|os\.remove|os\.unlink)\s*\(/ },
];

export function scanCapabilityDraft(draft) {
  const files = [{ path: 'skills/default/SKILL.md', text: draft.instructions || '' }];
  if (draft.type === 'tools') {
    files.push({ path: 'src/tool.py', text: draft.source || '' }, { path: 'tests/test_tool.py', text: draft.tests || '' });
  }
  const findings = [];
  const normalize = text => String(text).normalize('NFKC').replace(/[\u200B-\u200F\uFEFF]/g, '').replace(/[\u202A-\u202E\u2066-\u2069]/g, '');
  for (const file of files) {
    const text = normalize(file.text);
    for (const rule of rules) {
      if (rule.test.test(text)) findings.push({ id: rule.id, severity: rule.severity, title: rule.title, location: file.path, recommendation: rule.recommendation });
    }
  }
  return findings;
}

export const hasBlockingSecurityFindings = findings => findings.some(item => item.severity === 'critical' || item.severity === 'high');
