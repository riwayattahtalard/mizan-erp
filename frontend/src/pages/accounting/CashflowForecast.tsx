import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import {
  ComposedChart, Bar, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, ReferenceLine,
} from 'recharts'
import { TrendingUp, TrendingDown, Wallet, AlertTriangle } from 'lucide-react'

import { apiService } from '../../services/api'
import { formatDT } from '../../utils/currency'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import CashSetup from './CashSetup'

// Trésorerie prévisionnelle : la courbe part désormais du solde réel des comptes
// et intègre les décaissements hors factures (salaires, TVA, échéances). Sans
// eux, la prévision disait la variation ; elle dit maintenant la position, et
// donc la date à laquelle l'argent manque — la seule ligne qu'un dirigeant lit.
const CashflowForecast: React.FC = () => {
  const { t } = useTranslation()
  const [weeks, setWeeks] = useState(12)

  const { data, isLoading } = useQuery({
    queryKey: ['cashflow-forecast', weeks],
    queryFn: () => apiService.get(`/accounting/reports/cashflow-forecast/?weeks=${weeks}`),
  })

  if (isLoading) return <div className="flex justify-center py-16"><LoadingSpinner size="lg" /></div>
  if (!data) return null

  const chartData = data.series.map((w: any) => ({
    label: w.label,
    inflow: parseFloat(w.inflow),
    outflow: -parseFloat(w.outflow), // négatif pour l'affichage en dessous de 0
    cumulative: parseFloat(w.cumulative),
  }))

  const net = parseFloat(data.net_forecast)

  const Stat: React.FC<{ icon: any; label: string; value: string; tone: string }> = ({ icon: Icon, label, value, tone }) => (
    <div className="rounded-xl border border-gray-200 dark:border-gray-700 p-4">
      <div className="flex items-center gap-2 text-sm text-gray-500"><Icon className="h-4 w-4" />{label}</div>
      <div className={`mt-1 text-2xl font-bold ${tone}`}>{value}</div>
    </div>
  )

  const rupture = data.shortfall_week
  const comptes: any[] = data.accounts || []

  return (
    <div className="space-y-6">
      {rupture && (
        <div className="flex items-start gap-2 rounded-lg bg-red-50 p-4 text-sm text-red-800 dark:bg-red-900/20 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            <strong>Rupture de trésorerie prévue la semaine du {rupture}.</strong>{' '}
            La position passe alors sous le découvert autorisé
            ({formatDT(data.overdraft_limit)}).
          </span>
        </div>
      )}

      {data.balance_stale && (
        <div className="flex items-start gap-2 rounded-lg bg-amber-50 p-4 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            Un solde de compte n'a pas été rafraîchi depuis plus de quinze jours.
            La prévision reste affichée, mais son point de départ est douteux.
          </span>
        </div>
      )}

      {comptes.length === 0 && (
        <div className="rounded-lg bg-gray-50 p-4 text-sm text-gray-600 dark:bg-gray-800 dark:text-gray-300">
          Aucun compte de trésorerie n'est renseigné : la courbe part de zéro et
          montre la <em>variation</em>, pas la position. Saisissez le solde de vos
          comptes ci-dessous pour savoir à quelle date l'argent manque.
        </div>
      )}

      <div className="flex items-center justify-between">
        <p className="text-sm text-gray-500">{t('accounting.cashflow.hint')}</p>
        <div className="flex items-center gap-2">
          <label className="text-sm text-gray-600">{t('accounting.cashflow.horizon')}</label>
          <select value={weeks} onChange={(e) => setWeeks(Number(e.target.value))}
            className="px-3 py-1.5 border border-gray-300 rounded-md text-sm">
            {[8, 12, 16, 26, 52].map((w) => <option key={w} value={w}>{t('accounting.cashflow.weeks', { count: w })}</option>)}
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <Stat icon={TrendingUp} label={t('accounting.cashflow.totalInflow')} value={formatDT(data.total_inflow)} tone="text-green-600" />
        <Stat icon={TrendingDown} label={t('accounting.cashflow.totalOutflow')} value={formatDT(data.total_outflow)} tone="text-red-600" />
        <Stat icon={Wallet} label="Position de départ" value={formatDT(data.opening_balance)} tone="text-gray-900 dark:text-white" />
        <Stat
          icon={net >= 0 ? TrendingUp : TrendingDown}
          label="Position à l'horizon"
          value={formatDT(data.closing_balance ?? data.net_forecast)}
          tone={parseFloat(data.closing_balance ?? data.net_forecast) >= 0
            ? 'text-green-600' : 'text-red-600'}
        />
      </div>

      <CashSetup />

      <div className="rounded-xl border border-gray-200 dark:border-gray-700 p-4">
        <h3 className="font-medium text-gray-900 dark:text-white mb-4">{t('accounting.cashflow.chartTitle')}</h3>
        <ResponsiveContainer width="100%" height={380}>
          <ComposedChart data={chartData} margin={{ top: 10, right: 10, left: 10, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis dataKey="label" tick={{ fontSize: 12 }} />
            <YAxis tick={{ fontSize: 12 }} tickFormatter={(v) => `${(v / 1000).toFixed(0)}k`} />
            <Tooltip formatter={((value: any, name: any) => [formatDT(Math.abs(value)), t(`accounting.cashflow.${name}`)]) as any} />
            <Legend formatter={((value: any) => t(`accounting.cashflow.${value}`)) as any} />
            <ReferenceLine y={0} stroke="#9ca3af" />
            {/* Le seuil réel n'est pas zéro mais le découvert autorisé. */}
            {parseFloat(data.overdraft_limit || '0') > 0 && (
              <ReferenceLine y={-parseFloat(data.overdraft_limit)} stroke="#dc2626"
                            strokeDasharray="4 4" />
            )}
            <Bar dataKey="inflow" fill="#16a34a" radius={[3, 3, 0, 0]} />
            <Bar dataKey="outflow" fill="#dc2626" radius={[0, 0, 3, 3]} />
            <Line type="monotone" dataKey="cumulative" stroke="#2563eb" strokeWidth={2} dot={{ r: 2 }} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-700">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 dark:bg-gray-800 text-left text-xs uppercase text-gray-500">
            <tr>
              <th className="px-3 py-2">{t('accounting.cashflow.week')}</th>
              <th className="px-3 py-2 text-right">{t('accounting.cashflow.inflow')}</th>
              <th className="px-3 py-2 text-right">{t('accounting.cashflow.outflow')}</th>
              <th className="px-3 py-2 text-right">{t('accounting.cashflow.net')}</th>
              <th className="px-3 py-2 text-right">{t('accounting.cashflow.cumulative')}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {data.series.map((w: any, i: number) => (
              <tr key={i}>
                <td className="px-3 py-2 font-medium">{w.label}{i === 0 ? ` (${t('accounting.cashflow.plusOverdue')})` : ''}</td>
                <td className="px-3 py-2 text-right text-green-600">{parseFloat(w.inflow) ? formatDT(w.inflow) : '—'}</td>
                <td className="px-3 py-2 text-right text-red-600">{parseFloat(w.outflow) ? formatDT(w.outflow) : '—'}</td>
                <td className={`px-3 py-2 text-right font-medium ${parseFloat(w.net) >= 0 ? 'text-green-600' : 'text-red-600'}`}>{formatDT(w.net)}</td>
                <td className="px-3 py-2 text-right font-medium">{formatDT(w.cumulative)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default CashflowForecast
