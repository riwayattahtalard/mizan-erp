import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Truck, Plus, Trash2, Download, FileText, X } from 'lucide-react'

import { apiService } from '../../../services/api'
import ContactSelect from '../../../components/ui/ContactSelect'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { useSort, SortTh } from '../../../components/ui/useSort'
import { PageHeader, EmptyState } from './ui'
import { formatDate } from '../../../utils/date'

// Bons de livraison : quantités livrées, sans montants (≠ facture).
// Création libre (lignes saisies) ou depuis une facture (lignes reprises).

interface DeliveryItem { description: string; quantity: string; unit: string }
const emptyItem = (): DeliveryItem => ({ description: '', quantity: '1', unit: '' })

const DeliveryNotesList: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [mode, setMode] = useState<'free' | 'invoice'>('free')
  const [contact, setContact] = useState<number | null>(null)
  const [invoiceId, setInvoiceId] = useState('')
  const [deliveryDate, setDeliveryDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [address, setAddress] = useState('')
  const [notes, setNotes] = useState('')
  const [items, setItems] = useState<DeliveryItem[]>([emptyItem()])

  const { data: notesList = [], isLoading } = useQuery<any[]>({
    queryKey: ['delivery-notes'], queryFn: () => apiService.getDeliveryNotes(),
  })
  // Factures récentes « saines » pour le mode « depuis une facture ».
  const { data: invoicesData } = useQuery({
    queryKey: ['delivery-invoices'],
    queryFn: () => apiService.get('/billing/invoices/', { params: { app_numbering: 'true', page_size: 50, ordering: '-invoice_date' } }),
    enabled: showForm && mode === 'invoice',
  })
  const invoices: any[] = invoicesData?.results ?? []

  const { sorted, sort, toggle } = useSort<any>(notesList, { key: 'delivery_date', dir: 'desc' })
  const refresh = () => qc.invalidateQueries({ queryKey: ['delivery-notes'] })

  const create = useMutation({
    mutationFn: () => mode === 'invoice'
      ? apiService.createDeliveryNoteFromInvoice(Number(invoiceId), deliveryDate)
      : apiService.createDeliveryNote({
          contact, delivery_date: deliveryDate, delivery_address: address, notes,
          items: items.filter((i) => i.description.trim())
            .map((i) => ({ description: i.description.trim(), quantity: i.quantity || '1', unit: i.unit })),
        }),
    onSuccess: (data) => {
      toast.success(t('billing.delivery.created', 'Bon de livraison {{number}} créé.', { number: data.number }))
      setShowForm(false)
      setContact(null); setInvoiceId(''); setAddress(''); setNotes(''); setItems([emptyItem()])
      refresh()
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('errors.generic')),
  })
  const remove = useMutation({
    mutationFn: (id: number) => apiService.deleteDeliveryNote(id),
    onSuccess: refresh,
  })

  const setItem = (i: number, k: keyof DeliveryItem, v: string) =>
    setItems((arr) => arr.map((it, j) => (j === i ? { ...it, [k]: v } : it)))

  const canSave = mode === 'invoice' ? Boolean(invoiceId)
    : Boolean(contact && items.some((i) => i.description.trim()))

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Truck}
        title={t('billing.delivery.title', 'Bons de livraison')}
        subtitle={t('billing.delivery.subtitle', 'Quantités livrées, signées à la réception — sans montants.')}
        accent="blue"
        actions={
          <button onClick={() => setShowForm(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700">
            <Plus className="h-4 w-4" /> {t('billing.delivery.new', 'Nouveau BL')}
          </button>
        }
      />

      {isLoading ? (
        <div className="flex h-40 items-center justify-center"><LoadingSpinner size="lg" /></div>
      ) : notesList.length === 0 ? (
        <EmptyState icon={Truck} title={t('billing.delivery.empty', 'Aucun bon de livraison')}
          description={t('billing.delivery.emptyHint', 'Créez-en un librement ou depuis une facture.')} />
      ) : (
        <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-gray-50"><tr>
              <SortTh k="number" label={t('billing.delivery.cols.number', 'N°')} sort={sort} onSort={toggle} />
              <SortTh k="contact_name" label={t('billing.delivery.cols.client', 'Client')} sort={sort} onSort={toggle} />
              <SortTh k="delivery_date" label={t('billing.delivery.cols.date', 'Date')} sort={sort} onSort={toggle} />
              <SortTh k="invoice_number" label={t('billing.delivery.cols.invoice', 'Facture liée')} sort={sort} onSort={toggle} />
              <th className="px-3 py-2 text-right text-xs font-semibold uppercase text-gray-600">{t('billing.delivery.cols.lines', 'Lignes')}</th>
              <th className="px-3 py-2 text-right text-xs font-semibold uppercase text-gray-600">{t('common.actions', 'Actions')}</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {sorted.map((n) => (
                <tr key={n.id} className="hover:bg-gray-50">
                  <td className="px-3 py-2 font-medium text-gray-900">{n.number}</td>
                  <td className="px-3 py-2">{n.contact_name}</td>
                  <td className="px-3 py-2">{formatDate(n.delivery_date)}</td>
                  <td className="px-3 py-2">
                    {n.invoice_number
                      ? <span className="inline-flex items-center gap-1 text-brand-700"><FileText className="h-3.5 w-3.5" />{n.invoice_number}</span>
                      : <span className="text-gray-300">—</span>}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{n.items?.length ?? 0}</td>
                  <td className="px-3 py-2">
                    <div className="flex justify-end gap-2">
                      <button onClick={() => apiService.downloadDeliveryNotePdf(n.id, n.number)}
                        title={t('billing.delivery.pdf', 'Télécharger le PDF')}
                        className="text-brand-600 hover:text-brand-800"><Download className="h-4 w-4" /></button>
                      <button onClick={() => window.confirm(t('billing.delivery.confirmDelete', 'Supprimer ce bon de livraison ?')) && remove.mutate(n.id)}
                        className="text-gray-300 hover:text-red-500"><Trash2 className="h-4 w-4" /></button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Modale de création */}
      {showForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={() => setShowForm(false)}>
          <div className="w-full max-w-2xl max-h-[85vh] overflow-auto rounded-xl bg-white shadow-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-gray-100 px-5 py-3">
              <h2 className="font-semibold text-gray-900">{t('billing.delivery.new', 'Nouveau BL')}</h2>
              <button onClick={() => setShowForm(false)} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
            </div>
            <div className="space-y-4 p-5">
              {/* Mode : libre ou depuis une facture */}
              <div className="flex gap-2">
                {(['free', 'invoice'] as const).map((m) => (
                  <button key={m} onClick={() => setMode(m)}
                    className={`rounded-lg border px-3 py-1.5 text-sm ${mode === m ? 'border-brand-600 bg-brand-50 text-brand-700' : 'border-gray-200 text-gray-600 hover:bg-gray-50'}`}>
                    {m === 'free' ? t('billing.delivery.modeFree', 'Saisie libre') : t('billing.delivery.modeInvoice', 'Depuis une facture')}
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-2 gap-3">
                {mode === 'invoice' ? (
                  <label className="col-span-2 flex flex-col gap-1 text-xs text-gray-600">
                    {t('billing.delivery.pickInvoice', 'Facture (client et lignes repris automatiquement)')}
                    <select value={invoiceId} onChange={(e) => setInvoiceId(e.target.value)} className="input w-full">
                      <option value="">—</option>
                      {invoices.map((inv: any) => (
                        <option key={inv.id} value={inv.id}>{inv.invoice_number} — {inv.contact_name}</option>
                      ))}
                    </select>
                  </label>
                ) : (
                  <label className="col-span-2 flex flex-col gap-1 text-xs text-gray-600">
                    {t('billing.delivery.client', 'Client')}
                    <ContactSelect value={contact} onChange={(id) => setContact(id)}
                      filters={{ is_customer: true }} placeholder={t('billing.delivery.pickClient', 'Choisir le client…')} />
                  </label>
                )}
                <label className="flex flex-col gap-1 text-xs text-gray-600">
                  {t('billing.delivery.date', 'Date de livraison')}
                  <input type="date" value={deliveryDate} onChange={(e) => setDeliveryDate(e.target.value)} className="input w-full" />
                </label>
                {mode === 'free' && (
                  <label className="flex flex-col gap-1 text-xs text-gray-600">
                    {t('billing.delivery.address', 'Adresse de livraison (option)')}
                    <input value={address} onChange={(e) => setAddress(e.target.value)} className="input w-full" />
                  </label>
                )}
              </div>

              {mode === 'free' && (
                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-sm font-medium text-gray-700">{t('billing.delivery.lines', 'Lignes livrées')}</span>
                    <button onClick={() => setItems([...items, emptyItem()])}
                      className="text-xs text-brand-600 hover:underline">+ {t('billing.delivery.addLine', 'Ajouter une ligne')}</button>
                  </div>
                  {items.map((it, i) => (
                    <div key={i} className="mb-2 grid grid-cols-12 items-center gap-2">
                      <input value={it.description} onChange={(e) => setItem(i, 'description', e.target.value)}
                        placeholder={t('billing.delivery.designation', 'Désignation')} className="input col-span-7" />
                      <input type="number" step="0.001" min="0" value={it.quantity}
                        onChange={(e) => setItem(i, 'quantity', e.target.value)}
                        placeholder={t('billing.delivery.qty', 'Qté')} className="input col-span-2 text-right" />
                      <input value={it.unit} onChange={(e) => setItem(i, 'unit', e.target.value)}
                        placeholder={t('billing.delivery.unit', 'Unité')} className="input col-span-2" />
                      <button onClick={() => setItems(items.filter((_, j) => j !== i))}
                        className="col-span-1 text-gray-300 hover:text-red-500"><Trash2 className="h-4 w-4" /></button>
                    </div>
                  ))}
                  <label className="mt-2 flex flex-col gap-1 text-xs text-gray-600">
                    {t('billing.delivery.notes', 'Remarques (option)')}
                    <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} className="input w-full" />
                  </label>
                </div>
              )}
            </div>
            <div className="flex justify-end gap-2 border-t border-gray-100 px-5 py-3">
              <button onClick={() => setShowForm(false)} className="rounded-lg border border-gray-300 px-4 py-2 text-sm">
                {t('common.cancel', 'Annuler')}
              </button>
              <button onClick={() => create.mutate()} disabled={create.isPending || !canSave}
                className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50">
                {t('common.save', 'Enregistrer')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default DeliveryNotesList
