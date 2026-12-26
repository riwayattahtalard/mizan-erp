import React from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { 
  Building2, 
  Users, 
  MapPin, 
  FileText, 
  Activity,
  Plus,
  FolderKanban,
  Receipt,
  TrendingDown
} from 'lucide-react'

import { useAppSelector } from '../store'
import apiService from '../services/api'
import LoadingSpinner from '../components/ui/LoadingSpinner'
import Button from '../components/ui/Button'
import FiscalDeadlinesCard from '../components/common/FiscalDeadlinesCard'
import MorningBriefingCard from '../components/common/MorningBriefingCard'
import {
  AgingChart, CashflowChart, InvoiceStatusChart, RevenueTrendChart,
} from '../components/charts/DashboardCharts'
import { FEATURES } from '../config/features'
import { useFeature } from '../hooks/useFeature'
import { hasModule } from '../config/modules'
import { formatDT } from '../utils/currency'
import PageTabs from '../components/navigation/PageTabs'

/**
 * Rentabilité des chantiers et notes de frais en attente.
 *
 * Deux chiffres qui n'existaient nulle part ailleurs sur cet écran : ce que
 * les projets en cours dégagent réellement, et ce qui bloque quelqu'un
 * d'autre (des notes à valider). Le bloc disparaît si la société n'a pas
 * souscrit ces modules — inutile de vanter ici ce qui se vend ailleurs.
 */
const ProjectsAndExpenses: React.FC<{ enabled: boolean }> = ({ enabled }) => {
  const navigate = useNavigate()
  const canSeeMargins = useFeature(FEATURES.projects.profitability)
  const canSeeExpenses = useFeature(FEATURES.projects.expenses)

  const { data: portfolio } = useQuery({
    queryKey: ['dashboard-portfolio'],
    queryFn: () => apiService.getProjectPortfolio(),
    enabled: enabled && canSeeMargins,
    retry: false,
  })
  const { data: expenses } = useQuery({
    queryKey: ['dashboard-expenses'],
    queryFn: () => apiService.getExpenseSummary(),
    enabled: enabled && canSeeExpenses,
    retry: false,
  })

  if (!canSeeMargins && !canSeeExpenses) return null

  const totals = portfolio?.totals
  const pending = expenses?.by_status?.submitted
  const fragile = (portfolio?.projects || []).filter((p: any) => p.alerts?.length > 0).length

  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
      {canSeeMargins && (
        <>
          <button onClick={() => navigate('/projects')}
            className="card text-left transition-shadow hover:shadow-md">
            <div className="card-content">
              <p className="flex items-center gap-1.5 text-sm text-gray-500 dark:text-gray-400">
                <FolderKanban className="h-4 w-4" /> Marge des chantiers en cours
              </p>
              <p className="mt-1 text-2xl font-bold tabular-nums text-gray-900 dark:text-white">
                {formatDT(totals?.margin)}
              </p>
              <p className="text-xs text-gray-400">
                {totals?.margin_pct != null ? `${totals.margin_pct} % du chiffre d'affaires` : '—'}
              </p>
            </div>
          </button>

          <button onClick={() => navigate('/projects')}
            className="card text-left transition-shadow hover:shadow-md">
            <div className="card-content">
              <p className="flex items-center gap-1.5 text-sm text-gray-500 dark:text-gray-400">
                <TrendingDown className="h-4 w-4" /> Temps facturable non facturé
              </p>
              <p className={`mt-1 text-2xl font-bold tabular-nums ${
                Number(totals?.unbilled_time ?? 0) > 0
                  ? 'text-amber-600 dark:text-amber-400'
                  : 'text-gray-900 dark:text-white'}`}>
                {formatDT(totals?.unbilled_time)}
              </p>
              <p className="text-xs text-gray-400">Des heures passées, jamais envoyées au client</p>
            </div>
          </button>

          <button onClick={() => navigate('/projects')}
            className="card text-left transition-shadow hover:shadow-md">
            <div className="card-content">
              <p className="text-sm text-gray-500 dark:text-gray-400">Chantiers à surveiller</p>
              <p className={`mt-1 text-2xl font-bold tabular-nums ${
                fragile > 0 ? 'text-red-600 dark:text-red-400' : 'text-gray-900 dark:text-white'}`}>
                {fragile}
              </p>
              <p className="text-xs text-gray-400">Budget, heures ou marge en alerte</p>
            </div>
          </button>
        </>
      )}

      {canSeeExpenses && (
        <button onClick={() => navigate('/notes-de-frais')}
          className="card text-left transition-shadow hover:shadow-md">
          <div className="card-content">
            <p className="flex items-center gap-1.5 text-sm text-gray-500 dark:text-gray-400">
              <Receipt className="h-4 w-4" /> Notes de frais à valider
            </p>
            <p className={`mt-1 text-2xl font-bold tabular-nums ${
              (pending?.count ?? 0) > 0
                ? 'text-amber-600 dark:text-amber-400'
                : 'text-gray-900 dark:text-white'}`}>
              {pending?.count ?? 0}
            </p>
            <p className="text-xs text-gray-400">{formatDT(pending?.total)} en attente</p>
          </div>
        </button>
      )}
    </div>
  )
}

const ONGLETS = [{ label: 'Tableau de bord', href: '/dashboard' }, { label: 'Analyses', href: '/analytics' }]

const Dashboard: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { user, isAuthenticated } = useAppSelector((state) => state.auth)
  const { currentCompany, companies } = useAppSelector((state) => state.company)

  // Only enable queries when we have proper authentication and company context
  const shouldEnableQueries = isAuthenticated && !!currentCompany && !!user
  // Cartes alimentées par d'autres sections : l'API les refuse à qui n'a que
  // le tableau de bord, on ne les affiche donc pas plutôt que de les laisser
  // vides ou en erreur.
  const canAccounting = hasModule(user as any, 'accounting')
  const canProjects = hasModule(user as any, 'projects')

  // Cockpit opérationnel : argent, opérations et alertes actionnables.
  const { data: overview } = useQuery({
    queryKey: ['dashboard-overview', currentCompany?.id],
    queryFn: () => apiService.get('/dashboard/overview/'),
    enabled: shouldEnableQueries,
    retry: 1,
    staleTime: 2 * 60 * 1000,
  })

  // Fetch dashboard statistics
  const { data: stats, isLoading: statsLoading } = useQuery({
    queryKey: ['dashboard-stats', currentCompany?.id],
    queryFn: () => apiService.get('/dashboard/stats/'),
    enabled: shouldEnableQueries,
    retry: 1,
    staleTime: 2 * 60 * 1000, // 2 minutes
  })

  // Fetch recent activities
  // Prévision de trésorerie et balance âgée : deux rapports comptables déjà
  // calculés côté serveur, jamais affichés sur cet écran jusqu'ici.
  const { data: cashflow, isLoading: cashflowLoading } = useQuery({
    queryKey: ['dashboard-cashflow'],
    queryFn: () => apiService.getCashflowForecast(12),
    enabled: shouldEnableQueries && canAccounting,
    retry: false,
  })
  const { data: aging, isLoading: agingLoading } = useQuery({
    queryKey: ['dashboard-aging'],
    queryFn: () => apiService.getAgedBalance(new Date().toISOString().slice(0, 10)),
    enabled: shouldEnableQueries && canAccounting,
    retry: false,
  })

  const { data: activities, isLoading: activitiesLoading, error: activitiesError } = useQuery({
    queryKey: ['dashboard-activities', currentCompany?.id],
    queryFn: () => apiService.get('/dashboard/activities/'),
    enabled: shouldEnableQueries,
    retry: 1,
    staleTime: 2 * 60 * 1000, // 2 minutes
  })

  // Debug logging
  React.useEffect(() => {
    console.log('Dashboard state:', {
      isAuthenticated,
      currentCompany: currentCompany?.id,
      user: user?.id,
      shouldEnableQueries,
      activitiesLength: activities?.length,
      activitiesLoading,
      activitiesError: activitiesError?.message,
    })
  }, [isAuthenticated, currentCompany, user, activities, shouldEnableQueries, activitiesLoading, activitiesError])

  // Volumétrie de la base. Ces cartes affichaient auparavant des taux de
  // croissance écrits en dur (+12 %, +8 %…) : des chiffres inventés, que rien
  // ne calculait. Un indicateur faux vaut moins qu'un indicateur absent.
  const statCards = [
    { title: t('dashboard.totalCompanies'), value: stats?.companies || 0,
      icon: Building2, color: 'bg-brand-500', href: '/entreprises' },
    { title: t('dashboard.totalContacts'), value: stats?.contacts || 0,
      icon: Users, color: 'bg-emerald-500', href: '/contacts' },
    { title: t('dashboard.totalSites'), value: stats?.sites || 0,
      icon: MapPin, color: 'bg-violet-500', href: '/sites' },
    { title: t('dashboard.totalContracts'), value: stats?.contracts || 0,
      icon: FileText, color: 'bg-amber-500', href: '/entreprises' },
  ]

  const quickActions = [
    {
      title: t('contacts.createContact'),
      description: t('contacts.createContactDescription'),
      href: '/contacts/new',
      icon: Users,
      color: 'bg-brand-500',
    },
    {
      title: t('sites.createSite'),
      description: t('sites.createSiteDescription'),
      href: '/sites/new',
      icon: MapPin,
      color: 'bg-green-500',
    },
    {
      title: t('companies.createCompany'),
      description: t('companies.createCompanyDescription'),
      href: '/companies/new',
      icon: Building2,
      color: 'bg-indigo-500',
    },
    {
      title: t('users.createUser'),
      description: t('users.createUserDescription'),
      href: '/users/new',
      icon: Users,
      color: 'bg-pink-500',
    },
  ]

  if (!isAuthenticated) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-center">
          <LoadingSpinner />
          <p className="mt-4 text-gray-500">{t('common.loading', 'Chargement…')}</p>
        </div>
      </div>
    )
  }

  if (!currentCompany) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-center">
          {companies.length > 0 ? (
            <>
              <Building2 className="h-12 w-12 text-gray-400 mx-auto mb-4" />
              <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-2">
                {t('dashboard.noCompany', 'Aucune société sélectionnée')}
              </h3>
              <p className="text-gray-500 dark:text-gray-400">
                {t('dashboard.noCompanyHint', 'Choisissez une société dans l\'en-tête pour afficher son tableau de bord.')}
              </p>
            </>
          ) : (
            <>
              <LoadingSpinner />
              <p className="mt-4 text-gray-500">{t('common.loading', 'Chargement…')}</p>
            </>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageTabs tabs={ONGLETS} />
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
            {t('dashboard.title')}
          </h1>
          <p className="text-gray-600 dark:text-gray-400">
            {t('dashboard.welcome')} {user?.firstName ? `${user.firstName} — ` : ''}
            {t('dashboard.subtitle', { company: currentCompany.name,
              defaultValue: "voici où en est {{company}} aujourd'hui." })}
          </p>
        </div>
      </div>

      {/* Briefing du matin. En tête d'écran parce qu'il dit quoi regarder avant
          les chiffres eux-mêmes ; absent s'il n'a pas été préparé cette nuit. */}
      <MorningBriefingCard enabled={shouldEnableQueries} companyId={currentCompany?.id} />

      {/* Cockpit — indicateurs actionnables (cliquables) */}
      {overview && (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            <button onClick={() => navigate('/accounting')}
              className="text-left rounded-xl border border-red-100 bg-red-50 dark:bg-red-500/10 dark:border-red-500/20 p-4 hover:shadow-md transition-shadow">
              <p className="text-sm text-red-700 dark:text-red-300">{t('dashboard.cockpit.overdue')}</p>
              <p className="mt-1 text-2xl font-bold text-red-700 dark:text-red-300">{formatDT(overview.money.overdue_amount)}</p>
              <p className="text-xs text-red-600/80">{t('dashboard.cockpit.invoicesCount', { count: overview.money.overdue_count })}</p>
            </button>
            <button onClick={() => navigate('/billing/invoices')}
              className="text-left rounded-xl border border-amber-100 bg-amber-50 dark:bg-amber-500/10 dark:border-amber-500/20 p-4 hover:shadow-md transition-shadow">
              <p className="text-sm text-amber-700 dark:text-amber-300">{t('dashboard.cockpit.dueThisMonth')}</p>
              <p className="mt-1 text-2xl font-bold text-amber-700 dark:text-amber-300">{formatDT(overview.money.due_this_month_amount)}</p>
              <p className="text-xs text-amber-600/80">{t('dashboard.cockpit.invoicesCount', { count: overview.money.due_this_month_count })}</p>
            </button>
            <button onClick={() => navigate('/billing/payments')}
              className="text-left rounded-xl border border-green-100 bg-green-50 dark:bg-green-500/10 dark:border-green-500/20 p-4 hover:shadow-md transition-shadow">
              <p className="text-sm text-green-700 dark:text-green-300">{t('dashboard.cockpit.collectedThisMonth')}</p>
              <p className="mt-1 text-2xl font-bold text-green-700 dark:text-green-300">{formatDT(overview.money.collected_this_month)}</p>
              <p className="text-xs text-green-600/80">{t('dashboard.cockpit.thisMonth')}</p>
            </button>
            <button onClick={() => navigate('/accounting')}
              className="text-left rounded-xl border border-brand-100 bg-brand-50 dark:bg-brand-500/10 dark:border-brand-500/20 p-4 hover:shadow-md transition-shadow">
              <p className="text-sm text-brand-700 dark:text-brand-300">{t('dashboard.cockpit.totalReceivable')}</p>
              <p className="mt-1 text-2xl font-bold text-brand-700 dark:text-brand-300">{formatDT(overview.money.total_receivable)}</p>
              <p className="text-xs text-brand-600/80">{t('dashboard.cockpit.viewCashflow')}</p>
            </button>
          </div>

          {/* Échéances légales + top débiteurs + alertes opérationnelles */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
            {canAccounting && (
              <FiscalDeadlinesCard enabled={shouldEnableQueries} companyId={currentCompany?.id} />
            )}

            <div className="card">
              <div className="card-header flex items-center justify-between">
                <h3 className="font-medium">{t('dashboard.cockpit.topDebtors')}</h3>
                <button onClick={() => navigate('/accounting')} className="text-xs text-brand-600 hover:underline">{t('dashboard.cockpit.seeAll')}</button>
              </div>
              <div className="card-content">
                {overview.top_debtors.length === 0 ? (
                  <p className="text-sm text-gray-400 py-4 text-center">{t('dashboard.cockpit.noDebtors')}</p>
                ) : (
                  <ul className="divide-y divide-gray-100 dark:divide-gray-700">
                    {overview.top_debtors.map((d: any) => (
                      <li key={d.id} className="flex items-center justify-between py-2 text-sm">
                        <span className="text-gray-700 dark:text-gray-300 truncate">{d.name}</span>
                        <span className="flex items-center gap-3">
                          <span className="text-xs text-gray-400">{t('dashboard.cockpit.invoicesCount', { count: d.count })}</span>
                          <span className="font-semibold text-red-600">{formatDT(d.due)}</span>
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            <div className="card">
              <div className="card-header"><h3 className="font-medium">{t('dashboard.cockpit.alerts')}</h3></div>
              <div className="card-content space-y-2">
                {(overview.passages?.week_total ?? 0) > 0 && (
                  <button onClick={() => navigate('/passages')} className="flex w-full items-center justify-between rounded-lg bg-gray-50 dark:bg-gray-800 px-3 py-2 text-sm hover:bg-gray-100">
                    <span>{t('dashboard.cockpit.passagesWeek')}</span>
                    <span className="font-medium">{overview.passages.done}/{overview.passages.week_total}</span>
                  </button>
                )}
                {overview.stock_alerts?.low_stock > 0 && (
                  <button onClick={() => navigate('/stock')} className="flex w-full items-center justify-between rounded-lg bg-red-50 dark:bg-red-500/10 px-3 py-2 text-sm text-red-700 hover:bg-red-100">
                    <span>{t('dashboard.cockpit.lowStock')}</span>
                    <span className="font-medium">{overview.stock_alerts.low_stock}</span>
                  </button>
                )}
                {(overview.stock_alerts?.expiring > 0 || overview.stock_alerts?.expired > 0) && (
                  <button onClick={() => navigate('/stock')} className="flex w-full items-center justify-between rounded-lg bg-amber-50 dark:bg-amber-500/10 px-3 py-2 text-sm text-amber-700 hover:bg-amber-100">
                    <span>{t('dashboard.cockpit.expiring')}</span>
                    <span className="font-medium">{(overview.stock_alerts.expiring || 0) + (overview.stock_alerts.expired || 0)}</span>
                  </button>
                )}
                {((overview.crm_reminders?.today ?? 0) > 0 || (overview.crm_reminders?.overdue ?? 0) > 0) && (
                  <button onClick={() => navigate('/crm')} className="flex w-full items-center justify-between rounded-lg bg-brand-50 dark:bg-brand-500/10 px-3 py-2 text-sm text-brand-700 hover:bg-brand-100">
                    <span>{t('dashboard.cockpit.crmReminders', 'Relances commerciales à faire')}</span>
                    <span className="font-medium">
                      {overview.crm_reminders.today}
                      {overview.crm_reminders.overdue > 0 && <span className="text-red-600"> +{overview.crm_reminders.overdue}</span>}
                    </span>
                  </button>
                )}
                {!(overview.passages?.week_total) && !overview.stock_alerts?.low_stock && !overview.stock_alerts?.expiring && !overview.stock_alerts?.expired && !(overview.crm_reminders?.today || overview.crm_reminders?.overdue) && (
                  <p className="text-sm text-gray-400 py-2 text-center">{t('dashboard.cockpit.noAlerts')}</p>
                )}
              </div>
            </div>
          </div>
          {canProjects && <ProjectsAndExpenses enabled={shouldEnableQueries} />}
        </>
      )}

      {/* Prévision de trésorerie + ancienneté des créances : les deux
          questions d'argent qui se posent avant toutes les autres. */}
      {canAccounting && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <CashflowChart data={cashflow} loading={cashflowLoading} />
          </div>
          <AgingChart data={aging} loading={agingLoading} />
        </div>
      )}

      {/* Activité facturée et composition du portefeuille de factures. */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <RevenueTrendChart data={stats?.revenue_trend || []} loading={statsLoading} />
        </div>
        <InvoiceStatusChart data={stats?.invoice_distribution || []} loading={statsLoading} />
      </div>

      {/* Volumétrie de la base — utile, mais moins urgent que les chiffres ci-dessus. */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        {statCards.map((stat, index) => (
          <button key={index} onClick={() => navigate(stat.href)}
            className="card text-left transition-shadow hover:shadow-md">
            <div className="card-content">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-sm font-medium text-gray-600 dark:text-gray-400">{stat.title}</p>
                  {statsLoading ? (
                    <LoadingSpinner size="sm" />
                  ) : (
                    <p className="text-2xl font-bold text-gray-900 dark:text-white">{stat.value}</p>
                  )}
                </div>
                <div className={`p-3 rounded-lg ${stat.color}`}>
                  <stat.icon className="h-6 w-6 text-white" />
                </div>
              </div>
            </div>
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Quick Actions */}
        <div className="lg:col-span-1">
          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white">
                {t('dashboard.quickActions')}
              </h3>
            </div>
            <div className="card-content space-y-3">
              {quickActions.map((action, index) => (
                <a
                  key={index}
                  href={action.href}
                  className="flex items-center p-3 rounded-lg border border-gray-200 hover:border-gray-300 hover:bg-gray-50 dark:border-gray-700 dark:hover:border-gray-600 dark:hover:bg-gray-750 transition-colors"
                >
                  <div className={`p-2 rounded-lg ${action.color} mr-3`}>
                    <action.icon className="h-4 w-4 text-white" />
                  </div>
                  <div className="flex-1">
                    <h4 className="text-sm font-medium text-gray-900 dark:text-white">{action.title}</h4>
                    <p className="text-xs text-gray-500 dark:text-gray-400">{action.description}</p>
                  </div>
                  <Plus className="h-4 w-4 text-gray-400 dark:text-gray-350" />
                </a>
              ))}
            </div>
          </div>
        </div>

        {/* Recent Activity */}
        <div className="lg:col-span-2">
          <div className="card">
            <div className="card-header">
              <div className="flex items-center justify-between">
                <h3 className="text-lg font-medium text-gray-900 dark:text-white">
                  {t('dashboard.recentActivity')}
                </h3>
                <Button 
                  variant="outline" 
                  size="sm"
                  onClick={() => navigate('/activities')}
                >
                  View All
                </Button>
              </div>
            </div>
            <div className="card-content">
              {activitiesLoading ? (
                <div className="flex justify-center py-8">
                  <LoadingSpinner />
                </div>
              ) : activitiesError ? (
                <div className="text-center py-8">
                  <Activity className="h-12 w-12 text-gray-400 mx-auto mb-4" />
                  <p className="text-gray-500">Error loading activities</p>
                </div>
              ) : activities?.length ? (
                <div className="space-y-4">
                  {activities.slice(0, 5).map((activity: any, index: number) => (
                    <div key={index} className="flex items-start space-x-3">
                      <div className="flex-shrink-0">
                        <div className="w-8 h-8 bg-brand-100 dark:bg-brand-800/30 rounded-full flex items-center justify-center">
                          <Activity className="h-4 w-4 text-brand-600 dark:text-brand-400" />
                        </div>
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-sm text-gray-900 dark:text-white">{activity.description}</p>
                        <p className="text-xs text-gray-500 dark:text-gray-400">{activity.timestamp}</p>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-center py-8">
                  <Activity className="h-12 w-12 text-gray-400 mx-auto mb-4" />
                  <p className="text-gray-500">No recent activity</p>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

export default Dashboard
