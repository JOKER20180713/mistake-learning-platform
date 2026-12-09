// vite.config.ts
import { defineConfig, loadEnv } from 'vite';
import vue from '@vitejs/plugin-vue';
import { fileURLToPath, URL } from 'node:url';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const backend = (env.VITE_BACKEND_URL || 'http://127.0.0.1:5000').replace(/\/$/, '');
  const devPort = Number(env.VITE_DEV_PORT) || 5173;

  return {
    base: '/student/',
    plugins: [vue()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
        '@question-block-shared': fileURLToPath(new URL('../question-block-shared', import.meta.url)),
      },
    },
    server: {
      host: true,
      port: devPort,
      fs: { allow: ['..'] },
      proxy: {
        '/api': {
          target: backend,
          changeOrigin: true,
          ws: true,
        },
        '/static': {
          target: backend,
          changeOrigin: true,
        },
      },
    },
    build: {
      rollupOptions: {
        output: {
          manualChunks: {
            'vue-core': ['vue', 'vue-router', 'pinia'],
            'ant-design': ['ant-design-vue'],
            charts: ['echarts'],
            export: ['html2canvas', 'jspdf'],
          },
        },
      },
    },
  };
});
