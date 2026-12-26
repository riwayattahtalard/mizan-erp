// Format a number as Tunisian Dinars: "1 234,567 DT" (3 decimals = millimes).
// Non-breaking-friendly space as thousands separator and comma as decimal,
// matching the Tunisian/French convention used across the app and the backend.
export const formatDT = (value: number | string | null | undefined): string => {
  const n = Number(value ?? 0)
  const safe = Number.isFinite(n) ? n : 0
  const parts = Math.abs(safe).toFixed(3).split('.')
  parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ' ')
  return `${safe < 0 ? '-' : ''}${parts[0]},${parts[1]} DT`
}

export default formatDT
