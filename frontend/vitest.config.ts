import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    // jsdom partout : les composants en ont besoin, et les slices/services
    // s'appuient sur `localStorage` et `window.location`. Seuls les utilitaires
    // purs pourraient tourner en node, ça ne vaut pas une liste à maintenir.
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['src/test/setup.ts'],
  },
})
