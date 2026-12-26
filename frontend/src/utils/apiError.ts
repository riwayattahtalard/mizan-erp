// Premier message lisible d'une réponse d'erreur DRF :
// { message }, { error }, { detail }, { champ: [msg] } ou { items: [{ champ: [msg] }] }.
const firstMessage = (data: unknown): string | null => {
  if (!data) return null
  if (typeof data === 'string') return data
  if (Array.isArray(data)) {
    for (const entry of data) {
      const msg = firstMessage(entry)
      if (msg) return msg
    }
    return null
  }
  if (typeof data === 'object') {
    for (const value of Object.values(data as Record<string, unknown>)) {
      const msg = firstMessage(value)
      if (msg) return msg
    }
  }
  return null
}

export const apiErrorMessage = (error: any, fallback: string): string => {
  const data = error?.response?.data
  if (typeof data === 'string' && data.trim().startsWith('<')) return fallback // page HTML (500)
  return data?.message || data?.error || data?.detail || firstMessage(data) || fallback
}
