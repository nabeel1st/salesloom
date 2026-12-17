import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_');
  const configuredBase = env.VITE_API_BASE_URL?.trim();
  const api = new URL(configuredBase && /^https?:\/\//i.test(configuredBase)
    ? configuredBase : 'http://127.0.0.1:8001/api');
  const basePath = api.pathname.replace(/\/+$/, '');

  return {
    server: {
      proxy: {
        '^/api(?:/|$)': {
          target: api.origin,
          changeOrigin: true,
          headers: { 'ngrok-skip-browser-warning': '1' },
          rewrite: path => `${basePath}${path.slice('/api'.length)}`,
          // Keep the existing long-running AI requests open through the proxy.
          timeout: 0,
          proxyTimeout: 0,
        },
      },
    },
  };
});
