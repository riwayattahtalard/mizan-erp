import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { ClipboardList, Save, X, Plus, Trash, Receipt } from 'lucide-react'
import { toast } from 'react-hot-toast'

import { apiService } from '../../../services/api'
import { formatDT } from '../../../utils/currency'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { PageHeader, FormSection, StickyActions } from './ui'
import ContactSelect from '../../../components/ui/ContactSelect'
import ArticleSelect, { ArticleOption } from '../../../components/ui/ArticleSelect'

// Aligné sur le design de la facture : taux uniques (TVA %, FODEC %, Timbre) au
// niveau du devis, appliqués à toutes les lignes ; lignes épurées.
interface SalesOrderItem {
  id?: number
  article: number | null
  article_name: string   // produit saisi dans le champ Article (catalogue ou libre)
  description: string     // détail complémentaire, indépendant du champ Article
  quantity: number
  unit_price: number
  total: number
}

interface SalesOrderFormData {
  contact: string
  order_date: string
  validity_date: string
  payment_terms: string
  tax_regime: string
  notes: string
  items: SalesOrderItem[]
  subtotal: number
  tax_rate: number
  tax_amount: number
  fodec_rate: number
  fodec_amount: number
  stamp_duty: number
  total_amount: number
}

const SalesOrderForm: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams()
  const isEdit = Boolean(id)

  const [formData, setFormData] = useState<SalesOrderFormData>({
    contact: '',
    order_date: new Date().toISOString().split('T')[0],
    validity_date: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString().split('T')[0],
    payment_terms: 'immediate',
    tax_regime: 'normal',
    notes: '',
    items: [{ article: null, article_name: '', description: '', quantity: 1, unit_price: 0, total: 0 }],
    subtotal: 0,
    tax_rate: 19,
    tax_amount: 0,
    fodec_rate: 0,
    fodec_amount: 0,
    stamp_duty: 1,
    total_amount: 0,
  })

  const { data: salesOrder, isLoading } = useQuery({
    queryKey: ['sales-order', id],
    queryFn: () => apiService.get(`/billing/sales-orders/${id}/`),
    enabled: isEdit,
  })

  const showError = (error: any) => {
    const data = error?.response?.data
    const msg = typeof data === 'string'
      ? data
      : data?.detail || (data && Object.values(data)?.[0]) || 'Échec de l\'enregistrement du devis.'
    toast.error(Array.isArray(msg) ? msg[0] : String(msg))
  }

  const createMutation = useMutation({
    mutationFn: (data: any) => apiService.post('/billing/sales-orders/', data),
    onSuccess: () => {
      toast.success(t('billing.salesOrders.created'))
      navigate('/billing/sales-orders')
    },
    onError: showError,
  })

  const updateMutation = useMutation({
    mutationFn: (data: any) => apiService.put(`/billing/sales-orders/${id}/`, data),
    onSuccess: () => {
      toast.success(t('billing.salesOrders.updated'))
      navigate('/billing/sales-orders')
    },
    onError: showError,
  })

  useEffect(() => {
    if (salesOrder) {
      const lines = (salesOrder.line_items || [])
      const items: SalesOrderItem[] = lines.length > 0
        ? lines.map((li: any) => ({
            article: li.article ?? null,
            article_name: li.article ? '' : (li.description || ''),
            description: '',
            quantity: parseFloat(li.quantity) || 0,
            unit_price: parseFloat(li.unit_price) || 0,
            total: (parseFloat(li.quantity) || 0) * (parseFloat(li.unit_price) || 0),
          }))
        : [{ article: null, article_name: '', description: '', quantity: 1, unit_price: 0, total: 0 }]

      // Les taux uniques sont déduits de la première ligne (stockés en fraction).
      const taxRate = lines.length ? Math.round((parseFloat(lines[0].tax_rate) || 0) * 10000) / 100 : 0
      const fodecRate = lines.length ? Math.round((parseFloat(lines[0].fodec_rate) || 0) * 10000) / 100 : 0
      const subtotal = items.reduce((sum, it) => sum + it.total, 0)
      const tax_amount = subtotal * (taxRate / 100)
      const fodec_amount = subtotal * (fodecRate / 100)
      const stamp_duty = salesOrder.stamp_duty != null ? parseFloat(salesOrder.stamp_duty) : 1
      const stamp = subtotal > 0 ? stamp_duty : 0

      setFormData({
        contact: salesOrder.contact.id,
        order_date: salesOrder.order_date,
        validity_date: salesOrder.validity_date,
        payment_terms: salesOrder.payment_terms || 'immediate',
        tax_regime: salesOrder.tax_regime || 'normal',
        notes: salesOrder.notes || '',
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
  }, [salesOrder])

  // Recompute totals from items + the single rates. Rates are passed explicitly
  // so a freshly-changed value is used instead of the stale render closure.
  const calculateTotals = (items: SalesOrderItem[], taxRate: number, stampDuty: number, fodecRate: number) => {
    const subtotal = items.reduce((sum, item) => sum + item.total, 0)
    const tax_amount = subtotal * (taxRate / 100)
    const fodec_amount = subtotal * (fodecRate / 100)
    const stamp = subtotal > 0 ? stampDuty : 0
    const total_amount = subtotal + tax_amount + fodec_amount + stamp
    setFormData(prev => ({ ...prev, subtotal, tax_amount, fodec_amount, total_amount }))
  }

  const updateItem = (index: number, field: keyof SalesOrderItem, value: string | number | null) => {
    const updatedItems = [...formData.items]
    updatedItems[index] = { ...updatedItems[index], [field]: value }
    updatedItems[index].total = updatedItems[index].quantity * updatedItems[index].unit_price
    setFormData(prev => ({ ...prev, items: updatedItems }))
    calculateTotals(updatedItems, formData.tax_rate, formData.stamp_duty, formData.fodec_rate)
  }

  // Choix d'un article : auto-remplit le prix unitaire et la description.
  const selectArticle = (index: number, article: ArticleOption | null) => {
    const updatedItems = [...formData.items]
    const item = { ...updatedItems[index], article: article?.id ?? null }
    if (article) {
      item.unit_price = parseFloat(String(article.sale_price)) || 0
      item.article_name = article.name
    }
    item.total = item.quantity * item.unit_price
    updatedItems[index] = item
    setFormData(prev => ({ ...prev, items: updatedItems }))
    calculateTotals(updatedItems, formData.tax_rate, formData.stamp_duty, formData.fodec_rate)
  }

  const addItem = () => {
    const newItem: SalesOrderItem = { article: null, article_name: '', description: '', quantity: 1, unit_price: 0, total: 0 }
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
    // Le backend attend les lignes sous "line_items", avec les taux en fraction
    // (0.19 / 0.01). On pousse les taux uniques du devis sur chaque ligne.
    const taxFraction = (formData.tax_rate || 0) / 100
    const fodecFraction = (formData.fodec_rate || 0) / 100
    const payload: any = {
      contact: formData.contact,
      order_date: formData.order_date,
      validity_date: formData.validity_date,
      payment_terms: formData.payment_terms,
      tax_regime: formData.tax_regime,
      stamp_duty: formData.stamp_duty || 0,
      notes: formData.notes,
      line_items: formData.items.map((it) => ({
        article: it.article ?? null,
        description: [it.article_name, it.description].map(s => (s || '').trim()).filter(Boolean).join(' — '),
        quantity: it.quantity,
        unit_price: it.unit_price,
        tax_rate: taxFraction,
        fodec_rate: fodecFraction,
        apply_fodec: fodecFraction > 0,
        discount_percent: 0,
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
        icon={ClipboardList}
        title={isEdit ? t('billing.salesOrders.editOrder') : t('billing.salesOrders.createOrder')}
        subtitle={isEdit ? t('billing.salesOrders.editOrderDesc') : t('billing.salesOrders.createOrderDesc')}
        accent="orange"
        actions={
          <Button variant="outline" onClick={() => navigate('/billing/sales-orders')}>
            <X className="mr-2 h-4 w-4" />
            {t('common.cancel')}
          </Button>
        }
      />

      <form onSubmit={handleSubmit} className="space-y-6">
        <FormSection icon={ClipboardList} title={t('billing.salesOrders.basicInfo')} accent="orange">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <ContactSelect
                  label={t('billing.salesOrders.contact')}
                  required
                  value={formData.contact}
                  onChange={(contactId) =>
                    setFormData(prev => ({ ...prev, contact: contactId ? String(contactId) : '' }))
                  }
                />
              </div>
              <div>
                <Input
                  label={`${t('billing.salesOrders.orderDate')} *`}
                  type="date"
                  value={formData.order_date}
                  onChange={(e) => setFormData(prev => ({ ...prev, order_date: e.target.value }))}
                  required
                />
              </div>
              <div>
                <Input
                  label={`${t('billing.salesOrders.validityDate')} *`}
                  type="date"
                  value={formData.validity_date}
                  onChange={(e) => setFormData(prev => ({ ...prev, validity_date: e.target.value }))}
                  required
                />
              </div>
              <div>
                <label className="label">{t('billing.salesOrders.taxRegime')}</label>
                <select
                  value={formData.tax_regime}
                  onChange={(e) => setFormData(prev => ({ ...prev, tax_regime: e.target.value }))}
                  className="input"
                >
                  <option value="normal">{t('billing.salesOrders.taxRegimes.normal')}</option>
                  <option value="export">{t('billing.salesOrders.taxRegimes.export')}</option>
                  <option value="exempt">{t('billing.salesOrders.taxRegimes.exempt')}</option>
                </select>
              </div>
              <div>
                <label className="label">{t('billing.salesOrders.paymentTermsLabel')}</label>
                <select
                  value={formData.payment_terms}
                  onChange={(e) => setFormData(prev => ({ ...prev, payment_terms: e.target.value }))}
                  className="input"
                >
                  <option value="immediate">{t('billing.salesOrders.paymentTerms.immediate')}</option>
                  <option value="net_15">{t('billing.salesOrders.paymentTerms.net15')}</option>
                  <option value="net_30">{t('billing.salesOrders.paymentTerms.net30')}</option>
                  <option value="net_60">{t('billing.salesOrders.paymentTerms.net60')}</option>
                </select>
              </div>
              <div>
                <Input
                  label="TVA %"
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
                  label="Droit de Timbre"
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
              <label className="label">{t('billing.salesOrders.notes')}</label>
              <textarea
                value={formData.notes}
                onChange={(e) => setFormData(prev => ({ ...prev, notes: e.target.value }))}
                className="input"
                rows={3}
                placeholder={t('billing.salesOrders.notesPlaceholder')}
              />
            </div>
        </FormSection>

        <FormSection
          icon={Receipt}
          title={t('billing.salesOrders.items')}
          description={t('billing.salesOrders.itemsHint')}
          accent="purple"
          action={
            <Button type="button" variant="outline" size="sm" onClick={addItem}>
              <Plus className="mr-2 h-4 w-4" />
              {t('billing.salesOrders.addItem')}
            </Button>
          }
        >
            <div className="space-y-4">
              {formData.items.map((item, index) => (
                <div key={index} className="grid grid-cols-12 gap-4 items-end rounded-lg border border-gray-200 bg-gray-50/60 p-4 dark:border-gray-700 dark:bg-gray-700/30">
                  <div className="col-span-3">
                    <ArticleSelect
                      label={t('billing.salesOrders.article')}
                      placeholder={t('billing.salesOrders.selectArticle')}
                      value={item.article ?? null}
                      onChange={(article) => selectArticle(index, article)}
                      freeText={item.article_name}
                      onFreeTextChange={(text) => updateItem(index, 'article_name', text)}
                    />
                  </div>
                  <div className="col-span-4">
                    <Input
                      label={`${t('billing.salesOrders.itemDescription')} (${t('common.optional')})`}
                      value={item.description}
                      onChange={(e) => updateItem(index, 'description', e.target.value)}
                      placeholder={t('billing.salesOrders.itemDescriptionPlaceholder')}
                    />
                  </div>
                  <div className="col-span-2">
                    <Input
                      label={t('billing.salesOrders.quantity')}
                      type="number"
                      step="0.01"
                      value={item.quantity}
                      onChange={(e) => updateItem(index, 'quantity', parseFloat(e.target.value) || 0)}
                      required
                    />
                  </div>
                  <div className="col-span-2">
                    <Input
                      label={t('billing.salesOrders.unitPrice')}
                      type="number"
                      step="0.01"
                      value={item.unit_price || ''}
                      placeholder="0"
                      onChange={(e) => updateItem(index, 'unit_price', parseFloat(e.target.value) || 0)}
                      required
                    />
                  </div>
                  <div className="col-span-1">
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
                  <span className="text-gray-600 dark:text-gray-400">{t('billing.salesOrders.subtotal')}</span>
                  <span className="font-medium">{formatDT(formData.subtotal)}</span>
                </div>
                <div className="flex justify-between text-sm">
                  <span className="text-gray-600 dark:text-gray-400">TVA ({formData.tax_rate}%)</span>
                  <span className="font-medium">{formatDT(formData.tax_amount)}</span>
                </div>
                {formData.fodec_rate > 0 && (
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-gray-400">FODEC ({formData.fodec_rate}%)</span>
                    <span className="font-medium">{formatDT(formData.fodec_amount)}</span>
                  </div>
                )}
                <div className="flex justify-between text-sm">
                  <span className="text-gray-600 dark:text-gray-400">Droit de Timbre</span>
                  <span className="font-medium">{formatDT(formData.subtotal > 0 ? formData.stamp_duty : 0)}</span>
                </div>
                <div className="flex justify-between border-t border-gray-200 pt-2 text-lg font-bold text-gray-900 dark:border-gray-600 dark:text-gray-100">
                  <span>{t('billing.salesOrders.total')}</span>
                  <span className="text-orange-600 dark:text-orange-400">{formatDT(formData.total_amount)}</span>
                </div>
              </div>
            </div>
        </FormSection>

        <StickyActions>
          <Button type="button" variant="outline" onClick={() => navigate('/billing/sales-orders')}>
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

export default SalesOrderForm
