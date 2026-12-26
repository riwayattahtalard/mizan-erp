import { afterEach } from 'vitest'
import '@testing-library/jest-dom/vitest'

// Sans les globals vitest, testing-library ne peut pas enregistrer son
// auto-cleanup : on démonte explicitement les composants entre les tests.
afterEach(async () => {
  const { cleanup } = await import('@testing-library/react')
  cleanup()
})
