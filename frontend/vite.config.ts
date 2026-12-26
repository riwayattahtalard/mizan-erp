import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: '0.0.0.0',
    port: 3000,
    proxy: {
      // Cibler « /api/v1 » et non « /api » : toute l'API vit sous /api/v1, et
      // le préfixe court masquait la page « API et webhooks » de l'application
      // (route /api) — elle répondait 404 à l'ouverture directe ou au
      // rechargement, alors qu'elle s'affichait par navigation interne.
      '/api/v1': {
        target: 'http://backend:8000',
        changeOrigin: true,
        secure: false,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
  },
})