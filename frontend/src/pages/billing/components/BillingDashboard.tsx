import React from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { toast } from 'react-hot-toast'
import {
  CreditCard,
  FileText,
  DollarSign,
  Clock,
  CheckCircle,
  AlertCircle,
  Plus,
  Eye,
  ClipboardList,
  Wallet,
  ArrowRight,
  Settings,
} from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDT } from '../../../utils/currency'
import { PageHeader, StatCard, StatusBadge, EmptyState, invoiceTone } from './ui'
import { formatDate } from '../../../utils/date'

interface BillingStats {
  total_revenue: number
  pending_invoices: number
  overdue_invoices: number
  paid_invoices: number
  outstanding_amount: number
  revenue_growth: number
  average_payment_time: number
}

const BillingDashboard: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()

  const { data: stats, isLoading } = useQuery<BillingStats>({
    queryKey: ['billing-stats'],
    queryFn: () => apiService.get('/billing/stats/'),
  })

  const { data: recentInvoices } = useQuery({
    queryKey: ['recent-invoices'],
    queryFn: () => apiService.get('/billing/invoices/', { params: { limit: 5 } }),
  })

  const { data: recentPayments } = useQuery({
    queryKey: ['recent-payments'],
    queryFn: () => apiService.get('/billing/payments/', { params: { limit: 5 } }),
  })

  const invoices = recentInvoices?.results || []
  const payments = recentPayments?.results || []

  // Confirme la facture (brouillon -> ouverte) : attribue le numéro légal, sans email.
  const validateMutation = useMutation({
    mutationFn: (id: number) => apiService.post(`/billing/invoices/${id}/validate/`),
    onSuccess: (data: any) => {
      queryClient.invalidateQueries({ queryKey: ['recent-invoices'] })
      queryClient.invalidateQueries({ queryKey: ['billing-stats'] })
      toast.success(t('billing.invoices.messages.validateSuccess', { number: data?.invoice_number || '' }))
    },
    onError: (error: any) => {
      console.error('Error validating invoice:', error)
      toast.error(error.response?.data?.error || error.response?.data?.message || t('billing.invoices.errors.validateFailed'))
    },
  })

  const handleValidate = (invoice: any) => {
    if (window.confirm(t('billing.invoices.confirmValidate'))) {
      validateMutation.mutate(invoice.id)
    }
  }

  if (isLoading) {
    return (
      <div className="flex h-64 items-center justify-center">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  const quickActions = [
    {
      to: '/billing/sales-orders/new',
      icon: ClipboardList,
      accent: 'orange' as const,
      title: t('billing.salesOrders.createOrder'),
      desc: t('billing.salesOrders.createOrderDesc', ''),
    },
    {
      to: '/billing/invoices/new',
      icon: Plus,
      accent: 'blue' as const,
      title: t('billing.quickActions.createInvoice'),
      desc: t('billing.quickActions.createInvoiceDesc'),
    },
    {
      to: '/billing/payments/new',
      icon: Wallet,
      accent: 'green' as const,
      title: t('billing.quickActions.recordPayment'),
      desc: t('billing.quickActions.recordPaymentDesc'),
    },
    {
      to: '/billing/settings',
      icon: Settings,
      accent: 'purple' as const,
      title: t('billing.quickActions.billingSettings'),
      desc: t('billing.quickActions.billingSettingsDesc'),
    },
  ]

  return (
    <div className="space-y-6">
      <PageHeader
        icon={CreditCard}
        title={t('billing.dashboard.title')}
        subtitle={t('billing.dashboard.subtitle')}
        accent="blue"
        actions={
          <Link to="/billing/invoices/new">
            <Button variant="primary">
              <Plus className="mr-2 h-4 w-4" />
              {t('billing.actions.newInvoice')}
            </Button>
          </Link>
        }
      />

      {/* Stats */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label={t('billing.stats.totalRevenue')}
          value={formatDT(stats?.total_revenue)}
          icon={DollarSign}
          accent="green"
          trend={
            stats?.revenue_growth !== undefined
              ? { value: stats.revenue_growth, label: t('billing.vs.lastMonth') }
              : undefined
          }
        />
        <StatCard
          label={t('billing.stats.outstandingAmount')}
          value={formatDT(stats?.outstanding_amount)}
          icon={AlertCircle}
          accent="orange"
        />
        <StatCard
          label={t('billing.stats.pendingInvoices')}
          value={stats?.pending_invoices || 0}
          icon={Clock}
          accent="amber"
        />
        <StatCard
          label={t('billing.stats.overdueInvoices')}
          value={stats?.overdue_invoices || 0}
          icon={AlertCircle}
          accent="red"
        />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Recent invoices */}
        <div className="card lg:col-span-2">
          <div className="card-header">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FileText className="h-5 w-5 text-gray-500" />
                <h3 className="text-lg font-semibold">{t('billing.recentInvoices')}</h3>
              </div>
              <Link to="/billing/invoices" className="inline-flex items-center gap-1 text-sm font-medium text-brand-600 hover:text-brand-700">
                {t('billing.actions.viewAllInvoices')}
                <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </div>
          <div className="card-content">
            {invoices.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead className="table-header">
                    <tr>
                      <th className="table-head">{t('billing.invoices.number')}</th>
                      <th className="table-head">{t('billing.invoices.contact')}</th>
                      <th className="table-head">{t('billing.invoices.amount')}</th>
                      <th className="table-head">{t('common.status')}</th>
                      <th className="table-head text-right">{t('common.actions')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {invoices.map((invoice: any) => (
                      <tr key={invoice.id} className="table-row">
                        <td className="table-cell font-medium">{invoice.invoice_number}</td>
                        <td className="table-cell">
                          <div className="font-medium">{invoice.contact_name}</div>
                          <div className="text-xs text-gray-500">{invoice.contact_company}</div>
                        </td>
                        <td className="table-cell font-medium">{formatDT(invoice.total_amount)}</td>
                        <td className="table-cell">
                          <StatusBadge
                            tone={invoiceTone(invoice.status)}
                            label={t(`billing.invoices.status.${invoice.status}`)}
                          />
                        </td>
                        <td className="table-cell">
                          <div className="flex items-center justify-end gap-2">
                            <Link to={`/billing/invoices/${invoice.id}`}>
                              <Button variant="outline" size="sm" title={t('common.view')}>
                                <Eye className="h-4 w-4" />
                              </Button>
                            </Link>
                            {invoice.status === 'draft' && (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => handleValidate(invoice)}
                                disabled={validateMutation.isPending}
                                title={t('billing.invoices.mustConfirmForNumber')}
                                className="text-brand-600 hover:text-brand-700"
                              >
                                <CheckCircle className="h-4 w-4" />
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState
                icon={FileText}
                title={t('billing.invoices.noInvoices')}
                action={
                  <Link to="/billing/invoices/new">
                    <Button variant="primary">
                      <Plus className="mr-2 h-4 w-4" />
                      {t('billing.actions.createFirstInvoice')}
                    </Button>
                  </Link>
                }
              />
            )}
          </div>
        </div>

        {/* Recent payments */}
        <div className="card">
          <div className="card-header">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <CheckCircle className="h-5 w-5 text-gray-500" />
                <h3 className="text-lg font-semibold">{t('billing.recentPayments')}</h3>
              </div>
              <Link to="/billing/payments" className="inline-flex items-center gap-1 text-sm font-medium text-brand-600 hover:text-brand-700">
                <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </div>
          <div className="card-content">
            {payments.length > 0 ? (
              <div className="space-y-2">
                {payments.map((payment: any) => (
                  <div
                    key={payment.id}
                    className="flex items-center justify-between gap-3 rounded-lg border border-gray-100 p-3 transition-colors hover:bg-gray-50 dark:border-gray-700 dark:hover:bg-gray-700/50"
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-green-50 text-green-600 dark:bg-green-500/10">
                        <CheckCircle className="h-4 w-4" />
                      </div>
                      <div className="min-w-0">
                        <div className="truncate font-medium text-gray-900 dark:text-gray-100">
                          {payment.invoice_details?.contact?.name || payment.contact_name}
                        </div>
                        <div className="truncate text-xs text-gray-500">
                          {payment.invoice_details?.number
                            ? t('billing.payments.invoiceNumber', { number: payment.invoice_details.number })
                            : t('billing.payments.noInvoice')}
                        </div>
                      </div>
                    </div>
                    <div className="shrink-0 text-right">
                      <div className="whitespace-nowrap font-semibold text-gray-900 dark:text-gray-100">{formatDT(payment.amount)}</div>
                      <div className="whitespace-nowrap text-xs text-gray-500">{formatDate(payment.payment_date)}</div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyState icon={CheckCircle} title={t('billing.noPayments')} />
            )}
          </div>
        </div>
      </div>

      {/* Quick actions */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {quickActions.map((action) => (
          <Link key={action.to} to={action.to} className="group">
            <div className="flex h-full items-center gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm transition-all hover:-translate-y-0.5 hover:shadow-md dark:border-gray-700 dark:bg-gray-800">
              <div
                className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-lg ${
                  action.accent === 'orange'
                    ? 'bg-orange-50 text-orange-600 dark:bg-orange-500/10'
                    : action.accent === 'blue'
                    ? 'bg-brand-50 text-brand-600 dark:bg-brand-500/10'
                    : action.accent === 'green'
                    ? 'bg-green-50 text-green-600 dark:bg-green-500/10'
                    : 'bg-purple-50 text-purple-600 dark:bg-purple-500/10'
                }`}
              >
                <action.icon className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <h4 className="font-medium text-gray-900 dark:text-gray-100">{action.title}</h4>
                {action.desc && <p className="truncate text-xs text-gray-500">{action.desc}</p>}
              </div>
            </div>
          </Link>
        ))}
      </div>
    </div>
  )
}

export default BillingDashboard