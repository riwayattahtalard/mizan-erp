import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { FileText, Save, X, Plus, Trash, Receipt } from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import ContactSelect from '../../../components/ui/ContactSelect'
import ArticleSelect, { ArticleOption } from '../../../components/ui/ArticleSelect'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDT } from '../../../utils/currency'
import { PageHeader, FormSection, StickyActions } from './ui'
import { apiErrorMessage } from '../../../utils/apiError'

interface InvoiceItem {
  id?: number
  article?: number | null
  article_name: string   // produit saisi dans le champ Article (catalogue ou libre)
  description: string     // détail complémentaire, indépendant du champ Article
  quantity: number
  unit_price: number
  total: number
}

interface InvoiceFormData {
  contact: string
  issue_date: string
  due_date: string
  notes: string
  items: InvoiceItem[]
  subtotal: number
  tax_rate: number
  tax_amount: number
  fodec_rate: number
  fodec_amount: number
  stamp_duty: number
  total_amount: number
}

const InvoiceForm: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams()
  const isEdit = Boolean(id)
  // « Nouvelle facture » depuis une fiche client : ?contact=<id> pré-sélectionne le client.
  const [searchParams] = useSearchParams()
  const presetContact = isEdit ? '' : (searchParams.get('contact') || '')

  const [formData, setFormData] = useState<InvoiceFormData>({
    contact: presetContact,
    issue_date: new Date().toISOString().split('T')[0],
    due_date: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString().split('T')[0],
    notes: '',
    items: [{ article: null, article_name: '', description: '', quantity: 1, unit_price: 0, total: 0 }],
    subtotal: 0,
    tax_rate: 19,
    tax_amount: 0,
    fodec_rate: 0,
    fodec_amount: 0,
    stamp_duty: 1,
    total_amount: 0
  })

  const { data: invoice, isLoading } = useQuery({
    queryKey: ['invoice', id],
    queryFn: () => apiService.get(`/billing/invoices/${id}/`),
    enabled: isEdit
  })

  const createMutation = useMutation({
    mutationFn: (data: any) => apiService.post('/billing/invoices/', data),
    onSuccess: () => {
      toast.success(t('billing.invoices.messages.createSuccess'))
      navigate('/billing/invoices')
    },
    onError: (error: any) => {
      console.error('Error creating invoice:', error)
      toast.error(apiErrorMessage(error, t('billing.invoices.errors.createFailed')))
    }
  })

  const updateMutation = useMutation({
    mutationFn: (data: any) => apiService.put(`/billing/invoices/${id}/`, data),
    onSuccess: () => {
      toast.success(t('billing.invoices.messages.updateSuccess'))
      navigate('/billing/invoices')
    },
    onError: (error: any) => {
      console.error('Error updating invoice:', error)
      toast.error(apiErrorMessage(error, t('billing.invoices.errors.updateFailed')))
    }
  })

  useEffect(() => {
    if (invoice) {
      // The API returns line items under `line_items` with tax_rate stored as a
      // fraction (0.19). Rebuild the form's single percentage rate from the first
      // line, and map each line to the form's item shape.
      const lines = invoice.line_items || invoice.items || []
      const items: InvoiceItem[] = lines.length
        ? lines.map((li: any) => ({
            id: li.id,
            article: li.article ?? null,
            // La désignation enregistrée revient dans le champ Article ; la
            // Description reste vide (champ indépendant).
            article_name: li.article ? '' : (li.description || ''),
            description: '',
            quantity: parseFloat(li.quantity) || 0,
            unit_price: parseFloat(li.unit_price) || 0,
            total: parseFloat(li.line_total ?? li.total) || 0,
          }))
        : [{ article: null, article_name: '', description: '', quantity: 1, unit_price: 0, total: 0 }]

      const taxRate = lines.length
        ? Math.round((parseFloat(lines[0].tax_rate) || 0) * 10000) / 100
        : 0
      const fodecRate = lines.length
        ? Math.round((parseFloat(lines[0].fodec_rate) || 0) * 10000) / 100
        : 0
      const subtotal = items.reduce((sum, it) => sum + it.total, 0)
      const tax_amount = subtotal * (taxRate / 100)
      const fodec_amount = subtotal * (fodecRate / 100)
      const stamp_duty = invoice.stamp_duty != null ? parseFloat(invoice.stamp_duty) : 1
      const stamp = subtotal > 0 ? stamp_duty : 0

      setFormData({
        contact: invoice.contact.id,
        issue_date: invoice.issue_date,
        due_date: invoice.due_date,
        notes: invoice.notes || '',
        items,
        subtotal,
        tax_rate: taxRate,
        tax_amount,
        fodec_rate: fodecRate,
        fodec_amount,
        stamp_duty,
        total_amount: subtotal + tax_amount + fodec_amount + stamp,
      })
    }
  }, [invoice])

  // Recompute totals from the given items and tax rate. The rate is passed
  // explicitly (not read from state) so a freshly-changed rate is used instead
  // of the stale value from the render closure.
  const calculateTotals = (items: InvoiceItem[], taxRate: number, stampDuty: number, fodecRate: number) => {
    const subtotal = items.reduce((sum, item) => sum + item.total, 0)
    const tax_amount = subtotal * (taxRate / 100)
    const fodec_amount = subtotal * (fodecRate / 100)
    // No stamp duty on an empty invoice, mirroring the backend.
    const stamp = subtotal > 0 ? stampDuty : 0
    const total_amount = subtotal + tax_amount + fodec_amount + stamp

    setFormData(prev => ({
      ...prev,
      subtotal,
      tax_amount,
      fodec_amount,
      total_amount
    }))
  }

  const updateItem = (index: number, field: keyof InvoiceItem, value: string | number | null) => {
    const updatedItems = [...formData.items]
    updatedItems[index] = { ...updatedItems[index], [field]: value }

    if (field === 'quantity' || field === 'unit_price') {
      updatedItems[index].total = updatedItems[index].quantity * updatedItems[index].unit_price
    }

    setFormData(prev => ({ ...prev, items: updatedItems }))
    calculateTotals(updatedItems, formData.tax_rate, formData.stamp_duty, formData.fodec_rate)
  }

  const selectArticle = (index: number, article: ArticleOption | null) => {
    const updatedItems = [...formData.items]
    const item = { ...updatedItems[index], article: article?.id ?? null }

    // Sélection catalogue : le nom de l'article devient le texte du champ Article
    // et le prix est pré-rempli. La Description (détail) n'est pas touchée.
    if (article) {
      item.unit_price = parseFloat(String(article.sale_price)) || 0
      item.article_name = article.name
    }
    item.total = item.quantity * item.unit_price

    updatedItems[index] = item
    setFormData(prev => ({ ...prev, items: updatedItems }))
    calculateTotals(updatedItems, formData.tax_rate, formData.stamp_duty, formData.fodec_rate)
  }

  // Client sous convention : en création, et tant que l'utilisateur n'a rien
  // saisi, les lignes reprennent l'article de la convention, la quantité du
  // mois, le prix (grille du client ou catalogue) et les dates de passage.
  const applyConventionLines = async (contactId: number) => {
    if (isEdit) return
    const untouched = formData.items.every(it => !it.article && !it.article_name && !it.unit_price)
    if (!untouched) return
    try {
      const data = await apiService.getConventionLines(contactId, formData.issue_date)
      if (!data.lines?.length) return
      const items: InvoiceItem[] = data.lines.map((l: any) => {
        const unit_price = parseFloat(l.unit_price) || 0
        return {
          article: l.article, article_name: l.article_name, description: l.description,
          quantity: l.quantity, unit_price, total: l.quantity * unit_price,
        }
      })
      setFormData(prev => ({ ...prev, items }))
      calculateTotals(items, formData.tax_rate, formData.stamp_duty, formData.fodec_rate)
      toast.success(t('billing.invoices.conventionApplied', { month: data.month }))
    } catch {
      // Pas bloquant : la facture se saisit à la main.
    }
  }

  const addItem = () => {
    const newItem: InvoiceItem = { article: null, article_name: '', description: '', quantity: 1, unit_price: 0, total: 0 }
    setFormData(prev => ({ ...prev, items: [...prev.items, newItem] }))
  }

  const removeItem = (index: number) => {
    if (formData.items.length > 1) {
      const updatedItems = formData.items.filter((_, i) => i !== index)
      setFormData(prev => ({ ...prev, items: updatedItems }))
      calculateTotals(updatedItems, formData.tax_rate, formData.stamp_duty, formData.fodec_rate)
    }
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    // The backend stores tax/FODEC per line as a fraction (0.19 / 0.01) and
    // recomputes totals from the lines, so push the single invoice-level rates
    // onto every line item.
    const taxFraction = (formData.tax_rate || 0) / 100
    const fodecFraction = (formData.fodec_rate || 0) / 100
    const payload = {
      ...formData,
      stamp_duty: formData.stamp_duty || 0,
      items: formData.items.map(item => ({
        article: item.article ?? null,
        // Désignation imprimée = nom du produit (Article) + détail (Description).
        description: [item.article_name, item.description].map(s => (s || '').trim()).filter(Boolean).join(' — '),
        quantity: item.quantity,
        unit_price: item.unit_price,
        tax_rate: taxFraction,
        fodec_rate: fodecFraction,
        apply_fodec: fodecFraction > 0,
      })),
    }
    if (isEdit) {
      updateMutation.mutate(payload)
    } else {
      createMutation.mutate(payload)
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageHeader
        icon={FileText}
        title={isEdit ? t('billing.invoices.editInvoice') : t('billing.invoices.createInvoice')}
        subtitle={isEdit ? t('billing.invoices.editInvoiceDesc') : t('billing.invoices.createInvoiceDesc')}
        accent="blue"
        actions={
          <Button variant="outline" onClick={() => navigate('/billing/invoices')}>
            <X className="mr-2 h-4 w-4" />
            {t('common.cancel')}
          </Button>
        }
      />

      <form onSubmit={handleSubmit} className="space-y-6">
        <FormSection icon={FileText} title={t('billing.invoices.basicInfo')} accent="blue">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <ContactSelect
                  label={t('billing.invoices.contact')}
                  value={formData.contact}
                  onChange={(contactId) => {
                    setFormData(prev => ({ ...prev, contact: contactId ? String(contactId) : '' }))
                    if (contactId) applyConventionLines(Number(contactId))
                  }}
                />
              </div>
              <div>
                <Input
                  label={`${t('billing.invoices.issueDate')} *`}
                  type="date"
                  value={formData.issue_date}
                  onChange={(e) => setFormData(prev => ({ ...prev, issue_date: e.target.value }))}
                  required
                />
              </div>
              <div>
                <Input
                  label={`${t('billing.invoices.dueDate')} *`}
                  type="date"
                  value={formData.due_date}
                  onChange={(e) => setFormData(prev => ({ ...prev, due_date: e.target.value }))}
                  required
                />
              </div>
              <div>
                <Input
                  label={t('billing.invoices.taxRate')}
                  type="number"
                  step="0.01"
                  value={formData.tax_rate || ''}
                  placeholder="0"
                  onChange={(e) => {
                    const tax_rate = parseFloat(e.target.value) || 0
                    setFormData(prev => ({ ...prev, tax_rate }))
                    calculateTotals(formData.items, tax_rate, formData.stamp_duty, formData.fodec_rate)
                  }}
                />
              </div>
              <div>
                <Input
                  label="FODEC %"
                  type="number"
                  step="0.01"
                  value={formData.fodec_rate || ''}
                  placeholder="0"
                  onChange={(e) => {
                    const fodec_rate = parseFloat(e.target.value) || 0
                    setFormData(prev => ({ ...prev, fodec_rate }))
                    calculateTotals(formData.items, formData.tax_rate, formData.stamp_duty, fodec_rate)
                  }}
                />
              </div>
              <div>
                <Input
                  label={t('billing.invoices.stampDuty')}
                  type="number"
                  step="0.001"
                  min="0"
                  value={formData.stamp_duty}
                  onChange={(e) => {
                    const stamp_duty = parseFloat(e.target.value) || 0
                    setFormData(prev => ({ ...prev, stamp_duty }))
                    calculateTotals(formData.items, formData.tax_rate, stamp_duty, formData.fodec_rate)
                  }}
                />
              </div>
            </div>
            <div className="mt-6">
              <label className="label">{t('billing.invoices.notes')}</label>
              <textarea
                value={formData.notes}
                onChange={(e) => setFormData(prev => ({ ...prev, notes: e.target.value }))}
                className="input"
                rows={3}
                placeholder={t('billing.invoices.notesPlaceholder')}
              />
            </div>
        </FormSection>

        <FormSection
          icon={Receipt}
          title={t('billing.invoices.items')}
          description={t('billing.invoices.itemsHint')}
          accent="purple"
          action={
            <Button type="button" variant="outline" size="sm" onClick={addItem}>
              <Plus className="mr-2 h-4 w-4" />
              {t('billing.invoices.addItem')}
            </Button>
          }
        >
            <div className="space-y-4">
              {formData.items.map((item, index) => (
                <div key={index} className="grid grid-cols-12 gap-4 items-end rounded-lg border border-gray-200 bg-gray-50/60 p-4 dark:border-gray-700 dark:bg-gray-700/30">
                  <div className="col-span-3">
                    <ArticleSelect
                      label={t('billing.invoices.article')}
                      placeholder={t('billing.invoices.selectArticle')}
                      value={item.article ?? null}
                      onChange={(article) => selectArticle(index, article)}
                      freeText={item.article_name}
                      onFreeTextChange={(text) => updateItem(index, 'article_name', text)}
                    />
                  </div>
                  <div className="col-span-3">
                    <Input
                      label={`${t('billing.invoices.itemDescription')} (${t('common.optional')})`}
                      value={item.description}
                      onChange={(e) => updateItem(index, 'description', e.target.value)}
                      placeholder={t('billing.invoices.itemDescriptionPlaceholder')}
                    />
                  </div>
                  <div className="col-span-1">
                    <Input
                      label={t('billing.invoices.quantity')}
                      type="number"
                      step="0.01"
                      value={item.quantity}
                      onChange={(e) => updateItem(index, 'quantity', parseFloat(e.target.value) || 0)}
                      required
                    />
                  </div>
                  <div className="col-span-2">
                    <Input
                      label={t('billing.invoices.unitPrice')}
                      type="number"
                      step="0.01"
                      value={item.unit_price || ''}
                      placeholder="0"
                      onChange={(e) => updateItem(index, 'unit_price', parseFloat(e.target.value) || 0)}
                      required
                    />
                  </div>
                  <div className="col-span-2">
                    <Input
                      label={t('billing.invoices.total')}
                      type="number"
                      value={item.total.toFixed(2)}
                      readOnly
                    />
                  </div>
                  <div className="col-span-1 flex justify-end pb-0.5">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => removeItem(index)}
                      disabled={formData.items.length === 1}
                      className="text-red-600 hover:text-red-700"
                    >
                      <Trash className="h-4 w-4" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>

            <div className="mt-6 flex justify-end">
              <div className="w-full max-w-xs space-y-2 rounded-xl border border-gray-200 bg-gray-50 p-4 dark:border-gray-700 dark:bg-gray-700/30">
                <div className="flex justify-between text-sm">
                  <span className="text-gray-600 dark:text-gray-400">{t('billing.invoices.subtotal')}</span>
                  <span className="font-medium">{formatDT(formData.subtotal)}</span>
                </div>
                <div className="flex justify-between text-sm">
                  <span className="text-gray-600 dark:text-gray-400">{t('billing.invoices.tax')} ({formData.tax_rate}%)</span>
                  <span className="font-medium">{formatDT(formData.tax_amount)}</span>
                </div>
                {formData.fodec_rate > 0 && (
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-gray-400">FODEC ({formData.fodec_rate}%)</span>
                    <span className="font-medium">{formatDT(formData.fodec_amount)}</span>
                  </div>
                )}
                <div className="flex justify-between text-sm">
                  <span className="text-gray-600 dark:text-gray-400">{t('billing.invoices.stampDuty')}</span>
                  <span className="font-medium">{formatDT(formData.subtotal > 0 ? formData.stamp_duty : 0)}</span>
                </div>
                <div className="flex justify-between border-t border-gray-200 pt-2 text-lg font-bold text-gray-900 dark:border-gray-600 dark:text-gray-100">
                  <span>{t('billing.invoices.total')}</span>
                  <span className="text-brand-600 dark:text-brand-400">{formatDT(formData.total_amount)}</span>
                </div>
              </div>
            </div>
        </FormSection>

        <StickyActions>
          <Button type="button" variant="outline" onClick={() => navigate('/billing/invoices')}>
            {t('common.cancel')}
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={createMutation.isPending || updateMutation.isPending}
          >
            <Save className="mr-2 h-4 w-4" />
            {isEdit ? t('common.update') : t('common.create')}
          </Button>
        </StickyActions>
      </form>
    </div>
  )
}

export default InvoiceForm