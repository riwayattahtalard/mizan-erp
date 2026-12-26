import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  DollarSign,
  Search,
  Filter,
  Plus,
  Eye,
  Edit,
  Calendar,
  CheckCircle,
  FileText,
  Wallet,
  X,
  ArrowUp,
  ArrowDown,
  ArrowUpDown,
  Stamp
} from 'lucide-react'
import { toast } from 'react-hot-toast'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDT } from '../../../utils/currency'
import { PageHeader, FilterBar, StatCard, StatusBadge, EmptyState, paymentTone } from './ui'
import { formatDate } from '../../../utils/date'

const PaymentsList: React.FC = () => {
  const { t } = useTranslation()
  const [searchTerm, setSearchTerm] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [dateFilter, setDateFilter] = useState('')
  const [page, setPage] = useState(1)
  const [ordering, setOrdering] = useState('-payment_date')
  const [detailPayment, setDetailPayment] = useState<any>(null)

  // Certificat de retenue à la source (paiements avec RS uniquement).
  const hasRS = (p: any) => parseFloat(p?.withholding_amount || 0) > 0
  const handleCertificate = async (p: any) => {
    try {
      await apiService.downloadRsCertificate(p.id)
    } catch (err) {
      console.error('RS certificate download failed:', err)
      toast.error(t('billing.payments.certFailed'))
    }
  }

  // Tri colonne : 1er clic = desc, 2e = asc, sur la même colonne on bascule.
  const toggleSort = (field: string) => {
    setOrdering((prev) => (prev === field ? `-${field}` : field))
    setPage(1)
  }

  // En-tête de colonne triable (avec indicateur de sens).
  const SortTh: React.FC<{ field: string; label: string; right?: boolean }> = ({ field, label, right }) => {
    const active = ordering === field || ordering === `-${field}`
    const desc = ordering === `-${field}`
    return (
      <th
        className="table-head cursor-pointer select-none hover:bg-gray-50"
        onClick={() => toggleSort(field)}
      >
        <span className={`inline-flex items-center gap-1 ${right ? 'justify-end w-full' : ''}`}>
          {label}
          {active
            ? (desc ? <ArrowDown className="h-3.5 w-3.5" /> : <ArrowUp className="h-3.5 w-3.5" />)
            : <ArrowUpDown className="h-3.5 w-3.5 text-gray-300" />}
        </span>
      </th>
    )
  }

  const { data: payments, isLoading } = useQuery({
    queryKey: ['payments', searchTerm, statusFilter, dateFilter, ordering, page],
    queryFn: () => apiService.get('/billing/payments/', {
      params: {
        search: searchTerm,
        status: statusFilter,
        date: dateFilter,
        ordering,
        page
      }
    })
  })

  // Totaux agrégés (toutes pages) pour les cartes de synthèse.
  const { data: summary } = useQuery({
    queryKey: ['payments-summary', searchTerm, statusFilter, dateFilter],
    queryFn: () => apiService.get('/billing/payments/summary/', {
      params: { search: searchTerm, status: statusFilter, date: dateFilter }
    })
  })

  const handleSearch = (value: string) => {
    setSearchTerm(value)
    setPage(1)
  }

  const handleStatusFilter = (status: string) => {
    setStatusFilter(status)
    setPage(1)
  }

  const handleDateFilter = (date: string) => {
    setDateFilter(date)
    setPage(1)
  }

  const getPaymentMethodIcon = (method: string) => {
    switch (method) {
      case 'credit_card':
        return <DollarSign className="h-4 w-4" />
      case 'bank_transfer':
        return <FileText className="h-4 w-4" />
      case 'check':
        return <CheckCircle className="h-4 w-4" />
      default:
        return <DollarSign className="h-4 w-4" />
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  const paymentsList = payments?.results || []
  const totalPages = Math.ceil((payments?.count || 0) / 10)

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Wallet}
        title={t('billing.payments.title')}
        subtitle={t('billing.payments.subtitle', { count: payments?.count || 0 })}
        accent="green"
        actions={
          <Link to="/billing/payments/new">
            <Button variant="primary">
              <Plus className="mr-2 h-4 w-4" />
              {t('billing.payments.recordPayment')}
            </Button>
          </Link>
        }
      />

      {/* Summary Stats */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard
          label={t('billing.payments.totalPayments')}
          value={summary?.count ?? payments?.count ?? 0}
          icon={DollarSign}
          accent="green"
        />
        <StatCard
          label={t('billing.payments.totalAmount')}
          value={formatDT(Number(summary?.total_amount || 0))}
          icon={CheckCircle}
          accent="blue"
        />
        <StatCard
          label={t('billing.payments.thisMonth')}
          value={formatDT(Number(summary?.this_month_amount || 0))}
          icon={Calendar}
          accent="purple"
        />
      </div>

      {/* Filters */}
      <FilterBar>
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <Input
            placeholder={t('billing.payments.searchPlaceholder')}
            value={searchTerm}
            onChange={(e) => handleSearch(e.target.value)}
            className="pl-10"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => handleStatusFilter(e.target.value)}
          className="input sm:w-48"
        >
          <option value="">{t('billing.payments.allStatuses')}</option>
          <option value="completed">{t('billing.payments.status.completed')}</option>
          <option value="pending">{t('billing.payments.status.pending')}</option>
          <option value="failed">{t('billing.payments.status.failed')}</option>
        </select>
        <Input
          type="date"
          value={dateFilter}
          onChange={(e) => handleDateFilter(e.target.value)}
          placeholder={t('billing.payments.filterByDate')}
          className="sm:w-44"
        />
        <Button
          variant="outline"
          onClick={() => {
            setSearchTerm('')
            setStatusFilter('')
            setDateFilter('')
            setPage(1)
          }}
        >
          <Filter className="mr-2 h-4 w-4" />
          {t('common.clearFilters')}
        </Button>
      </FilterBar>

      {/* Payments List */}
      <div className="card">
        <div className="card-content">
          {paymentsList.length > 0 ? (
            <>
              <div className="overflow-x-auto">
                <table className="table">
                  <thead className="table-header">
                    <tr>
                      <SortTh field="id" label={t('billing.payments.paymentId')} />
                      <th className="table-head">{t('billing.payments.invoice')}</th>
                      <th className="table-head">{t('billing.payments.contact')}</th>
                      <SortTh field="amount" label={t('billing.payments.amount')} />
                      <SortTh field="payment_method" label={t('billing.payments.method')} />
                      <SortTh field="payment_date" label={t('billing.payments.date')} />
                      <SortTh field="status" label={t('billing.payments.statusLabel')} />
                      <th className="table-head">{t('common.actions')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paymentsList.map((payment: any) => (
                      <tr key={payment.id} className="table-row">
                        <td className="table-cell">
                          <div className="font-medium">#{payment.id}</div>
                          {payment.reference && (
                            <div className="text-sm text-gray-500">{payment.reference}</div>
                          )}
                        </td>
                        <td className="table-cell">
                          {payment.invoice_details ? (
                            <Link
                              to={`/billing/invoices/${payment.invoice_details.id}`}
                              className="text-brand-600 hover:text-brand-800"
                            >
                              <div className="font-medium">{payment.invoice_details.number}</div>
                            </Link>
                          ) : (
                            <span className="text-gray-400">{t('billing.payments.noInvoice')}</span>
                          )}
                        </td>
                        <td className="table-cell">
                          {(payment.contact_name || payment.invoice_details?.contact?.name) ? (
                            <div className="font-medium">{payment.contact_name || payment.invoice_details?.contact?.name}</div>
                          ) : (
                            <span className="text-gray-400">{t('billing.payments.noContact')}</span>
                          )}
                        </td>
                        <td className="table-cell">
                          <span className="font-medium text-green-600">
                            {formatDT(payment.amount)}
                          </span>
                        </td>
                        <td className="table-cell">
                          <div className="flex items-center space-x-2">
                            {getPaymentMethodIcon(payment.payment_method)}
                            <span className="capitalize">
                              {t(`billing.payments.methods.${payment.payment_method}`) || payment.payment_method}
                            </span>
                          </div>
                        </td>
                        <td className="table-cell">
                          <div className="flex items-center space-x-2">
                            <Calendar className="h-4 w-4 text-gray-400" />
                            <span>{formatDate(payment.payment_date)}</span>
                          </div>
                        </td>
                        <td className="table-cell">
                          <StatusBadge
                            tone={paymentTone(payment.status)}
                            label={t(`billing.payments.status.${payment.status}`)}
                          />
                        </td>
                        <td className="table-cell">
                          <div className="flex items-center justify-end space-x-2">
                            <Button variant="outline" size="sm" title={t('common.view')} onClick={() => setDetailPayment(payment)}>
                              <Eye className="h-4 w-4" />
                            </Button>
                            {hasRS(payment) && (
                              <Button variant="outline" size="sm" title={t('billing.payments.certTooltip')} onClick={() => handleCertificate(payment)}>
                                <Stamp className="h-4 w-4 text-amber-600" />
                              </Button>
                            )}
                            {payment.status !== 'completed' && (
                              <Link to={`/billing/payments/${payment.id}/edit`}>
                                <Button variant="outline" size="sm" title={t('common.edit')}>
                                  <Edit className="h-4 w-4" />
                                </Button>
                              </Link>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Pagination */}
              {totalPages > 1 && (
                <div className="flex items-center justify-between mt-6 pt-6 border-t">
                  <div className="text-sm text-gray-700">
                    {t('common.showing')} {((page - 1) * 10) + 1} {t('common.to')} {Math.min(page * 10, payments?.count || 0)} {t('common.of')} {payments?.count || 0} {t('billing.payments.payments')}
                  </div>
                  <div className="flex items-center space-x-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setPage(page - 1)}
                      disabled={page === 1}
                    >
                      {t('common.previous')}
                    </Button>
                    <span className="px-3 py-1 text-sm">
                      {page} / {totalPages}
                    </span>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setPage(page + 1)}
                      disabled={page === totalPages}
                    >
                      {t('common.next')}
                    </Button>
                  </div>
                </div>
              )}
            </>
          ) : (
            <EmptyState
              icon={Wallet}
              title={
                searchTerm || statusFilter || dateFilter
                  ? t('billing.payments.noPaymentsFound')
                  : t('billing.payments.noPayments')
              }
              description={
                searchTerm || statusFilter || dateFilter
                  ? t('billing.payments.noPaymentsFoundDesc')
                  : t('billing.payments.noPaymentsDesc')
              }
              action={
                !searchTerm && !statusFilter && !dateFilter ? (
                  <Link to="/billing/payments/new">
                    <Button variant="primary">
                      <Plus className="mr-2 h-4 w-4" />
                      {t('billing.payments.recordFirstPayment')}
                    </Button>
                  </Link>
                ) : undefined
              }
            />
          )}
        </div>
      </div>

      {/* Détail du paiement */}
      {detailPayment && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={() => setDetailPayment(null)}>
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg max-h-[90vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between px-5 py-4 border-b border-gray-100">
              <div className="flex items-center gap-2">
                <DollarSign className="h-5 w-5 text-green-600" />
                <div>
                  <h2 className="font-semibold text-gray-900">{t('billing.payments.paymentInfo')}</h2>
                  <p className="text-xs text-gray-500">#{detailPayment.id}{detailPayment.reference ? ` · ${detailPayment.reference}` : ''}</p>
                </div>
              </div>
              <button onClick={() => setDetailPayment(null)} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
            </div>

            <div className="p-5 space-y-4 overflow-auto">
              <div className="flex items-center justify-between">
                <span className="text-2xl font-bold text-green-600">{formatDT(detailPayment.amount)}</span>
                <StatusBadge
                  tone={paymentTone(detailPayment.status)}
                  label={t(`billing.payments.status.${detailPayment.status}`)}
                />
              </div>

              <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
                {detailPayment.check_number && (
                  <div>
                    <dt className="text-gray-500">{t('billing.payments.checkNumber')}</dt>
                    <dd className="font-medium text-gray-900">{detailPayment.check_number}</dd>
                  </div>
                )}
                {detailPayment.bank_name && (
                  <div>
                    <dt className="text-gray-500">{t('billing.payments.bankName')}</dt>
                    <dd className="font-medium text-gray-900">{detailPayment.bank_name}</dd>
                  </div>
                )}
                <div>
                  <dt className="text-gray-500">{t('billing.payments.method')}</dt>
                  <dd className="font-medium text-gray-900">{t(`billing.payments.methods.${detailPayment.payment_method}`) || detailPayment.payment_method}</dd>
                </div>
                <div>
                  <dt className="text-gray-500">{t('billing.payments.paymentDate')}</dt>
                  <dd className="font-medium text-gray-900">{detailPayment.payment_date ? formatDate(detailPayment.payment_date) : '—'}</dd>
                </div>
                <div>
                  <dt className="text-gray-500">{t('billing.payments.invoice')}</dt>
                  <dd className="font-medium">
                    {detailPayment.invoice_details ? (
                      <Link to={`/billing/invoices/${detailPayment.invoice_details.id}`} className="text-brand-600 hover:text-brand-800">{detailPayment.invoice_details.number}</Link>
                    ) : <span className="text-gray-400">{t('billing.payments.noInvoice')}</span>}
                  </dd>
                </div>
                <div>
                  <dt className="text-gray-500">{t('billing.payments.contact')}</dt>
                  <dd className="font-medium text-gray-900">
                    {detailPayment.contact_name || detailPayment.invoice_details?.contact?.name || <span className="text-gray-400">{t('billing.payments.noContact')}</span>}
                  </dd>
                </div>
              </dl>

              {hasRS(detailPayment) && (
                <div className="flex items-center justify-between rounded-md bg-amber-50 px-3 py-2 text-sm">
                  <span className="text-amber-700">
                    {t('billing.payments.withholdingRS')} : <strong>{formatDT(detailPayment.withholding_amount)}</strong>
                  </span>
                  <Button variant="outline" size="sm" onClick={() => handleCertificate(detailPayment)}>
                    <Stamp className="h-4 w-4 mr-2 text-amber-600" />
                    {t('billing.payments.certButton')}
                  </Button>
                </div>
              )}

              {detailPayment.notes && (
                <div className="text-sm">
                  <dt className="text-gray-500">{t('billing.payments.notes')}</dt>
                  <dd className="text-gray-900 whitespace-pre-wrap mt-1">{detailPayment.notes}</dd>
                </div>
              )}
            </div>

            <div className="px-5 py-4 border-t border-gray-100 flex justify-end gap-2">
              {detailPayment.invoice_details && (
                <Link to={`/billing/invoices/${detailPayment.invoice_details.id}`}>
                  <Button variant="outline" size="sm"><FileText className="h-4 w-4 mr-1" />{t('billing.payments.invoice')}</Button>
                </Link>
              )}
              <Button variant="outline" size="sm" onClick={() => setDetailPayment(null)}>{t('common.close')}</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default PaymentsList