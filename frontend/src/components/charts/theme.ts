// Palette et chrome des graphiques.
//
// Les couleurs ne sont pas choisies à l'œil : elles sont dérivées des rampes de
// la marque (turquoise, or) puis passées au validateur de palette — bande de
// clarté, plancher de chroma, séparation sous déficience de vision des
// couleurs, contraste sur le fond réel. Les deux jeux ci-dessous passent toutes
// les vérifications, en clair comme en sombre :
//
//   clair  (fond #ffffff) : ΔE adjacent min 12,6 (protanopie) / 21,6 (vision normale)
//   sombre (fond #0b1220) : ΔE adjacent min 13,9 (protanopie) / 18,3 (vision normale)
//
// Toute modification d'un hex doit repasser par le validateur. Un ordre de
// slots n'est pas cosmétique : c'est lui qui garantit que deux séries voisines
// restent distinguables.
import { useAppSelector } from '../../store'

// Ordre fixe. Une 7ᵉ série ne s'invente pas : on replie la queue dans « Autres »
// ou on éclate en petits multiples.
export const SERIES_LIGHT = [
  '#0d9488', // turquoise — la marque
  '#c98500', // or
  '#6d5ae0', // violet
  '#e0447c', // rose
  '#2f7de1', // bleu
  '#1f9e4a', // vert
]

export const SERIES_DARK = [
  '#12a898',
  '#b58a1a',
  '#8272e0',
  '#d94e80',
  '#4585dd',
  '#2d9750',
]

// Rampe ordinale de l'ancienneté des créances : une seule teinte, du clair au
// foncé. Plus c'est vieux, plus c'est sombre — l'ordre porte le sens, pas la
// teinte. Le pas le plus clair reste au-dessus de 2:1 sur son fond.
export const AGING_LIGHT = ['#dbaa55', '#c68f2c', '#ab7115', '#8b550c', '#6b3d06']
export const AGING_DARK = ['#eac57f', '#d2a552', '#b38334', '#8f6220', '#6b4610']

// États. Réservés : jamais réutilisés comme couleur de série.
export const STATUS = {
  good: '#0ca30c',
  warning: '#fab219',
  serious: '#ec835a',
  critical: '#d03b3b',
}

const CHROME_LIGHT = {
  surface: '#ffffff',
  grid: '#e4ecf7',   // mist-100
  axis: '#b1bfd4',   // mist-300
  text: '#5d6b83',   // mist-600
  strong: '#0b1220', // ink-850
}

const CHROME_DARK = {
  surface: '#0b1220',
  grid: '#182339',   // ink-700
  axis: '#24314c',   // ink-600
  text: '#b1bfd4',   // mist-300
  strong: '#f4f8fd', // mist-50
}

export interface ChartTheme {
  dark: boolean
  series: string[]
  aging: string[]
  status: typeof STATUS
  surface: string
  grid: string
  axis: string
  text: string
  strong: string
  /** Style d'infobulle recharts, aligné sur les cartes de l'application. */
  tooltip: Record<string, any>
  /** Axes discrets : la donnée doit primer sur la grille. */
  axisProps: Record<string, any>
}

export const useChartTheme = (): ChartTheme => {
  const dark = useAppSelector((state) => state.ui.theme) === 'dark'
  const chrome = dark ? CHROME_DARK : CHROME_LIGHT

  return {
    dark,
    series: dark ? SERIES_DARK : SERIES_LIGHT,
    aging: dark ? AGING_DARK : AGING_LIGHT,
    status: STATUS,
    ...chrome,
    tooltip: {
      contentStyle: {
        background: chrome.surface,
        border: `1px solid ${chrome.grid}`,
        borderRadius: 10,
        boxShadow: '0 4px 14px rgba(11, 18, 32, 0.10)',
        fontSize: 12,
        padding: '8px 10px',
      },
      labelStyle: { color: chrome.strong, fontWeight: 600, marginBottom: 4 },
      itemStyle: { color: chrome.text, padding: 0 },
      cursor: { fill: chrome.grid, fillOpacity: dark ? 0.35 : 0.6 },
    },
    axisProps: {
      tick: { fill: chrome.text, fontSize: 11 },
      tickLine: false,
      axisLine: { stroke: chrome.axis },
    },
  }
}
