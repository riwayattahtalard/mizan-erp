import React from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  FileText,
  Edit,
  Download,
  Send,
  Trash,
  ArrowLeft,
  Calendar,
  User,
  DollarSign,
  CheckCircle,
  AlertCircle,
  AlertTriangle,
  Receipt,
  Wallet,
  Zap,
  Percent,
  Undo2,
  X
} from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDT } from '../../../utils/currency'
import { StatusBadge, invoiceTone, FormSection } from './ui'
import EInvoicePanel from './EInvoicePanel'
import { formatDate } from '../../../utils/date'

const InvoiceDetail: React.FC = () => {
  const { t } = useTranslation()
  const { id } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const { data: invoice, isLoading } = useQuery({
    queryKey: ['invoice', id],
    queryFn: () => apiService.get(`/billing/invoices/${id}/`)
  })

  const [creditNoteOpen, setCreditNoteOpen] = React.useState(false)

  const deleteMutation = useMutation({
    mutationFn: () => apiService.delete(`/billing/invoices/${id}/`),
    onSuccess: () => {
      toast.success(t('billing.invoices.messages.deleteSuccess'))
      navigate('/billing/invoices')
    },
    onError: (error: any) => {
      console.error('Error deleting invoice:', error)
      // Le backend explique pourquoi (numérotation légale) dans `error` : on
      // affiche son message plutôt qu'un « échec » qui n'apprend rien.
      toast.error(error.response?.data?.error || error.response?.data?.message
        || t('billing.invoices.errors.deleteFailed'))
    }
  })

  // Solde le reliquat d'un paiement partiel en retenue à la source (RS) :
  // paiement du montant restant entièrement retenu (net encaissé = 0),
  // comptabilisé en avance d'impôt (4364) côté comptabilité.
  const rsMutation = useMutation({
    mutationFn: (due: number) => apiService.post('/billing/payments/', {
      invoice: Number(id),
      amount: due.toFixed(3),
      withholding_amount: due.toFixed(3),
      payment_method: 'bank_transfer',
      payment_date: new Date().toISOString().slice(0, 10),
      reference: 'Retenue à la source',
      notes: 'Solde par retenue à la source (RS)',
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoice', id] })
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['payments'] })
      queryClient.invalidateQueries({ queryKey: ['billing-stats'] })
      toast.success(t('billing.payments.rsSuccess'))
    },
    onError: (error: any) => {
      console.error('Error recording RS payment:', error)
      toast.error(error.response?.data?.message || t('billing.payments.rsFailed'))
    }
  })

  // Total retenu à la source sur les règlements de la facture (0 si aucun).
  const rsTotal = (invoice?.payments || []).reduce(
    (sum: number, p: any) => sum + (p.status !== 'cancelled' ? parseFloat(p.withholding_amount || 0) : 0),
    0,
  )

  const handleRS = () => {
    const due = parseFloat(invoice.remaining_amount ?? 0) ||
      (parseFloat(invoice.total_amount || 0) - parseFloat(invoice.paid_amount || 0))
    if (due <= 0) return
    if (window.confirm(t('billing.payments.rsConfirm', { amount: formatDT(due) }))) {
      rsMutation.mutate(due)
    }
  }

  // Confirme la facture (brouillon -> ouverte) : attribue le numéro légal.
  // Aucune envoi email ici (action séparée).
  const validateMutation = useMutation({
    mutationFn: () => apiService.post(`/billing/invoices/${id}/validate/`),
    onSuccess: (data: any) => {
      queryClient.invalidateQueries({ queryKey: ['invoice', id] })
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['billing-stats'] })
      toast.success(t('billing.invoices.messages.validateSuccess', { number: data?.invoice_number || '' }))
    },
    onError: (error: any) => {
      console.error('Error validating invoice:', error)
      toast.error(error.response?.data?.error || error.response?.data?.message || t('billing.invoices.errors.validateFailed'))
    }
  })

  // (Ré)envoi par email d'une facture déjà validée — action manuelle.
  const emailMutation = useMutation({
    mutationFn: () => apiService.emailInvoice(Number(id)),
    onSuccess: (data: any) => toast.success(data?.message || t('billing.invoices.messages.emailSuccess')),
    onError: (error: any) => {
      console.error('Error emailing invoice:', error)
      toast.error(error.response?.data?.error || t('billing.invoices.errors.emailFailed'))
    }
  })

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (!invoice) {
    return (
      <div className="text-center py-12">
        <FileText className="h-16 w-16 text-gray-300 mx-auto mb-4" />
        <h3 className="text-lg font-medium text-gray-900 mb-2">
          {t('billing.invoices.notFound')}
        </h3>
        <p className="text-gray-500 mb-4">{t('billing.invoices.notFoundDesc')}</p>
        <Link to="/billing/invoices">
          <Button variant="primary">{t('billing.invoices.backToList')}</Button>
        </Link>
      </div>
    )
  }

  // Avoirs : ce document est-il lui-même un avoir, et que reste-t-il à avoirer ?
  const isCreditNote = invoice.document_type === 'credit_note'
  const creditNotes = invoice.credit_notes || []
  const creditedAmount = parseFloat(invoice.credited_amount || 0)
  const creditableAmount = parseFloat(invoice.creditable_amount ?? 0)
  const fullyCredited = creditedAmount > 0 && creditableAmount <= 0
  const canCreditNote = !isCreditNote && invoice.status !== 'draft'
    && invoice.status !== 'cancelled' && creditableAmount > 0

  const handleDelete = () => {
    // `invoice_number` et non `invoice.number` : l'API n'expose pas de champ
    // `number` pour une facture, si bien que la confirmation demandait de
    // supprimer « la facture  » — sans dire laquelle.
    if (window.confirm(t('billing.invoices.confirmDelete', { number: invoice?.invoice_number }))) {
      deleteMutation.mutate()
    }
  }

  const handleValidate = () => {
    if (window.confirm(t('billing.invoices.confirmValidate'))) {
      validateMutation.mutate()
    }
  }

  const handlePrint = async () => {
    if (!invoice) return
    try {
      await apiService.downloadInvoicePdf({
        id: invoice.id,
        contact_name: invoice.contact_details?.name,
        invoice_number: invoice.invoice_number || invoice.number,
        issue_date: invoice.issue_date || invoice.invoice_date,
      })
    } catch (error) {
      console.error('Error downloading invoice PDF:', error)
      toast.error(t('billing.invoices.errors.downloadFailed', 'Échec du téléchargement du PDF'))
    }
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between no-print">
        <div className="flex items-center space-x-3">
          <Button variant="outline" onClick={() => navigate('/billing/invoices')}>
            <ArrowLeft className="h-4 w-4" />
          </Button>
          <FileText className="h-8 w-8 text-brand-600" />
          <div>
            <h1 className="text-2xl font-bold text-gray-900">
              {t('billing.invoices.invoiceNumber', { number: invoice.invoice_number })}
            </h1>
            <p className="text-gray-600">{t('billing.invoices.invoiceDetails')}</p>
          </div>
        </div>
        <div className="flex items-center space-x-3">
          {invoice.status === 'draft' ? (
            <Button
              variant="primary"
              onClick={handleValidate}
              disabled={validateMutation.isPending}
            >
              <CheckCircle className="h-4 w-4 mr-2" />
              {t('billing.actions.validateOpen')}
            </Button>
          ) : (
            <Button
              variant="primary"
              onClick={() => emailMutation.mutate()}
              disabled={emailMutation.isPending}
              title={t('billing.actions.emailTooltip')}
            >
              <Send className="h-4 w-4 mr-2" />
              {emailMutation.isPending ? t('common.loading') : t('billing.actions.send')}
            </Button>
          )}
          <Button variant="outline" onClick={handlePrint} data-print-trigger>
            <Download className="h-4 w-4 mr-2" />
            {t('billing.actions.download')}
          </Button>
          <Link to={`/billing/invoices/${id}/edit`}>
            <Button variant="outline">
              <Edit className="h-4 w-4 mr-2" />
              {t('common.edit')}
            </Button>
          </Link>
          {/* Une facture numérotée ne se supprime pas : elle se corrige par un
              avoir. Seul le brouillon, qui n'existe pas fiscalement, s'efface. */}
          {canCreditNote && (
            <Button
              variant="outline"
              onClick={() => setCreditNoteOpen(true)}
              className="text-orange-600 hover:text-orange-700"
              title={t('billing.creditNote.tooltip')}
            >
              <Undo2 className="h-4 w-4 mr-2" />
              {t('billing.creditNote.action')}
            </Button>
          )}
          {invoice.status === 'draft' && (
            <Button
              variant="outline"
              onClick={handleDelete}
              disabled={deleteMutation.isPending}
              className="text-red-600 hover:text-red-700"
            >
              <Trash className="h-4 w-4 mr-2" />
              {t('common.delete')}
            </Button>
          )}
        </div>
      </div>

      {/* Lien entre l'avoir et sa facture d'origine, dans les deux sens. */}
      {isCreditNote && invoice.reversed_invoice && (
        <div className="no-print rounded-lg border border-orange-200 bg-orange-50 px-4 py-3 text-sm text-orange-900">
          <Undo2 className="mr-2 inline h-4 w-4" />
          {t('billing.creditNote.onInvoice')}{' '}
          <Link to={`/billing/invoices/${invoice.reversed_invoice}`} className="font-semibold underline">
            {invoice.reversed_invoice_number}
          </Link>
        </div>
      )}
      {!isCreditNote && creditNotes.length > 0 && (
        <div className="no-print rounded-lg border border-orange-200 bg-orange-50 px-4 py-3 text-sm text-orange-900">
          <div className="mb-1 font-semibold">
            {fullyCredited
              ? t('billing.creditNote.cancelledByCreditNote')
              : t('billing.creditNote.partiallyCredited', { amount: formatDT(creditedAmount) })}
          </div>
          <ul className="space-y-0.5">
            {creditNotes.map((note: any) => (
              <li key={note.id}>
                <Link to={`/billing/invoices/${note.id}`} className="underline">{note.invoice_number}</Link>
                {' — '}{formatDate(note.invoice_date)}{' — '}{formatDT(note.total_amount)}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Invoice Title - Printable */}
      <div className="invoice-printable print-only" style={{display: 'none'}}>
        <div className="text-center mb-6">
          <h1 className="text-3xl font-bold text-gray-900 mb-2">
            {t('billing.invoices.invoiceNumber', { number: invoice.invoice_number })}
          </h1>
          <div className="flex items-center justify-center">
            <StatusBadge tone={invoiceTone(invoice.status)} label={t(`billing.invoices.status.${invoice.status}`)} />
          </div>
        </div>
      </div>

      {/* Status Badge */}
      <div className="flex items-center justify-between no-print">
        <div className="flex items-center gap-2">
          <StatusBadge tone={invoiceTone(invoice.status)} label={t(`billing.invoices.status.${invoice.status}`)} />
          {invoice.status === 'draft' && (
            <span
              className="inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-700 dark:bg-amber-500/15 dark:text-amber-400"
              title={t('billing.invoices.mustConfirmForNumber')}
            >
              <AlertTriangle className="h-3.5 w-3.5" />
              {t('billing.invoices.mustConfirmForNumber')}
            </span>
          )}
        </div>
        {invoice.is_overdue && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-red-100 px-2.5 py-1 text-xs font-semibold text-red-700 dark:bg-red-500/15 dark:text-red-400">
            <AlertCircle className="h-3.5 w-3.5" />
            {t('billing.invoices.overdue')}
          </span>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Main Content */}
        <div className="lg:col-span-2 space-y-6 invoice-printable">
          {/* Invoice Info */}
          <FormSection icon={FileText} title={t('billing.invoices.invoiceInfo')} accent="blue">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="flex items-start space-x-3">
                  <User className="h-5 w-5 text-gray-400 mt-1" />
                  <div>
                    <p className="text-sm text-gray-600">{t('billing.invoices.contact')}</p>
                    <p className="font-medium">{invoice.contact_details?.name || 'N/A'}</p>
                    <p className="text-sm text-gray-500">{invoice.contact_details?.email || 'N/A'}</p>
                    {invoice.contact_details?.phone && (
                      <p className="text-sm text-gray-500">{invoice.contact_details.phone}</p>
                    )}
                    {invoice.contact_details?.company_name && (
                      <p className="text-sm text-gray-500">{invoice.contact_details.company_name}</p>
                    )}
                  </div>
                </div>
                <div className="flex items-center space-x-3">
                  <Calendar className="h-5 w-5 text-gray-400" />
                  <div>
                    <p className="text-sm text-gray-600">{t('billing.invoices.issueDate')}</p>
                    <p className="font-medium">{formatDate(invoice.issue_date)}</p>
                  </div>
                </div>
                <div className="flex items-center space-x-3">
                  <Calendar className="h-5 w-5 text-gray-400" />
                  <div>
                    <p className="text-sm text-gray-600">{t('billing.invoices.dueDate')}</p>
                    <p className={`font-medium ${invoice.is_overdue ? 'text-red-600' : ''}`}>
                      {formatDate(invoice.due_date)}
                    </p>
                  </div>
                </div>
                <div className="flex items-center space-x-3">
                  <DollarSign className="h-5 w-5 text-gray-400" />
                  <div>
                    <p className="text-sm text-gray-600">{t('billing.invoices.totalAmount')}</p>
                    <p className="font-medium text-lg">{formatDT(invoice.total_amount)}</p>
                  </div>
                </div>
              </div>
              {invoice.client_order_ref && (
                <div className="mt-6 pt-6 border-t dark:border-gray-700">
                  <p className="text-sm text-gray-600 mb-1 dark:text-gray-400">{t('billing.invoices.clientOrderRef')}</p>
                  <p className="text-gray-900 dark:text-gray-100">
                    {invoice.client_order_ref}{invoice.client_order_date ? ` — ${formatDate(invoice.client_order_date)}` : ''}
                  </p>
                </div>
              )}
              {invoice.notes && (
                <div className="mt-6 pt-6 border-t dark:border-gray-700">
                  <p className="text-sm text-gray-600 mb-2 dark:text-gray-400">{t('billing.invoices.notes')}</p>
                  <p className="text-gray-900 dark:text-gray-100">{invoice.notes}</p>
                </div>
              )}
              <InvoiceArchives invoiceId={invoice.id} />
          </FormSection>

          {/* Invoice Items */}
          <FormSection icon={Receipt} title={t('billing.invoices.items')} accent="purple">
              <div className="overflow-x-auto">
                <table className="table">
                  <thead className="table-header">
                    <tr>
                      <th className="table-head">{t('billing.invoices.itemDescription')}</th>
                      <th className="table-head text-right">{t('billing.invoices.quantity')}</th>
                      <th className="table-head text-right">{t('billing.invoices.unitPrice')}</th>
                      <th className="table-head text-right">{t('billing.invoices.total')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {invoice.line_items?.map((item: any, index: number) => (
                      <tr key={index} className="table-row">
                        <td className="table-cell">
                          <div className="font-medium">{item.description}</div>
                        </td>
                        <td className="table-cell text-right">{item.quantity}</td>
                        <td className="table-cell text-right">{formatDT(item.unit_price)}</td>
                        <td className="table-cell text-right font-medium">{formatDT(item.line_total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Totals */}
              <div className="mt-6 flex justify-end">
                <div className="w-full max-w-xs space-y-2 rounded-xl border border-gray-200 bg-gray-50 p-4 dark:border-gray-700 dark:bg-gray-700/30">
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-gray-400">{t('billing.invoices.subtotal')}</span>
                    <span className="font-medium">{formatDT(invoice.subtotal_ht)}</span>
                  </div>
                  {invoice.total_tax > 0 && (
                    <div className="flex justify-between text-sm">
                      <span className="text-gray-600 dark:text-gray-400">{t('billing.invoices.tax')}</span>
                      <span className="font-medium">{formatDT(invoice.total_tax)}</span>
                    </div>
                  )}
                  <div className="flex justify-between border-t border-gray-200 pt-2 text-lg font-bold text-gray-900 dark:border-gray-600 dark:text-gray-100">
                    <span>{t('billing.invoices.total')}</span>
                    <span className="text-brand-600 dark:text-brand-400">{formatDT(invoice.total_amount)}</span>
                  </div>
                </div>
              </div>
          </FormSection>
        </div>

        {/* Sidebar */}
        <div className="space-y-6 no-print">
          {/* Payment Status */}
          <FormSection icon={Wallet} title={t('billing.payments.paymentStatus')} accent="green">
              {invoice.status === 'paid' ? (
                <div className="text-center py-4">
                  <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-full bg-green-50 dark:bg-green-500/10">
                    <CheckCircle className="h-7 w-7 text-green-500" />
                  </div>
                  <p className="font-semibold text-green-700 dark:text-green-400">{t('billing.invoices.fullyPaid')}</p>
                  {invoice.payment_date && (
                    <p className="text-sm text-gray-500 mt-1">
                      {t('billing.payments.paidOn', {
                        date: formatDate(invoice.payment_date)
                      })}
                    </p>
                  )}
                  {rsTotal > 0 && (
                    <div className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-3 py-1 text-sm font-medium text-amber-700 dark:bg-amber-500/10 dark:text-amber-400">
                      <Percent className="h-3.5 w-3.5" />
                      {t('billing.payments.settledWithRS', { amount: formatDT(rsTotal) })}
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-gray-400">{t('billing.invoices.totalAmount')}</span>
                    <span className="font-medium">{formatDT(invoice.total_amount)}</span>
                  </div>
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-gray-400">{t('billing.payments.amountPaid')}</span>
                    <span className="font-medium">{formatDT(invoice.paid_amount)}</span>
                  </div>
                  {rsTotal > 0 && (
                    <div className="flex justify-between text-sm">
                      <span className="text-amber-600 dark:text-amber-400">{t('billing.payments.withholdingRS')}</span>
                      <span className="font-medium text-amber-600 dark:text-amber-400">{formatDT(rsTotal)}</span>
                    </div>
                  )}
                  {creditedAmount > 0 && (
                    <div className="flex justify-between text-sm">
                      <span className="text-orange-600">{t('billing.creditNote.credited')}</span>
                      <span className="font-medium text-orange-600">-{formatDT(creditedAmount)}</span>
                    </div>
                  )}
                  <div className="flex justify-between border-t border-gray-200 pt-2 text-lg font-bold dark:border-gray-600">
                    <span className="text-red-600">{t('billing.payments.amountDue')}</span>
                    <span className="text-red-600">
                      {formatDT(parseFloat(invoice.remaining_amount ?? 0) || (parseFloat(invoice.total_amount || 0) - parseFloat(invoice.paid_amount || 0)))}
                    </span>
                  </div>
                  <Link to={`/billing/payments/new?invoice=${invoice.id}`}>
                    <Button variant="primary" className="w-full mt-4">
                      <DollarSign className="h-4 w-4 mr-2" />
                      {t('billing.actions.recordPayment')}
                    </Button>
                  </Link>
                  {invoice.status === 'partially_paid' && (
                    <Button
                      variant="outline"
                      className="w-full"
                      onClick={handleRS}
                      disabled={rsMutation.isPending}
                      title={t('billing.payments.rsTooltip')}
                    >
                      <Percent className="h-4 w-4 mr-2" />
                      {t('billing.actions.settleRS')}
                    </Button>
                  )}
                </div>
              )}
          </FormSection>

          <EInvoicePanel invoiceId={invoice.id} invoiceStatus={invoice.status} />

          {/* Quick Actions */}
          <FormSection icon={Zap} title={t('common.quickActions')} accent="gray">
              <div className="space-y-3">
                <Link to={`/billing/invoices/${id}/edit`}>
                  <Button variant="outline" className="w-full">
                    <Edit className="h-4 w-4 mr-2" />
                    {t('billing.actions.editInvoice')}
                  </Button>
                </Link>
                <Button variant="outline" onClick={handlePrint} className="w-full">
                  <Download className="h-4 w-4 mr-2" />
                  {t('billing.actions.downloadPDF')}
                </Button>
                {invoice.status !== 'draft' && (
                  <Button
                    variant="outline"
                    onClick={() => emailMutation.mutate()}
                    disabled={emailMutation.isPending}
                    className="w-full"
                    title={t('billing.actions.emailTooltip')}
                  >
                    <Send className="h-4 w-4 mr-2" />
                    {emailMutation.isPending ? t('common.loading') : t('billing.actions.emailInvoice')}
                  </Button>
                )}
                {invoice.status === 'draft' && (
                  <Button
                    variant="outline"
                    onClick={handleValidate}
                    disabled={validateMutation.isPending}
                    className="w-full"
                  >
                    <CheckCircle className="h-4 w-4 mr-2" />
                    {t('billing.actions.validateOpen')}
                  </Button>
                )}
                {canCreditNote && (
                  <Button
                    variant="outline"
                    onClick={() => setCreditNoteOpen(true)}
                    className="w-full text-orange-600 hover:text-orange-700"
                  >
                    <Undo2 className="h-4 w-4 mr-2" />
                    {t('billing.creditNote.action')}
                  </Button>
                )}
                {invoice.status === 'draft' && (
                  <Button
                    variant="outline"
                    onClick={handleDelete}
                    disabled={deleteMutation.isPending}
                    className="w-full text-red-600 hover:text-red-700"
                  >
                    <Trash className="h-4 w-4 mr-2" />
                    {t('billing.actions.deleteInvoice')}
                  </Button>
                )}
              </div>
          </FormSection>
        </div>
      </div>

      {creditNoteOpen && (
        <CreditNoteModal
          invoice={invoice}
          onClose={() => setCreditNoteOpen(false)}
          onCreated={(created: any) => {
            setCreditNoteOpen(false)
            queryClient.invalidateQueries({ queryKey: ['invoice', id] })
            queryClient.invalidateQueries({ queryKey: ['invoices'] })
            queryClient.invalidateQueries({ queryKey: ['billing-stats'] })
            navigate(`/billing/invoices/${created.id}`)
          }}
        />
      )}
    </div>
  )
}

/**
 * Émission d'un avoir. Par défaut il contrepasse toute la facture ; en mode
 * partiel on choisit les lignes et les quantités (retour de marchandise, remise
 * accordée après coup, erreur sur une ligne).
 */
const CreditNoteModal: React.FC<{
  invoice: any
  onClose: () => void
  onCreated: (created: any) => void
}> = ({ invoice, onClose, onCreated }) => {
  const { t } = useTranslation()
  const lines = invoice.line_items || []
  const [partial, setPartial] = React.useState(false)
  const [reason, setReason] = React.useState('')
  const [quantities, setQuantities] = React.useState<Record<number, string>>(
    () => Object.fromEntries(lines.map((l: any) => [l.id, '0'])),
  )

  const lineTtc = (line: any, quantity: number) => {
    const ht = quantity * parseFloat(line.unit_price || 0)
      * (1 - parseFloat(line.discount_percent || 0) / 100)
    const fodec = line.apply_fodec ? ht * parseFloat(line.fodec_rate || 0) : 0
    return ht + fodec + ht * parseFloat(line.tax_rate || 0)
  }

  // Le timbre n'est pas restituable : il ne figure jamais sur un avoir.
  const fullTotal = parseFloat(invoice.total_amount || 0) - parseFloat(invoice.stamp_duty || 0)
  const partialTotal = lines.reduce(
    (sum: number, l: any) => sum + lineTtc(l, parseFloat(quantities[l.id] || '0') || 0), 0)
  const estimated = partial ? partialTotal : fullTotal

  const create = useMutation({
    mutationFn: () => apiService.createCreditNote(invoice.id, {
      reason: reason.trim() || undefined,
      items: partial
        ? lines
          .filter((l: any) => (parseFloat(quantities[l.id] || '0') || 0) > 0)
          .map((l: any) => ({ item: l.id, quantity: quantities[l.id] }))
        : undefined,
    }),
    onSuccess: (created: any) => {
      toast.success(t('billing.creditNote.created', { number: created.invoice_number }))
      onCreated(created)
    },
    onError: (error: any) => {
      toast.error(error.response?.data?.error || t('billing.creditNote.failed'))
    },
  })

  const disabled = create.isPending || estimated <= 0

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-lg bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-gray-200 px-5 py-3">
          <h2 className="font-semibold text-gray-900">
            {t('billing.creditNote.title', { number: invoice.invoice_number })}
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-4 px-5 py-4">
          <p className="rounded-md bg-orange-50 px-3 py-2 text-xs text-orange-800">
            {t('billing.creditNote.explain')}
          </p>

          <div className="flex gap-2">
            <button
              type="button" onClick={() => setPartial(false)}
              className={`flex-1 rounded-md border px-3 py-2 text-sm ${!partial ? 'border-brand-600 bg-brand-50 text-brand-700' : 'border-gray-300 text-gray-600'}`}
            >
              {t('billing.creditNote.modeFull')}
            </button>
            <button
              type="button" onClick={() => setPartial(true)}
              className={`flex-1 rounded-md border px-3 py-2 text-sm ${partial ? 'border-brand-600 bg-brand-50 text-brand-700' : 'border-gray-300 text-gray-600'}`}
            >
              {t('billing.creditNote.modePartial')}
            </button>
          </div>

          {partial && (
            <div className="overflow-hidden rounded-md border border-gray-200">
              <table className="w-full text-sm">
                <thead className="bg-gray-50">
                  <tr>
                    <th className="px-3 py-2 text-left text-xs font-semibold text-gray-600">{t('billing.creditNote.line')}</th>
                    <th className="px-3 py-2 text-right text-xs font-semibold text-gray-600">{t('billing.creditNote.invoicedQty')}</th>
                    <th className="px-3 py-2 text-right text-xs font-semibold text-gray-600">{t('billing.creditNote.creditedQty')}</th>
                    <th className="px-3 py-2 text-right text-xs font-semibold text-gray-600">{t('billing.creditNote.lineTtc')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {lines.map((line: any) => (
                    <tr key={line.id}>
                      <td className="px-3 py-2">{line.description}</td>
                      <td className="px-3 py-2 text-right tabular-nums text-gray-500">{parseFloat(line.quantity)}</td>
                      <td className="px-3 py-2 text-right">
                        <input
                          type="number" min="0" step="0.001" max={parseFloat(line.quantity)}
                          value={quantities[line.id] ?? '0'}
                          onChange={(e) => setQuantities({ ...quantities, [line.id]: e.target.value })}
                          className="w-24 rounded border border-gray-300 px-2 py-1 text-right text-sm"
                        />
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {formatDT(lineTtc(line, parseFloat(quantities[line.id] || '0') || 0))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">{t('billing.creditNote.reason')}</label>
            <input
              value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder={t('billing.creditNote.reasonPlaceholder')}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm"
            />
          </div>

          <div className="flex items-center justify-between rounded-md bg-gray-50 px-3 py-2">
            <span className="text-sm text-gray-600">{t('billing.creditNote.estimated')}</span>
            <span className="font-semibold text-gray-900">{formatDT(estimated)}</span>
          </div>

          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
            <Button variant="primary" onClick={() => create.mutate()} disabled={disabled}>
              <Undo2 className="mr-2 h-4 w-4" />
              {create.isPending ? t('common.loading') : t('billing.creditNote.confirm')}
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}

export default InvoiceDetail


/** PDF de la facture tels qu'émis par Odoo (archive légale), rangés dans la GED. */
const InvoiceArchives: React.FC<{ invoiceId: number }> = ({ invoiceId }) => {
  const { t } = useTranslation()
  const [docs, setDocs] = React.useState<any[]>([])
  React.useEffect(() => {
    let cancelled = false
    apiService.getDocuments({ owner_model: 'billing.invoice', owner_id: invoiceId })
      .then((d: any) => { if (!cancelled) setDocs(Array.isArray(d) ? d : []) })
      .catch(() => undefined)
    return () => { cancelled = true }
  }, [invoiceId])
  if (docs.length === 0) return null
  const open = async (doc: any) => {
    const path = (() => { try { return new URL(doc.file).pathname } catch { return doc.file } })()
    const url = await apiService.fetchProtectedMedia(`/api/v1${path}`)
    window.open(url, '_blank', 'noopener')
  }
  return (
    <div className="mt-6 pt-6 border-t dark:border-gray-700">
      <p className="text-sm text-gray-600 mb-2 dark:text-gray-400">{t('billing.invoices.archives')}</p>
      <ul className="space-y-1">
        {docs.map((d) => (
          <li key={d.id}>
            <button type="button" onClick={() => open(d)} className="text-brand-600 hover:underline text-sm">
              {d.title}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
