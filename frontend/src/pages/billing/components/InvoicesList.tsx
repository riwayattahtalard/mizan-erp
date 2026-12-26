import React, { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { useServerSort, SortHead } from '../../../components/ui/SortHead'
import {
  FileText,
  Plus,
  Edit,
  Trash2,
  Eye,
  Download,
  CheckCircle,
  Search,
} from 'lucide-react'
import { toast } from 'react-hot-toast'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDT } from '../../../utils/currency'
import { PageHeader, FilterBar, StatusBadge, EmptyState, invoiceTone } from './ui'
import { formatDate } from '../../../utils/date'
import MonthlyInvoicesModal from './MonthlyInvoicesModal'
import RemindersModal from './RemindersModal'
import { CalendarClock, BellRing, MessageCircle } from 'lucide-react'
import PageTabs from '../../../components/navigation/PageTabs'

interface Invoice {
  id: number
  invoice_number: string
  contact: number
  contact_name: string
  contact_company: string
  issue_date: string
  due_date: string
  status: 'draft' | 'open' | 'paid' | 'partially_paid' | 'overdue' | 'cancelled'
  subtotal_amount: number
  tax_amount: number
  total_amount: number
  is_overdue: boolean
  description?: string
}

const ONGLETS = [{ label: 'Factures & devis', href: '/billing' }, { label: 'Passages à facturer', href: '/facturation' }]

const InvoicesList: React.FC = () => {
  const [showMonthly, setShowMonthly] = useState(false)
  const [showReminders, setShowReminders] = useState(false)
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchTerm, setSearchTerm] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [currentPage, setCurrentPage] = useState(1)
  const { ordering, toggle } = useServerSort('-invoice_date')
  const onSort = (f: string) => { toggle(f); setCurrentPage(1) }

  // Débounce de la recherche : on relance la requête 300ms après la dernière
  // frappe (et on revient à la page 1). Sans ça, chaque lettre rechargeait la
  // liste et l'écran de chargement démontait le champ → perte du focus.
  useEffect(() => {
    const handle = setTimeout(() => {
      setDebouncedSearch(searchTerm.trim())
      setCurrentPage(1)
    }, 300)
    return () => clearTimeout(handle)
  }, [searchTerm])

  const { data, isLoading, error } = useQuery({
    queryKey: ['invoices', {
      search: debouncedSearch,
      status: statusFilter,
      ordering,
      page: currentPage
    }],
    queryFn: () => apiService.get('/billing/invoices/', {
      params: {
        search: debouncedSearch || undefined,
        status: statusFilter || undefined,
        ordering,
        page: currentPage
      }
    }),
    // Garde la liste précédente pendant le rechargement -> pas de spinner plein
    // écran qui démonterait la barre de recherche.
    placeholderData: keepPreviousData,
  })

  const invoices = data?.results || []
  const totalPages = Math.ceil((data?.count || 0) / 20)

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.delete(`/billing/invoices/${id}/`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      toast.success(t('billing.invoices.messages.deleteSuccess'))
    },
    onError: (error: any) => {
      console.error('Error deleting invoice:', error)
      toast.error(error.response?.data?.error || error.response?.data?.message
        || t('billing.invoices.errors.deleteFailed'))
    }
  })

  // Confirme la facture (brouillon -> ouverte) : attribue le numéro légal, sans email.
  const validateMutation = useMutation({
    mutationFn: (id: number) => apiService.post(`/billing/invoices/${id}/validate/`),
    onSuccess: (data: any) => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['billing-stats'] })
      toast.success(t('billing.invoices.messages.validateSuccess', { number: data?.invoice_number || '' }))
    },
    onError: (error: any) => {
      console.error('Error validating invoice:', error)
      toast.error(error.response?.data?.error || error.response?.data?.message || t('billing.invoices.errors.validateFailed'))
    }
  })

  const handleDelete = (invoice: Invoice) => {
    if (window.confirm(t('billing.invoices.confirmDelete', { number: invoice.invoice_number }))) {
      deleteMutation.mutate(invoice.id)
    }
  }

  const handleValidate = (invoice: Invoice) => {
    if (window.confirm(t('billing.invoices.confirmValidate'))) {
      validateMutation.mutate(invoice.id)
    }
  }

  const handleDownload = async (invoice: Invoice) => {
    try {
      await apiService.downloadInvoicePdf(invoice)
    } catch (error) {
      console.error('Error downloading invoice PDF:', error)
      toast.error(t('billing.invoices.errors.downloadFailed', 'Échec du téléchargement du PDF'))
    }
  }

  // Relance SMS : envoi immédiat via la passerelle configurée de la société.
  // MASQUÉ pour l'instant (WhatsApp suffit) — backend prêt, réactiver au besoin.
  // @ts-ignore -- conservé volontairement
  const _handleSms = async (invoice: Invoice) => {
    try {
      const r = await apiService.sendInvoiceSms(invoice.id)
      toast.success(r.message || t('billing.invoices.sms.sent', 'SMS envoyé.'))
    } catch (error: any) {
      toast.error(error?.response?.data?.error || t('errors.generic'))
    }
  }

  // Ouvre WhatsApp avec un message de relance pré-rempli (l'utilisateur envoie
  // depuis son propre compte — gratuit, aucun envoi automatique).
  const handleWhatsapp = async (invoice: Invoice) => {
    try {
      const { url, has_phone } = await apiService.getInvoiceWhatsappLink(invoice.id)
      if (!has_phone) {
        toast(t('billing.invoices.whatsapp.noPhone', 'Ce client n’a pas de téléphone : choisissez le contact dans WhatsApp.'))
      }
      window.open(url, '_blank')
    } catch (error: any) {
      toast.error(error?.response?.data?.error || t('errors.generic'))
    }
  }

  if (isLoading) {
    return (
      <div className="flex h-64 items-center justify-center">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (error) {
    return (
      <div className="py-12 text-center">
        <p className="text-red-600">{t('errors.generic')}</p>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageTabs tabs={ONGLETS} />
      <PageHeader
        icon={FileText}
        title={t('billing.invoices.title')}
        subtitle={t('billing.invoices.subtitle', { count: data?.count || 0 })}
        accent="blue"
        actions={
          <div className="flex items-center gap-2">
            <Button variant="outline" onClick={() => setShowReminders(true)}>
              <BellRing className="mr-2 h-4 w-4" />
              {t('billing.reminders.button')}
            </Button>
            <Button variant="outline" onClick={() => setShowMonthly(true)}>
              <CalendarClock className="mr-2 h-4 w-4" />
              {t('billing.monthly.button')}
            </Button>
            <Link to="/billing/invoices/new">
              <Button variant="primary">
                <Plus className="mr-2 h-4 w-4" />
                {t('billing.invoices.actions.create')}
              </Button>
            </Link>
          </div>
        }
      />

      {/* Filters */}
      <FilterBar>
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <Input
            type="text"
            placeholder={t('billing.invoices.search.placeholder')}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="pl-10"
          />
        </div>

        <select
          value={statusFilter}
          onChange={(e) => { setStatusFilter(e.target.value); setCurrentPage(1) }}
          className="input sm:w-56"
        >
          <option value="">{t('billing.invoices.filters.allStatuses')}</option>
          <option value="draft">{t('billing.invoices.status.draft')}</option>
          <option value="open">{t('billing.invoices.status.open')}</option>
          <option value="partially_paid">{t('billing.invoices.status.partially_paid')}</option>
          <option value="paid">{t('billing.invoices.status.paid')}</option>
          <option value="overdue">{t('billing.invoices.status.overdue')}</option>
          <option value="cancelled">{t('billing.invoices.status.cancelled')}</option>
        </select>
      </FilterBar>

      {/* Invoices Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="table-header">
              <tr>
                <SortHead field="invoice_number" ordering={ordering} onSort={onSort}>{t('billing.invoices.fields.number')}</SortHead>
                <SortHead field="contact__name" ordering={ordering} onSort={onSort}>{t('billing.invoices.fields.contact')}</SortHead>
                <SortHead field="invoice_date" ordering={ordering} onSort={onSort}>{t('billing.invoices.fields.issueDate')}</SortHead>
                <SortHead field="due_date" ordering={ordering} onSort={onSort}>{t('billing.invoices.fields.dueDate')}</SortHead>
                <SortHead field="total_amount" ordering={ordering} onSort={onSort}>{t('billing.invoices.fields.amount')}</SortHead>
                <SortHead field="status" ordering={ordering} onSort={onSort}>{t('billing.invoices.fields.status')}</SortHead>
                <th className="table-head text-right">{t('common.actions')}</th>
              </tr>
            </thead>
            <tbody>
              {invoices.map((invoice: Invoice) => (
                <tr key={invoice.id} className="table-row">
                  <td className="table-cell">
                    <div className="font-medium text-gray-900">{invoice.invoice_number}</div>
                    {invoice.description && (
                      <div className="text-sm text-gray-500">{invoice.description}</div>
                    )}
                  </td>
                  <td className="table-cell">
                    <div>
                      <div className="font-medium text-gray-900">{invoice.contact_name}</div>
                      <div className="text-sm text-gray-500">{invoice.contact_company}</div>
                    </div>
                  </td>
                  <td className="table-cell">
                    <span className="text-sm text-gray-900">
                      {formatDate(invoice.issue_date)}
                    </span>
                  </td>
                  <td className="table-cell">
                    <div className={invoice.is_overdue ? 'text-red-600 font-medium' : ''}>
                      {formatDate(invoice.due_date)}
                      {invoice.is_overdue && (
                        <div className="text-xs text-red-500">{t('billing.invoices.overdue')}</div>
                      )}
                    </div>
                  </td>
                  <td className="table-cell">
                    <div>
                      <span className="font-medium text-gray-900">
                        {formatDT(invoice.total_amount)}
                      </span>
                      {invoice.tax_amount > 0 && (
                        <div className="text-xs text-gray-500">
                          {t('billing.invoices.includingTax', { amount: formatDT(invoice.tax_amount) })}
                        </div>
                      )}
                    </div>
                  </td>
                  <td className="table-cell">
                    <StatusBadge
                      tone={invoiceTone(invoice.status)}
                      label={t(`billing.invoices.status.${invoice.status}`)}
                    />
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center justify-end space-x-2">
                      <Link to={`/billing/invoices/${invoice.id}`}>
                        <Button variant="outline" size="sm" title={t('common.view')}>
                          <Eye className="h-4 w-4" />
                        </Button>
                      </Link>
                      {invoice.status === 'draft' && (
                        <>
                          <Link to={`/billing/invoices/${invoice.id}/edit`}>
                            <Button variant="outline" size="sm" title={t('common.edit')}>
                              <Edit className="h-4 w-4" />
                            </Button>
                          </Link>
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
                        </>
                      )}
                      {(invoice.status === 'open' || invoice.status === 'partially_paid' || invoice.status === 'paid') && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => handleDownload(invoice)}
                          title={t('billing.invoices.actions.download')}
                        >
                          <Download className="h-4 w-4" />
                        </Button>
                      )}
                      {(invoice.status === 'open' || invoice.status === 'partially_paid' || invoice.status === 'overdue') && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => handleWhatsapp(invoice)}
                          title={t('billing.invoices.whatsapp.title', 'Relancer par WhatsApp')}
                          className="text-green-600 hover:text-green-700"
                        >
                          <MessageCircle className="h-4 w-4" />
                        </Button>
                      )}
                      {invoice.status === 'draft' && (
                        <Button 
                          variant="outline" 
                          size="sm" 
                          onClick={() => handleDelete(invoice)}
                          disabled={deleteMutation.isPending}
                          title={t('common.delete')}
                          className="text-red-600 hover:text-red-700"
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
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
          <div className="flex items-center justify-between border-t border-gray-200 px-6 py-4 dark:border-gray-700">
            <div className="text-sm text-gray-600 dark:text-gray-400">
              {t('common.pagination.showing', {
                start: ((currentPage - 1) * 20) + 1,
                end: Math.min(currentPage * 20, data?.count || 0),
                total: data?.count || 0
              })}
            </div>
            <div className="flex items-center space-x-2">
              <Button
                variant="outline"
                size="sm"
                disabled={currentPage === 1}
                onClick={() => setCurrentPage(currentPage - 1)}
              >
                {t('common.previous')}
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={currentPage === totalPages}
                onClick={() => setCurrentPage(currentPage + 1)}
              >
                {t('common.next')}
              </Button>
            </div>
          </div>
        )}

        {invoices.length === 0 && (
          <EmptyState
            icon={FileText}
            title={t('billing.invoices.noInvoices')}
            action={
              <Link to="/billing/invoices/new">
                <Button variant="primary">
                  <Plus className="mr-2 h-4 w-4" />
                  {t('billing.invoices.actions.createFirst')}
                </Button>
              </Link>
            }
          />
        )}
      </div>
      {showMonthly && <MonthlyInvoicesModal onClose={() => setShowMonthly(false)} />}
      {showReminders && <RemindersModal onClose={() => setShowReminders(false)} />}
    </div>
  )
}

export default InvoicesList