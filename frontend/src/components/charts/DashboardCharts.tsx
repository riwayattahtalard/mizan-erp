import React from 'react'
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line,
  ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'

import ChartCard, { Headline } from './ChartCard'
import { useChartTheme } from './theme'
import { formatDT } from '../../utils/currency'

/**
 * Les graphiques du tableau de bord.
 *
 * Chaque forme est choisie par le travail que le lecteur doit faire, pas par
 * goût : une évolution se lit en aire, une composition en barre empilée, une
 * ancienneté en colonnes ordonnées, une prévision en barres signées avec sa
 * courbe de cumul. Aucun double axe nulle part — deux échelles sur un même
 * graphique est la première cause de lecture fausse.
 */

// Abrège les montants sur les axes : « 1 200 000 DT » sur une graduation rend
// l'axe illisible et vole la place au graphique.
const compact = (value: number) => {
  const n = Number(value) || 0
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (Math.abs(n) >= 1_000) return `${Math.round(n / 1_000)}k`
  return String(Math.round(n))
}

// ---------------------------------------------------------------------------
// Chiffre d'affaires — une seule série dans le temps : aire, pas de légende
// (le titre nomme déjà la série).
// ---------------------------------------------------------------------------
export const RevenueTrendChart: React.FC<{ data: any[]; loading?: boolean }> = ({
  data = [], loading,
}) => {
  const theme = useChartTheme()
  const rows = data.map((row) => ({ ...row, amount: Number(row.amount) || 0 }))
  const total = rows.reduce((sum, row) => sum + row.amount, 0)
  const last = rows[rows.length - 1]?.amount ?? 0
  const previous = rows[rows.length - 2]?.amount ?? 0
  const delta = previous ? ((last - previous) / previous) * 100 : null

  return (
    <ChartCard
      title="Chiffre d'affaires facturé"
      subtitle="Six derniers mois. Le dernier point est le mois en cours, donc encore incomplet."
      headline={
        <Headline
          value={formatDT(total)}
          label={delta === null ? 'sur la période'
            : `${delta >= 0 ? '+' : ''}${delta.toFixed(0)} % vs mois précédent`}
        />
      }
      loading={loading}
      empty={rows.length === 0}
    >
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={rows} margin={{ top: 8, right: 16, left: 4, bottom: 0 }}>
          <defs>
            <linearGradient id="mizan-revenue" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={theme.series[0]} stopOpacity={0.28} />
              <stop offset="100%" stopColor={theme.series[0]} stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke={theme.grid} strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="month" {...theme.axisProps} />
          <YAxis tickFormatter={compact} width={48} {...theme.axisProps} />
          <Tooltip
            {...theme.tooltip}
            formatter={(value: any) => [formatDT(value), "Chiffre d'affaires"]}
          />
          <Area
            type="monotone" dataKey="amount" stroke={theme.series[0]} strokeWidth={2}
            fill="url(#mizan-revenue)"
            dot={{ r: 0 }}
            activeDot={{ r: 4, strokeWidth: 2, stroke: theme.surface }}
          />
        </AreaChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

// ---------------------------------------------------------------------------
// Trésorerie prévisionnelle — le net hebdomadaire est signé (au-dessus ou en
// dessous de zéro), la courbe porte le cumul. Même unité, donc un seul axe.
// ---------------------------------------------------------------------------
export const CashflowChart: React.FC<{ data: any; loading?: boolean }> = ({ data, loading }) => {
  const theme = useChartTheme()
  const rows = (data?.series ?? []).map((row: any) => ({
    label: row.label,
    net: Number(row.net) || 0,
    cumulative: Number(row.cumulative) || 0,
    inflow: Number(row.inflow) || 0,
    outflow: Number(row.outflow) || 0,
  }))
  const forecast = Number(data?.net_forecast ?? 0)
  const lowest = rows.reduce(
    (min: number, row: any) => Math.min(min, row.cumulative), Number.POSITIVE_INFINITY,
  )
  const goesNegative = rows.length > 0 && lowest < 0

  return (
    <ChartCard
      title="Trésorerie prévisionnelle"
      subtitle={goesNegative
        ? "La courbe de cumul passe sous zéro sur l'horizon : le trou est là, pas à la fin."
        : "Encaissements attendus moins décaissements, semaine par semaine. La courbe cumule."}
      headline={
        <Headline
          value={formatDT(forecast)}
          label="net attendu sur 12 semaines"
          tone={forecast < 0 ? 'critical' : goesNegative ? 'warning' : 'good'}
        />
      }
      loading={loading}
      empty={rows.length === 0}
    >
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={rows} margin={{ top: 8, right: 16, left: 4, bottom: 0 }}>
          <CartesianGrid stroke={theme.grid} strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="label" {...theme.axisProps} />
          <YAxis tickFormatter={compact} width={48} {...theme.axisProps} />
          <Tooltip
            {...theme.tooltip}
            formatter={(value: any, name: any) => [
              formatDT(value),
              name === 'net' ? 'Net de la semaine' : 'Cumul',
            ]}
          />
          <ReferenceLine y={0} stroke={theme.axis} strokeWidth={1} />
          <Bar dataKey="net" radius={[4, 4, 0, 0]} maxBarSize={22}>
            {rows.map((row: any, index: number) => (
              // La couleur porte le signe, pas l'identité : vert au-dessus de
              // zéro, rouge en dessous. C'est un encodage divergent, pas une
              // série catégorielle.
              <Cell
                key={index}
                fill={row.net >= 0 ? theme.series[0] : theme.status.critical}
              />
            ))}
          </Bar>
          <Line
            type="monotone" dataKey="cumulative" stroke={theme.series[2]} strokeWidth={2}
            dot={false} activeDot={{ r: 4, strokeWidth: 2, stroke: theme.surface }}
          />
        </ComposedChart>
      </ResponsiveContainer>

      <div className="flex items-center justify-center gap-5 pb-1 pt-2 text-[11px] text-mist-600 dark:text-mist-500">
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm" style={{ background: theme.series[0] }} />
          Semaine excédentaire
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm" style={{ background: theme.status.critical }} />
          Semaine déficitaire
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-0.5 w-4 rounded-full" style={{ background: theme.series[2] }} />
          Cumul
        </span>
      </div>
    </ChartCard>
  )
}

// ---------------------------------------------------------------------------
// Balance âgée — échelle ordonnée : une seule teinte, du clair au foncé. Plus
// c'est vieux, plus c'est sombre ; la teinte ne change pas de sens en route.
// ---------------------------------------------------------------------------
const AGING_LABELS: Record<string, string> = {
  not_due: 'Non échu',
  d0_30: '0–30 j',
  d31_60: '31–60 j',
  d61_90: '61–90 j',
  d90_plus: '+ de 90 j',
}

export const AgingChart: React.FC<{ data: any; loading?: boolean }> = ({ data, loading }) => {
  const theme = useChartTheme()
  const totals = data?.totals ?? {}
  const rows = ['not_due', 'd0_30', 'd31_60', 'd61_90', 'd90_plus'].map((key, index) => ({
    key,
    label: AGING_LABELS[key],
    amount: Number(totals[key]) || 0,
    color: theme.aging[index],
  }))
  const overdue = rows.slice(1).reduce((sum, row) => sum + row.amount, 0)
  const worst = rows[4].amount

  return (
    <ChartCard
      title="Ancienneté des créances"
      subtitle="Ce que vos clients doivent, par tranche de retard. À droite, ce qui devient difficile à recouvrer."
      headline={
        <Headline
          value={formatDT(overdue)}
          label="échu, tous retards confondus"
          tone={worst > 0 ? 'critical' : overdue > 0 ? 'warning' : 'good'}
        />
      }
      loading={loading}
      empty={rows.every((row) => row.amount === 0)}
      emptyLabel="Aucune créance en cours. Rien à recouvrer."
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 16, right: 16, left: 4, bottom: 0 }}>
          <CartesianGrid stroke={theme.grid} strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="label" {...theme.axisProps} />
          <YAxis tickFormatter={compact} width={48} {...theme.axisProps} />
          <Tooltip {...theme.tooltip} formatter={(value: any) => [formatDT(value), 'Encours']} />
          <Bar dataKey="amount" radius={[4, 4, 0, 0]} maxBarSize={54}>
            {rows.map((row) => (
              <Cell key={row.key} fill={row.color} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

// ---------------------------------------------------------------------------
// Statut des factures — part-à-tout. Une barre empilée horizontale, pas un
// camembert : comparer des parts proches sur des angles est illisible, et
// l'empilement horizontal laisse la place aux libellés.
// ---------------------------------------------------------------------------
const STATUS_ORDER = ['draft', 'open', 'partially_paid', 'overdue', 'paid', 'cancelled']

const STATUS_LABELS: Record<string, string> = {
  draft: 'Brouillons',
  open: 'À encaisser',
  partially_paid: 'Partiellement payées',
  overdue: 'En retard',
  paid: 'Payées',
  cancelled: 'Annulées',
}

export const InvoiceStatusChart: React.FC<{ data: any[]; loading?: boolean }> = ({
  data = [], loading,
}) => {
  const theme = useChartTheme()

  // La couleur suit le statut, jamais son rang : filtrer un statut ne doit pas
  // repeindre les survivants.
  const colorFor = (statusKey: string) => {
    if (statusKey === 'overdue') return theme.status.critical
    if (statusKey === 'paid') return theme.series[0]
    const index = STATUS_ORDER.indexOf(statusKey)
    return theme.series[(index >= 0 ? index : 0) % theme.series.length]
  }

  const rows = data
    .map((row: any) => ({
      key: row.status ?? String(row.name || '').toLowerCase().replace(/ /g, '_'),
      value: Number(row.value) || 0,
    }))
    .filter((row) => row.value > 0)
    .sort((a, b) => STATUS_ORDER.indexOf(a.key) - STATUS_ORDER.indexOf(b.key))

  const total = rows.reduce((sum, row) => sum + row.value, 0)
  const stacked = [rows.reduce((acc: any, row) => ({ ...acc, [row.key]: row.value }), { name: 'x' })]

  return (
    <ChartCard
      title="Statut des factures"
      subtitle="Répartition de toutes vos factures. Les retards sont en rouge, à part du reste."
      headline={<Headline value={String(total)} label="factures au total" />}
      loading={loading}
      empty={rows.length === 0}
      height={280}
    >
      <div className="flex h-full flex-col justify-center gap-5 px-4">
        <ResponsiveContainer width="100%" height={44}>
          <BarChart data={stacked} layout="vertical" margin={{ top: 0, right: 0, left: 0, bottom: 0 }}>
            <XAxis type="number" hide />
            <YAxis type="category" dataKey="name" hide />
            <Tooltip
              {...theme.tooltip}
              cursor={false}
              formatter={(value: any, name: any) => [
                `${value} facture${Number(value) > 1 ? 's' : ''}`,
                STATUS_LABELS[name] ?? name,
              ]}
            />
            {rows.map((row, index) => (
              <Bar
                key={row.key} dataKey={row.key} stackId="statuts"
                fill={colorFor(row.key)}
                // 2 px de fond entre deux segments : sans ce liseré, deux parts
                // voisines se lisent comme une seule.
                stroke={theme.surface} strokeWidth={2}
                radius={index === 0 ? [6, 0, 0, 6]
                  : index === rows.length - 1 ? [0, 6, 6, 0] : 0}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>

        <ul className="space-y-2">
          {rows.map((row) => (
            <li key={row.key} className="flex items-center gap-2 text-xs">
              <span
                className="h-2.5 w-2.5 flex-shrink-0 rounded-sm"
                style={{ background: colorFor(row.key) }}
              />
              <span className="flex-1 truncate text-mist-700 dark:text-mist-300">
                {STATUS_LABELS[row.key] ?? row.key}
              </span>
              <span className="tabular-nums font-medium text-ink-850 dark:text-mist-100">
                {row.value}
              </span>
              <span className="w-10 text-right tabular-nums text-mist-500">
                {total ? `${Math.round((row.value / total) * 100)} %` : '—'}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </ChartCard>
  )
}
