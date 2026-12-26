import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { DollarSign, Save, X, CreditCard, Banknote, CheckCircle, Wallet, FileText } from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDT } from '../../../utils/currency'
import { PageHeader, FormSection, StickyActions } from './ui'

interface PaymentFormData {
  invoice: string
  contact: string
  amount: number
  payment_method: string
  payment_date: string
  reference: string
  check_number: string
  bank_name: string
  notes: string
}

const PaymentForm: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams()
  const [searchParams] = useSearchParams()
  const isEdit = Boolean(id)
  const invoiceId = searchParams.get('invoice')

  const [formData, setFormData] = useState<PaymentFormData>({
    invoice: invoiceId || '',
    contact: '',
    amount: 0,
    payment_method: 'credit_card',
    payment_date: new Date().toISOString().split('T')[0],
    reference: '',
    check_number: '',
    bank_name: '',
    notes: ''
  })

  const { data: invoices } = useQuery({
    queryKey: ['invoices'],
    queryFn: () => apiService.get('/billing/invoices/')
  })

  const { data: contacts } = useQuery({
    queryKey: ['contacts'],
    queryFn: () => apiService.get('/contacts/')
  })

  const { data: selectedInvoice, isError: invoiceError } = useQuery({
    queryKey: ['invoice', formData.invoice],
    queryFn: () => apiService.get(`/billing/invoices/${formData.invoice}/`),
    enabled: Boolean(formData.invoice)
  })
  // Arrivé depuis une facture (?invoice=) : tant qu'elle n'est pas chargée, le
  // formulaire montrerait un choix de client obligatoire et vide, et le
  // navigateur bloquerait l'envoi sans rien dire. On attend donc la facture.
  const waitingInvoice = Boolean(invoiceId) && !isEdit && !selectedInvoice && !invoiceError

  const { data: payment, isLoading } = useQuery({
    queryKey: ['payment', id],
    queryFn: () => apiService.get(`/billing/payments/${id}/`),
    enabled: isEdit
  })

  const createMutation = useMutation({
    mutationFn: (data: PaymentFormData) => apiService.post('/billing/payments/', data),
    onSuccess: () => {
      navigate('/billing/payments')
    }
  })

  const updateMutation = useMutation({
    mutationFn: (data: PaymentFormData) => apiService.put(`/billing/payments/${id}/`, data),
    onSuccess: () => {
      navigate('/billing/payments')
    }
  })

  useEffect(() => {
    if (payment) {
      setFormData({
        invoice: payment.invoice?.id || '',
        contact: payment.contact?.id || '',
        amount: payment.amount || 0,
        payment_method: payment.payment_method || 'credit_card',
        payment_date: payment.payment_date || new Date().toISOString().split('T')[0],
        reference: payment.reference || '',
        check_number: payment.check_number || '',
        bank_name: payment.bank_name || '',
        notes: payment.notes || ''
      })
    }
  }, [payment])

  // Quand une facture est sélectionnée, on rattache le paiement à son client
  // et on pré-remplit le montant restant dû (en création).
  useEffect(() => {
    if (selectedInvoice) {
      setFormData(prev => ({
        ...prev,
        contact: selectedInvoice.contact != null ? String(selectedInvoice.contact) : prev.contact,
        amount: (!isEdit && !prev.amount)
          ? Number(selectedInvoice.remaining_amount ?? (Number(selectedInvoice.total_amount || 0) - Number(selectedInvoice.paid_amount || 0)))
          : prev.amount,
      }))
    }
  }, [selectedInvoice, isEdit])

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (isEdit) {
      updateMutation.mutate(formData)
    } else {
      createMutation.mutate(formData)
    }
  }

  const paymentMethods = [
    { value: 'credit_card', label: t('billing.payments.methods.credit_card'), icon: CreditCard },
    { value: 'bank_transfer', label: t('billing.payments.methods.bank_transfer'), icon: Banknote },
    { value: 'check', label: t('billing.payments.methods.check'), icon: CheckCircle },
    { value: 'traite', label: t('billing.payments.methods.traite'), icon: FileText },
    { value: 'cash', label: t('billing.payments.methods.cash'), icon: DollarSign }
  ]

  if (isLoading || waitingInvoice) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  const remainingAmount = selectedInvoice
    ? Number(selectedInvoice.remaining_amount ?? (Number(selectedInvoice.total_amount || 0) - Number(selectedInvoice.paid_amount || 0)))
    : 0

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Wallet}
        title={isEdit ? t('billing.payments.editPayment') : t('billing.payments.recordPayment')}
        subtitle={isEdit ? t('billing.payments.editPaymentDesc') : t('billing.payments.recordPaymentDesc')}
        accent="green"
        actions={
          <Button variant="outline" onClick={() => navigate('/billing/payments')}>
            <X className="mr-2 h-4 w-4" />
            {t('common.cancel')}
          </Button>
        }
      />

      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Payment Information */}
        <FormSection icon={Wallet} title={t('billing.payments.paymentInfo')} accent="green">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="label">
                  {t('billing.payments.invoice')}
                </label>
                {invoiceId ? (
                  // Paiement ouvert depuis une facture : facture verrouillée.
                  <input
                    type="text"
                    className="input bg-gray-100 cursor-not-allowed"
                    value={selectedInvoice ? `${selectedInvoice.invoice_number || ''} (${formatDT(remainingAmount)} ${t('billing.payments.remaining')})` : '…'}
                    disabled
                    readOnly
                  />
                ) : (
                  <select
                    value={formData.invoice}
                    onChange={(e) => setFormData(prev => ({ ...prev, invoice: e.target.value }))}
                    className="input"
                  >
                    <option value="">{t('billing.payments.noInvoice')}</option>
                    {invoices?.results?.map((invoice: any) => (
                      <option key={invoice.id} value={invoice.id}>
                        {invoice.invoice_number || invoice.number} - {invoice.contact_name || invoice.contact?.name} ({formatDT(invoice.remaining_amount ?? (invoice.total_amount - (invoice.paid_amount || 0)))} {t('billing.payments.remaining')})
                      </option>
                    ))}
                  </select>
                )}
                {selectedInvoice && (
                  <div className="mt-2 p-3 bg-brand-50 rounded-md">
                    <p className="text-sm text-brand-800">
                      <strong>{t('billing.invoices.totalAmount')}:</strong> {formatDT(selectedInvoice.total_amount)} |
                      <strong className="ml-2">{t('billing.payments.amountPaid')}:</strong> {formatDT(selectedInvoice.paid_amount)} |
                      <strong className="ml-2">{t('billing.payments.remaining')}:</strong> {formatDT(remainingAmount)}
                    </p>
                  </div>
                )}
              </div>
              <div>
                <label className="label">
                  {t('billing.payments.contact')} *
                </label>
                {selectedInvoice ? (
                  // Paiement rattaché à une facture : le client est celui de la facture (verrouillé).
                  <input
                    type="text"
                    className="input bg-gray-100 cursor-not-allowed"
                    value={selectedInvoice.contact_name || selectedInvoice.contact_details?.name || ''}
                    disabled
                    readOnly
                  />
                ) : (
                  <select
                    value={formData.contact}
                    onChange={(e) => setFormData(prev => ({ ...prev, contact: e.target.value }))}
                    className="input"
                    required
                  >
                    <option value="">{t('common.selectOption')}</option>
                    {contacts?.results?.map((contact: any) => (
                      <option key={contact.id} value={contact.id}>
                        {contact.name} - {contact.email}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <div>
                <Input
                  label={`${t('billing.payments.amount')} *`}
                  type="number"
                  step="0.01"
                  value={formData.amount || ''}
                  placeholder="0"
                  onChange={(e) => setFormData(prev => ({ ...prev, amount: parseFloat(e.target.value) || 0 }))}
                  required
                />
                {selectedInvoice && formData.amount > remainingAmount && (
                  <p className="text-sm text-yellow-600 mt-1">
                    {t('billing.payments.amountExceedsRemaining')}
                  </p>
                )}
              </div>
              <div>
                <Input
                  label={`${t('billing.payments.paymentDate')} *`}
                  type="date"
                  value={formData.payment_date}
                  onChange={(e) => setFormData(prev => ({ ...prev, payment_date: e.target.value }))}
                  required
                />
              </div>
            </div>
        </FormSection>

        {/* Payment Method */}
        <FormSection icon={CreditCard} title={t('billing.payments.paymentMethod')} accent="blue">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {paymentMethods.map((method) => {
                const IconComponent = method.icon
                const active = formData.payment_method === method.value
                return (
                  <label
                    key={method.value}
                    className={`flex items-center gap-3 rounded-lg border p-4 cursor-pointer transition-colors ${
                      active
                        ? 'border-brand-500 bg-brand-50 ring-1 ring-brand-500 dark:bg-brand-500/10'
                        : 'border-gray-300 hover:border-gray-400 dark:border-gray-600 dark:hover:border-gray-500'
                    }`}
                  >
                    <input
                      type="radio"
                      value={method.value}
                      checked={active}
                      onChange={(e) => setFormData(prev => ({ ...prev, payment_method: e.target.value }))}
                      className="sr-only"
                    />
                    <div className={`flex h-9 w-9 items-center justify-center rounded-lg ${active ? 'bg-brand-100 text-brand-600 dark:bg-brand-500/20 dark:text-brand-400' : 'bg-gray-100 text-gray-500 dark:bg-gray-700'}`}>
                      <IconComponent className="h-5 w-5" />
                    </div>
                    <span className="font-medium">{method.label}</span>
                  </label>
                )
              })}
            </div>
        </FormSection>

        {/* Additional Information */}
        <FormSection icon={FileText} title={t('billing.payments.additionalInfo')} accent="gray">
            <div className="space-y-4">
              <Input
                label={t('billing.payments.reference')}
                value={formData.reference}
                onChange={(e) => setFormData(prev => ({ ...prev, reference: e.target.value }))}
                placeholder={t('billing.payments.referencePlaceholder')}
              />
              {['check', 'traite'].includes(formData.payment_method) && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <Input
                    label={t('billing.payments.checkNumber')}
                    value={formData.check_number}
                    onChange={(e) => setFormData(prev => ({ ...prev, check_number: e.target.value }))}
                  />
                  <Input
                    label={t('billing.payments.bankName')}
                    value={formData.bank_name}
                    onChange={(e) => setFormData(prev => ({ ...prev, bank_name: e.target.value }))}
                  />
                </div>
              )}
              <div>
                <label className="label">{t('billing.payments.notes')}</label>
                <textarea
                  value={formData.notes}
                  onChange={(e) => setFormData(prev => ({ ...prev, notes: e.target.value }))}
                  className="input"
                  rows={3}
                  placeholder={t('billing.payments.notesPlaceholder')}
                />
              </div>
            </div>
        </FormSection>

        {/* Summary */}
        <div className="rounded-xl border border-green-200 bg-green-50 p-5 dark:border-green-500/30 dark:bg-green-500/10">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{t('billing.payments.paymentSummary')}</h3>
              <p className="text-sm text-gray-600 dark:text-gray-400">
                {selectedInvoice
                  ? (selectedInvoice.contact_name || selectedInvoice.contact_details?.name)
                  : (formData.contact && contacts?.results?.find((c: any) => c.id == formData.contact)?.name)}
                {selectedInvoice && (
                  <span className="ml-2">({t('billing.invoices.invoiceNumber', { number: selectedInvoice.invoice_number || selectedInvoice.number })})</span>
                )}
              </p>
            </div>
            <div className="text-right">
              <p className="text-2xl font-bold text-green-600 dark:text-green-400">{formatDT(formData.amount)}</p>
              <p className="text-sm text-gray-500">
                {paymentMethods.find(m => m.value === formData.payment_method)?.label}
              </p>
            </div>
          </div>
        </div>

        <StickyActions>
          <Button type="button" variant="outline" onClick={() => navigate('/billing/payments')}>
            {t('common.cancel')}
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={createMutation.isPending || updateMutation.isPending}
          >
            <Save className="mr-2 h-4 w-4" />
            {isEdit ? t('common.update') : t('billing.payments.recordPayment')}
          </Button>
        </StickyActions>
      </form>
    </div>
  )
}

export default PaymentForm