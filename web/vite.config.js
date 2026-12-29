import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'CAP_WEB_');
  const port = Number(env.CAP_WEB_DEV_PORT || 5173);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error('CAP_WEB_DEV_PORT must be an integer between 1 and 65535');
  }
  return {
    plugins: [react()],
    optimizeDeps: { exclude: ['pyodide'] },
    server: { host: env.CAP_WEB_DEV_HOST || '127.0.0.1', port, strictPort: true },
  };
});
