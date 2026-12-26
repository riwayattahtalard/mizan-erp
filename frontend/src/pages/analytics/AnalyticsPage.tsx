import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import {
  TrendingUp,
  FileText,
  Wallet,
  AlertTriangle,
  ArrowUpRight,
  ArrowDownRight,
} from 'lucide-react'
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from 'recharts'

import { useAppSelector } from '../../store'
import apiService from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'
import PageTabs from '../../components/navigation/PageTabs'

const COLORS = ['#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#ec4899', '#06b6d4', '#84cc16']

const STATUS_KEYS: Record<string, string> = {
  draft_count: 'draft',
  open_count: 'open',
  paid_count: 'paid',
  overdue_count: 'overdue',
}

const ONGLETS = [{ label: 'Tableau de bord', href: '/dashboard' }, { label: 'Analyses', href: '/analytics' }]

const AnalyticsPage: React.FC = () => {
  const { t } = useTranslation()
  const months = t('accounting.months', { returnObjects: true }) as string[]
  const { user, isAuthenticated } = useAppSelector((state) => state.auth)
  const { currentCompany } = useAppSelector((state) => state.company)

  const currentYear = new Date().getFullYear()
  const [year, setYear] = useState<number>(currentYear)
  const yearOptions = [currentYear, currentYear - 1, currentYear - 2, currentYear - 3]

  const enabled = isAuthenticated && !!currentCompany && !!user

  const { data: revenueByMonth, isLoading: revLoading } = useQuery({
    queryKey: ['analytics-revenue-month', currentCompany?.id, year],
    queryFn: () => apiService.getRevenueByMonth(year),
    enabled,
    staleTime: 2 * 60 * 1000,
  })

  const { data: billingStats, isLoading: statsLoading } = useQuery({
    queryKey: ['analytics-billing-stats', currentCompany?.id],
    queryFn: () => apiService.get('/billing/invoices/stats/'),
    enabled,
    staleTime: 2 * 60 * 1000,
  })

  const { data: revenueByPartner, isLoading: partnerLoading } = useQuery({
    queryKey: ['analytics-revenue-partner', currentCompany?.id, year],
    queryFn: () => apiService.getRevenueByPartner(`${year}-01-01`, `${year}-12-31`),
    enabled,
    staleTime: 2 * 60 * 1000,
  })

  const { data: articleStats, isLoading: articlesLoading } = useQuery({
    queryKey: ['analytics-article-stats', currentCompany?.id],
    queryFn: () => apiService.getArticleStats(),
    enabled,
    staleTime: 5 * 60 * 1000,
  })

  // ----- Derived chart data -----
  const monthlyData = useMemo(() => {
    return (revenueByMonth?.months || []).map((m: any) => ({
      name: months[(m.month || 1) - 1],
      ht: Number(m.ht) || 0,
      ttc: Number(m.ttc) || 0,
      count: m.count || 0,
    }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [revenueByMonth, months])

  const statusData = useMemo(() => {
    if (!billingStats) return []
    return Object.keys(STATUS_KEYS)
      .map((key) => ({ name: t(`analytics.status.${STATUS_KEYS[key]}`), value: billingStats[key] || 0 }))
      .filter((d) => d.value > 0)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [billingStats])

  const topPartners = useMemo(() => {
    const rows = revenueByPartner?.rows || []
    return rows
      .slice(0, 8)
      .map((r: any) => ({ name: r.partner || '—', ht: Number(r.ht) || 0, count: r.count || 0 }))
      .reverse() // recharts horizontal bars render bottom-up
  }, [revenueByPartner])

  const articleTypeData = useMemo(() => {
    const byType = articleStats?.by_type || {}
    return Object.values(byType)
      .map((v: any) => ({ name: v.name, value: v.count || 0 }))
      .filter((d: any) => d.value > 0)
  }, [articleStats])

  // ----- KPIs -----
  const totalHt = Number(revenueByMonth?.totals?.ht) || 0
  const totalTtc = Number(revenueByMonth?.totals?.ttc) || 0
  const totalInvoices = revenueByMonth?.totals?.count || 0
  const paidAmount = Number(billingStats?.paid_amount) || 0
  const outstandingAmount = Number(billingStats?.outstanding_amount) || 0
  const overdueAmount = Number(billingStats?.overdue_amount) || 0

  const kpis = [
    {
      title: t('analytics.kpi.revenueHt'),
      value: formatDT(totalHt),
      sub: t('analytics.kpiSub.invoicesCount', { count: totalInvoices }),
      icon: TrendingUp,
      color: 'bg-brand-500',
      trend: 'up' as const,
    },
    {
      title: t('analytics.kpi.revenueTtc'),
      value: formatDT(totalTtc),
      sub: t('analytics.kpiSub.year', { year }),
      icon: FileText,
      color: 'bg-indigo-500',
      trend: 'up' as const,
    },
    {
      title: t('analytics.kpi.collected'),
      value: formatDT(paidAmount),
      sub: t('analytics.kpiSub.paymentsReceived'),
      icon: Wallet,
      color: 'bg-green-500',
      trend: 'up' as const,
    },
    {
      title: t('analytics.kpi.outstanding'),
      value: formatDT(outstandingAmount),
      sub: t('analytics.kpiSub.ofWhichOverdue', { amount: formatDT(overdueAmount) }),
      icon: AlertTriangle,
      color: 'bg-red-500',
      trend: 'down' as const,
    },
  ]

  if (!isAuthenticated || !currentCompany) {
    return (
      <div className="flex items-center justify-center h-64">
        <LoadingSpinner />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageTabs tabs={ONGLETS} />
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t('analytics.title')}</h1>
          <p className="text-gray-600 dark:text-gray-400">
            {t('analytics.subtitle', { company: currentCompany.name })}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-sm text-gray-600 dark:text-gray-400">{t('accounting.fields.year')}</label>
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500 dark:bg-gray-700 dark:border-gray-600 dark:text-white"
          >
            {yearOptions.map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* KPI cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        {kpis.map((kpi, i) => (
          <div key={i} className="card">
            <div className="card-content">
              <div className="flex items-start justify-between">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-gray-600 dark:text-gray-400">{kpi.title}</p>
                  {revLoading || statsLoading ? (
                    <LoadingSpinner size="sm" />
                  ) : (
                    <>
                      <p className="text-xl font-bold text-gray-900 dark:text-white truncate">{kpi.value}</p>
                      <p className="text-xs text-gray-500 mt-1 flex items-center">
                        {kpi.trend === 'up' ? (
                          <ArrowUpRight className="h-3 w-3 mr-1 text-green-600" />
                        ) : (
                          <ArrowDownRight className="h-3 w-3 mr-1 text-red-600" />
                        )}
                        {kpi.sub}
                      </p>
                    </>
                  )}
                </div>
                <div className={`p-3 rounded-lg ${kpi.color} flex-shrink-0`}>
                  <kpi.icon className="h-6 w-6 text-white" />
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Revenue trend + Invoice status */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 card">
          <div className="card-header">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('analytics.revenueTrend')}</h3>
          </div>
          <div className="card-content h-80">
            {revLoading ? (
              <div className="flex items-center justify-center h-full"><LoadingSpinner /></div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={monthlyData}>
                  <defs>
                    <linearGradient id="colorHt" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.4} />
                      <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                    </linearGradient>
                    <linearGradient id="colorTtc" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#10b981" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#10b981" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="name" />
                  <YAxis tickFormatter={(v) => `${Math.round(v / 1000)}k`} />
                  <Tooltip formatter={(value) => formatDT(value as number)} />
                  <Legend />
                  <Area type="monotone" dataKey="ht" name={t('analytics.series.ht')} stroke="#3b82f6" fill="url(#colorHt)" strokeWidth={2} />
                  <Area type="monotone" dataKey="ttc" name={t('analytics.series.ttc')} stroke="#10b981" fill="url(#colorTtc)" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('analytics.invoiceStatus')}</h3>
          </div>
          <div className="card-content h-80 flex items-center justify-center">
            {statsLoading ? (
              <LoadingSpinner />
            ) : statusData.length === 0 ? (
              <p className="text-gray-500 dark:text-gray-400 text-sm">{t('analytics.noData')}</p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={statusData}
                    cx="50%"
                    cy="50%"
                    innerRadius={60}
                    outerRadius={90}
                    paddingAngle={4}
                    dataKey="value"
                  >
                    {statusData.map((_, index) => (
                      <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip />
                  <Legend />
                </PieChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
      </div>

      {/* Invoice count per month + Articles by type */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 card">
          <div className="card-header">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('analytics.invoicesPerMonth')}</h3>
          </div>
          <div className="card-content h-72">
            {revLoading ? (
              <div className="flex items-center justify-center h-full"><LoadingSpinner /></div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={monthlyData}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="name" />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="count" name={t('analytics.series.invoices')} fill="#8b5cf6" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('analytics.articlesByType')}</h3>
          </div>
          <div className="card-content h-72 flex items-center justify-center">
            {articlesLoading ? (
              <LoadingSpinner />
            ) : articleTypeData.length === 0 ? (
              <p className="text-gray-500 dark:text-gray-400 text-sm">{t('analytics.noData')}</p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={articleTypeData} cx="50%" cy="50%" outerRadius={90} dataKey="value" label>
                    {articleTypeData.map((_: any, index: number) => (
                      <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip />
                  <Legend />
                </PieChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
      </div>

      {/* Top clients */}
      <div className="card">
        <div className="card-header">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t('analytics.topClients', { year })}</h3>
        </div>
        <div className="card-content h-96">
          {partnerLoading ? (
            <div className="flex items-center justify-center h-full"><LoadingSpinner /></div>
          ) : topPartners.length === 0 ? (
            <div className="flex items-center justify-center h-full">
              <p className="text-gray-500 dark:text-gray-400 text-sm">{t('analytics.noData')}</p>
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={topPartners} layout="vertical" margin={{ left: 24, right: 24 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} />
                <XAxis type="number" tickFormatter={(v) => `${Math.round(v / 1000)}k`} />
                <YAxis type="category" dataKey="name" width={140} tick={{ fontSize: 12 }} />
                <Tooltip formatter={(value) => formatDT(value as number)} />
                <Bar dataKey="ht" name={t('analytics.series.revenueHt')} fill="#3b82f6" radius={[0, 4, 4, 0]}>
                  {topPartners.map((_: any, index: number) => (
                    <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>
    </div>
  )
}

export default AnalyticsPage
