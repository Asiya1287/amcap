import { loadPyodide, version } from 'pyodide';

self.onmessage = async ({ data }) => {
  const output = [];
  const log = (value) => {
    const line = String(value);
    output.push(line);
    self.postMessage({ type: 'log', line });
  };
  try {
    log('Starting isolated Python runtime…');
    const pyodide = await loadPyodide({
      indexURL: `https://cdn.jsdelivr.net/pyodide/v${version}/full/`,
      stdout: log,
      stderr: log,
    });
    log('Python runtime ready. Loading test runner…');
    await pyodide.loadPackage('micropip');
    const dependencies = [...new Set([...(data.dependencies || []), 'pytest'])];
    if (dependencies.length) {
      log(`Installing Python packages: ${dependencies.join(', ')}`);
      pyodide.globals.set('package_dependencies', dependencies);
      await pyodide.runPythonAsync('import micropip\nawait micropip.install(package_dependencies)');
    }
    pyodide.FS.mkdirTree('/capability/src');
    pyodide.FS.mkdirTree('/capability/tests');
    pyodide.FS.writeFile('/capability/src/tool.py', data.source);
    pyodide.FS.writeFile('/capability/tests/test_tool.py', data.tests);
    pyodide.globals.set('studio_defaults_json', JSON.stringify(data.defaults || {}));
    log('Checking Python syntax…');
    await pyodide.runPythonAsync(`import os, sys
import json
sys.path.insert(0, '/capability')
for _key, _value in json.loads(studio_defaults_json).items():
    os.environ[str(_key)] = str(_value)
for _path in ['/capability/src/tool.py', '/capability/tests/test_tool.py']:
    with open(_path, encoding='utf-8') as _file:
        compile(_file.read(), _path, 'exec')
print('Python syntax checks passed.')`);
    const result = await pyodide.runPythonAsync(`import pytest
int(pytest.main(['-q', '/capability/tests']))`);
    const code = result.toJs ? result.toJs() : Number(result);
    self.postMessage({ type: 'result', ok: code === 0, output: output.join('\n'), exitCode: code });
  } catch (error) {
    log(`Error: ${error?.message || error}`);
    self.postMessage({ type: 'result', ok: false, output: output.join('\n'), exitCode: 1 });
  }
};
