import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { ShoppingCart, Plus, Trash2, X, Save, CreditCard, ScanLine, Paperclip, ImagePlus, FileText, Sparkles } from 'lucide-react'

import { apiService } from '../../services/api'
import ArticleSelect from '../../components/ui/ArticleSelect'
import ContactSelect from '../../components/ui/ContactSelect'
import ScanToConfirmDialog from '../../components/purchasing/ScanToConfirmDialog'
import { useSort, SortTh } from '../../components/ui/useSort'
import { FEATURES } from '../../config/features'
import { useFeatures } from '../../hooks/useFeature'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

const SUPPLIER_FILTER = { is_supplier: true }

type Tab = 'costs' | 'orders' | 'invoices' | 'unpaid'
const fmt = formatDT

const PurchasingPage: React.FC = () => {
  const { t } = useTranslation()
  const [tab, setTab] = useState<Tab>('costs')

  return (
    <div className="p-6 space-y-5">
      <div className="flex items-center gap-3">
        <ShoppingCart className="w-7 h-7 text-brand-600" />
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{t('purchasing.title')}</h1>
          <p className="text-sm text-gray-500">{t('purchasing.subtitle')}</p>
        </div>
      </div>

      <div className="border-b border-gray-200 flex gap-1">
        {(['costs', 'orders', 'invoices', 'unpaid'] as Tab[]).map((k) => (
          <button key={k} onClick={() => setTab(k)}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${tab === k ? 'border-brand-600 text-brand-600' : 'border-transparent text-gray-500 hover:text-gray-700'}`}>
            {t(`purchasing.tabs.${k}`)}
          </button>
        ))}
      </div>

      {tab === 'costs' && <CostsTab />}
      {tab === 'orders' && <OrdersTab />}
      {tab === 'invoices' && <InvoicesTab />}
      {tab === 'unpaid' && <UnpaidTab />}
    </div>
  )
}

/* ---------------- Onglet 1 : coûts par fournisseur ---------------- */
const CostsTab: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [form, setForm] = useState<any>({ article: null, article_name: '', supplier: '', cost: '', supplier_reference: '', is_preferred: false })
  const { data: rows = [] } = useQuery<any[]>({ queryKey: ['article-suppliers'], queryFn: () => apiService.getArticleSuppliers() })
  const { sorted, sort, toggle } = useSort<any>(rows)

  const create = useMutation({
    mutationFn: () => apiService.createArticleSupplier({
      article: form.article, supplier: Number(form.supplier), cost: form.cost || 0,
      supplier_reference: form.supplier_reference, is_preferred: form.is_preferred,
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['article-suppliers'] }); toast.success(t('purchasing.costs.added')); setForm({ article: null, article_name: '', supplier: '', cost: '', supplier_reference: '', is_preferred: false }) },
    onError: (e: any) => toast.error(e?.response?.data?.non_field_errors?.[0] || t('purchasing.costs.addFailed')),
  })
  const del = useMutation({ mutationFn: (id: number) => apiService.deleteArticleSupplier(id), onSuccess: () => { qc.invalidateQueries({ queryKey: ['article-suppliers'] }); toast.success(t('purchasing.costs.deleted')) } })

  return (
    <div className="space-y-4">
      <div className="bg-white border border-gray-200 rounded-xl p-4 grid grid-cols-1 md:grid-cols-6 gap-3 items-end shadow-sm">
        <div className="md:col-span-2">
          <label className="label">{t('purchasing.common.article')}</label>
          <ArticleSelect value={form.article} onChange={(a) => setForm({ ...form, article: a?.id ?? null })} placeholder={t('purchasing.common.chooseArticle')} />
        </div>
        <div>
          <label className="label">{t('purchasing.common.supplier')}</label>
          <ContactSelect value={form.supplier || null} onChange={(id) => setForm({ ...form, supplier: id ? String(id) : '' })} filters={SUPPLIER_FILTER} placeholder={t('purchasing.common.chooseSupplier')} />
        </div>
        <div>
          <label className="label">{t('purchasing.costs.cost')}</label>
          <input type="number" step="0.001" value={form.cost} onChange={(e) => setForm({ ...form, cost: e.target.value })} placeholder="0" className="input" />
        </div>
        <div>
          <label className="label">{t('purchasing.costs.supplierRef')}</label>
          <input value={form.supplier_reference} onChange={(e) => setForm({ ...form, supplier_reference: e.target.value })} className="input" />
        </div>
        <button onClick={() => create.mutate()} disabled={!form.article || !form.supplier || create.isPending}
          className="inline-flex items-center justify-center gap-1 px-4 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700 disabled:opacity-50">
          <Plus className="w-4 h-4" /> {t('purchasing.common.add')}
        </button>
      </div>

      <div className="bg-white border border-gray-200 rounded-xl overflow-hidden shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-gray-50"><tr>
            <SortTh k="article_name" label={t('purchasing.common.article')} sort={sort} onSort={toggle} />
            <SortTh k="supplier_name" label={t('purchasing.common.supplier')} sort={sort} onSort={toggle} />
            <SortTh k="cost" label={t('purchasing.costs.costCol')} sort={sort} onSort={toggle} right />
            <SortTh k="supplier_reference" label={t('purchasing.costs.refCol')} sort={sort} onSort={toggle} />
            <SortTh k="is_preferred" label={t('purchasing.costs.preferred')} sort={sort} onSort={toggle} />
            <Th right>{t('purchasing.common.actions')}</Th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {sorted.map((r) => (
              <tr key={r.id}>
                <Td>{r.article_name}</Td><Td>{r.supplier_name}</Td><Td right bold>{fmt(r.cost)}</Td>
                <Td>{r.supplier_reference || '—'}</Td><Td>{r.is_preferred ? '★' : ''}</Td>
                <Td right><button onClick={() => del.mutate(r.id)} className="text-gray-400 hover:text-red-600"><Trash2 className="w-4 h-4" /></button></Td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={6} className="px-3 py-6 text-center text-gray-400">{t('purchasing.costs.empty')}</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/* ---------------- Onglet : bons de commande ---------------- */
const emptyOrder = () => ({ supplier: '', order_date: new Date().toISOString().slice(0, 10), expected_date: '', notes: '', line_items: [{ article: null, description: '', quantity: 1, unit_cost: 0, tax_rate: 0.19 }] })

const ORDER_STATUS_CLS: Record<string, string> = {
  draft: 'bg-gray-100 text-gray-600',
  sent: 'bg-brand-100 text-brand-700',
  received: 'bg-orange-100 text-orange-700',
  invoiced: 'bg-green-100 text-green-700',
  cancelled: 'bg-gray-100 text-gray-500',
}

const OrdersTab: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState<any>(emptyOrder())
  const { data: orders = [] } = useQuery<any[]>({ queryKey: ['purchase-orders'], queryFn: () => apiService.getPurchaseOrders() })
  const { sorted, sort, toggle } = useSort<any>(orders)
  const invalidate = () => { qc.invalidateQueries({ queryKey: ['purchase-orders'] }); qc.invalidateQueries({ queryKey: ['purchase-invoices'] }) }

  const save = useMutation({
    mutationFn: () => apiService.createPurchaseOrder({ ...form, supplier: Number(form.supplier), expected_date: form.expected_date || null }),
    onSuccess: () => { invalidate(); toast.success(t('purchasing.orders.created')); setShowForm(false) },
    onError: () => toast.error(t('purchasing.orders.saveFailed')),
  })
  const act = useMutation({
    mutationFn: ({ id, kind }: { id: number; kind: string }) =>
      kind === 'sent' ? apiService.markOrderSent(id)
        : kind === 'receive' ? apiService.receiveOrder(id)
        : kind === 'convert' ? apiService.convertOrderToInvoice(id)
        : apiService.cancelPurchaseOrder(id),
    onSuccess: (_d, v) => { invalidate(); toast.success(v.kind === 'convert' ? t('purchasing.orders.converted') : t('purchasing.orders.updated')) },
    onError: () => toast.error(t('purchasing.orders.actionFailed')),
  })

  const setLine = (i: number, k: string, v: any) => setForm((f: any) => ({ ...f, line_items: f.line_items.map((l: any, j: number) => j === i ? { ...l, [k]: v } : l) }))
  const addLine = () => setForm((f: any) => ({ ...f, line_items: [...f.line_items, { article: null, description: '', quantity: 1, unit_cost: 0, tax_rate: 0.19 }] }))
  const rmLine = (i: number) => setForm((f: any) => ({ ...f, line_items: f.line_items.filter((_: any, j: number) => j !== i) }))
  const total = form.line_items.reduce((s: number, l: any) => s + (l.quantity * l.unit_cost) * (1 + (l.tax_rate || 0)), 0)

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <button onClick={() => { setForm(emptyOrder()); setShowForm(true) }} className="inline-flex items-center gap-1 px-4 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700">
          <Plus className="w-4 h-4" /> {t('purchasing.orders.new')}
        </button>
      </div>

      <div className="bg-white border border-gray-200 rounded-xl overflow-hidden shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-gray-50"><tr>
            <SortTh k="order_number" label={t('purchasing.common.no')} sort={sort} onSort={toggle} />
            <SortTh k="supplier_name" label={t('purchasing.common.supplier')} sort={sort} onSort={toggle} />
            <SortTh k="order_date" label={t('purchasing.common.date')} sort={sort} onSort={toggle} />
            <SortTh k="expected_date" label={t('purchasing.orders.delivery')} sort={sort} onSort={toggle} />
            <SortTh k="total_amount" label={t('purchasing.common.totalTtc')} sort={sort} onSort={toggle} right />
            <SortTh k="status" label={t('purchasing.common.status')} sort={sort} onSort={toggle} />
            <Th right>{t('purchasing.common.actions')}</Th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {sorted.map((o) => (
              <tr key={o.id}>
                <Td>{o.order_number}</Td><Td>{o.supplier_name}</Td><Td>{formatDate(o.order_date)}</Td><Td>{o.expected_date ? formatDate(o.expected_date) : '—'}</Td>
                <Td right bold>{fmt(o.total_amount)}</Td>
                <Td><span className={`px-2 py-0.5 rounded-full text-xs ${ORDER_STATUS_CLS[o.status]}`}>{t(`purchasing.orders.status.${o.status}`, { defaultValue: o.status })}</span></Td>
                <Td right>
                  <div className="flex justify-end gap-2 text-xs">
                    {o.status === 'draft' && <button onClick={() => act.mutate({ id: o.id, kind: 'sent' })} className="text-brand-600 hover:underline">{t('purchasing.orders.send')}</button>}
                    {(o.status === 'sent' || o.status === 'draft') && <button onClick={() => act.mutate({ id: o.id, kind: 'receive' })} className="text-orange-600 hover:underline">{t('purchasing.orders.receive')}</button>}
                    {(o.status === 'received' || o.status === 'sent') && <button onClick={() => act.mutate({ id: o.id, kind: 'convert' })} className="text-green-600 hover:underline">{t('purchasing.orders.toInvoice')}</button>}
                    {o.converted_invoice_number && <span className="text-gray-400">{o.converted_invoice_number}</span>}
                    {o.status !== 'invoiced' && o.status !== 'cancelled' && <button onClick={() => act.mutate({ id: o.id, kind: 'cancel' })} className="text-gray-400 hover:text-red-600">{t('purchasing.orders.cancelOrder')}</button>}
                  </div>
                </Td>
              </tr>
            ))}
            {orders.length === 0 && <tr><td colSpan={7} className="px-3 py-6 text-center text-gray-400">{t('purchasing.orders.empty')}</td></tr>}
          </tbody>
        </table>
      </div>

      {showForm && (
        <Modal title={t('purchasing.orders.new')} onClose={() => setShowForm(false)} wide>
          <div className="grid grid-cols-2 gap-3">
            <Field label={t('purchasing.common.supplierRequired')}>
              <ContactSelect value={form.supplier || null} onChange={(id) => setForm({ ...form, supplier: id ? String(id) : '' })} filters={SUPPLIER_FILTER} placeholder={t('purchasing.common.chooseSupplier')} />
            </Field>
            <Field label={t('purchasing.orders.orderDate')}><input type="date" value={form.order_date} onChange={(e) => setForm({ ...form, order_date: e.target.value })} className="input" /></Field>
            <Field label={t('purchasing.orders.expected')}><input type="date" value={form.expected_date} onChange={(e) => setForm({ ...form, expected_date: e.target.value })} className="input" /></Field>
          </div>
          <div className="mt-4">
            <div className="flex justify-between items-center mb-2"><span className="font-medium text-sm">{t('purchasing.common.lines')}</span><button onClick={addLine} className="text-xs text-brand-600 inline-flex items-center gap-1"><Plus className="w-3 h-3" /> {t('purchasing.common.line')}</button></div>
            {form.line_items.map((l: any, i: number) => (
              <div key={i} className="grid grid-cols-12 gap-2 mb-2 items-end">
                <div className="col-span-3"><ArticleSelect value={l.article} onChange={(a) => { setLine(i, 'article', a?.id ?? null); if (a) { setLine(i, 'description', a.name); if (a.sale_price) setLine(i, 'unit_cost', parseFloat(String(a.sale_price)) || 0) } }} placeholder={t('purchasing.common.articleShort')} /></div>
                <div className="col-span-3"><input value={l.description} onChange={(e) => setLine(i, 'description', e.target.value)} placeholder={t('purchasing.common.description')} className="input" /></div>
                <div className="col-span-2"><input type="number" step="0.01" value={l.quantity || ''} placeholder={t('purchasing.common.qty')} onChange={(e) => setLine(i, 'quantity', parseFloat(e.target.value) || 0)} className="input" /></div>
                <div className="col-span-2"><input type="number" step="0.001" value={l.unit_cost || ''} placeholder={t('purchasing.common.unitCost')} onChange={(e) => setLine(i, 'unit_cost', parseFloat(e.target.value) || 0)} className="input" /></div>
                <div className="col-span-1"><input type="number" step="0.01" value={(l.tax_rate * 100) || ''} placeholder={t('purchasing.common.vatPct')} onChange={(e) => setLine(i, 'tax_rate', (parseFloat(e.target.value) || 0) / 100)} className="input" /></div>
                <div className="col-span-1"><button onClick={() => rmLine(i)} className="text-red-500"><Trash2 className="w-4 h-4" /></button></div>
              </div>
            ))}
            <div className="text-right font-semibold mt-2">{t('purchasing.common.estTotal', { total: fmt(total) })}</div>
          </div>
          <div className="flex justify-end gap-2 mt-4">
            <button onClick={() => setShowForm(false)} className="px-4 py-2 border rounded-lg">{t('purchasing.common.cancel')}</button>
            <button onClick={() => save.mutate()} disabled={!form.supplier || save.isPending} className="inline-flex items-center gap-1 px-4 py-2 bg-brand-600 text-white rounded-lg disabled:opacity-50"><Save className="w-4 h-4" /> {t('purchasing.common.save')}</button>
          </div>
        </Modal>
      )}
    </div>
  )
}

/* ---------------- Onglet 2 : factures d'achat ---------------- */
const emptyInvoice = () => ({ supplier: '', invoice_number: '', invoice_date: new Date().toISOString().slice(0, 10), due_date: '', notes: '', line_items: [{ article: null, description: '', quantity: 1, unit_cost: 0, tax_rate: 0.19 }] })

const InvoicesTab: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState<any>(emptyInvoice())
  const [payFor, setPayFor] = useState<any>(null)

  const { data: invoices = [] } = useQuery<any[]>({ queryKey: ['purchase-invoices'], queryFn: () => apiService.getPurchaseInvoices() })
  const { sorted, sort, toggle } = useSort<any>(invoices)

  // Justificatif : photo ou PDF de la facture du fournisseur. Il est envoyé
  // après la création (la facture part en JSON, le fichier en multipart), et
  // un échec d'envoi ne fait pas perdre la facture déjà enregistrée.
  const justifRef = React.useRef<HTMLInputElement>(null)
  const [justif, setJustif] = useState<File | null>(null)
  const [justifPreview, setJustifPreview] = useState<string | null>(null)

  // L'URL d'aperçu est révoquée à chaque changement : une image choisie puis
  // remplacée ne doit pas rester en mémoire.
  const previewUrl = React.useRef<string | null>(null)
  const pickJustif = (file: File | null) => {
    if (previewUrl.current) URL.revokeObjectURL(previewUrl.current)
    previewUrl.current = file && file.type.startsWith('image/') ? URL.createObjectURL(file) : null
    setJustifPreview(previewUrl.current)
    setJustif(file)
  }

  const save = useMutation({
    mutationFn: async () => {
      const created = await apiService.createPurchaseInvoice({ ...form, supplier: Number(form.supplier), due_date: form.due_date || null })
      if (justif) {
        try {
          await apiService.uploadPurchaseInvoiceAttachment(created.id, justif)
        } catch (e: any) {
          toast.error(e?.response?.data?.attachment?.[0] || t('purchasing.invoices.attachmentFailed'))
        }
      }
      return created
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['purchase-invoices'] }); toast.success(t('purchasing.invoices.created')); setShowForm(false); pickJustif(null) },
    onError: (e: any) => toast.error(e?.response?.data?.invoice_number?.[0] || t('purchasing.invoices.saveFailed')),
  })

  const setLine = (i: number, k: string, v: any) => setForm((f: any) => ({ ...f, line_items: f.line_items.map((l: any, j: number) => j === i ? { ...l, [k]: v } : l) }))
  const addLine = () => setForm((f: any) => ({ ...f, line_items: [...f.line_items, { article: null, description: '', quantity: 1, unit_cost: 0, tax_rate: 0.19 }] }))
  const rmLine = (i: number) => setForm((f: any) => ({ ...f, line_items: f.line_items.filter((_: any, j: number) => j !== i) }))
  const total = form.line_items.reduce((s: number, l: any) => s + (l.quantity * l.unit_cost) * (1 + (l.tax_rate || 0)), 0)

  const statusBadge = (s: string) => ({ open: 'bg-brand-100 text-brand-700', partially_paid: 'bg-orange-100 text-orange-700', paid: 'bg-green-100 text-green-700', cancelled: 'bg-gray-100 text-gray-600' }[s] || '')
  const statusLbl = (s: string) => t(`purchasing.invoices.status.${s}`, s)

  // Scan OCR : envoie le PDF/photo au backend et pré-remplit le formulaire.
  const fileRef = React.useRef<HTMLInputElement>(null)
  const [scanning, setScanning] = useState(false)
  const [scanInfo, setScanInfo] = useState<string | null>(null)
  // Pré-remplissage du formulaire depuis les champs lus. Partagé par les deux
  // chemins de scan : celui qui ouvre le formulaire, et le repli du chemin
  // « scanner et valider » quand le document n'est pas assez complet.
  const fillFromFields = (f: any, file: File, supplier?: { id: number; name: string } | null) => {
    setForm({
      supplier: supplier ? String(supplier.id) : '',
      invoice_number: f.invoice_number || '',
      invoice_date: f.invoice_date || new Date().toISOString().slice(0, 10),
      due_date: '',
      notes: t('purchasing.ocr.noteImported', { name: file.name }),
      line_items: [{
        article: null,
        description: t('purchasing.ocr.lineLabel', { no: f.invoice_number || file.name }),
        quantity: 1,
        unit_cost: f.subtotal_ht ?? f.total_amount ?? 0,
        tax_rate: f.tax_rate ?? (f.subtotal_ht ? 0 : 0.19),
      }],
    })
  }

  const onScanFile = async (file: File) => {
    setScanning(true)
    try {
      const r = await apiService.ocrExtractPurchaseInvoice(file)
      const f = r.fields
      fillFromFields(f, file, r.supplier)
      const parts = [
        r.supplier ? t('purchasing.ocr.supplierFound', { name: r.supplier.name }) : t('purchasing.ocr.supplierNotFound'),
        f.total_amount != null ? `TTC ${fmt(f.total_amount)}` : null,
        r.method === 'ocr' ? t('purchasing.ocr.viaOcr') : t('purchasing.ocr.viaPdf'),
      ].filter(Boolean)
      setScanInfo(parts.join(' · '))
      // Le document scanné est le justificatif : inutile de le redemander.
      pickJustif(file)
      setShowForm(true)
    } catch (e: any) {
      toast.error(e?.response?.data?.error || t('purchasing.ocr.failed'))
    } finally {
      setScanning(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  // Scan « une seule main » : le serveur prépare la saisie complète, on ne fait
  // que confirmer. Le formulaire reste le chemin de correction.
  const quickRef = React.useRef<HTMLInputElement>(null)
  const [quickFile, setQuickFile] = useState<File | null>(null)
  // `useFeatures` et pas `useFeature(a) && useFeature(b)` : le `&&`
  // court-circuiterait le second hook et changerait l'ordre des hooks d'un
  // rendu à l'autre.
  const canPropose = useFeatures([FEATURES.ai.actions, FEATURES.crm.ocr])

  return (
    <div className="space-y-4">
      {quickFile && (
        <ScanToConfirmDialog
          file={quickFile}
          onConfirmed={() => {
            qc.invalidateQueries({ queryKey: ['purchase-invoices'] })
            toast.success(t('purchasing.invoices.created'))
          }}
          onFallback={(champs, message) => {
            // Document lu mais incomplet : on bascule sur le formulaire déjà
            // rempli plutôt que de renvoyer l'utilisateur au point de départ.
            toast(message)
            fillFromFields(champs, quickFile)
            pickJustif(quickFile)
            setShowForm(true)
          }}
          onClose={() => {
            setQuickFile(null)
            if (quickRef.current) quickRef.current.value = ''
          }}
        />
      )}

      <div className="flex justify-end gap-2">
        <input ref={fileRef} type="file" accept=".pdf,image/*" className="hidden"
          onChange={(e) => e.target.files?.[0] && onScanFile(e.target.files[0])} />
        <input ref={quickRef} type="file" accept=".pdf,image/*" className="hidden"
          onChange={(e) => e.target.files?.[0] && setQuickFile(e.target.files[0])} />
        {canPropose && (
          <button onClick={() => quickRef.current?.click()}
            className="inline-flex items-center gap-1 px-4 py-2 border border-violet-500 text-violet-700 rounded-lg hover:bg-violet-50">
            <Sparkles className="w-4 h-4" /> {t('purchasing.ocr.scanAndConfirm', 'Scanner et valider')}
          </button>
        )}
        <button onClick={() => fileRef.current?.click()} disabled={scanning}
          className="inline-flex items-center gap-1 px-4 py-2 border border-brand-600 text-brand-700 rounded-lg hover:bg-brand-50 disabled:opacity-60">
          <ScanLine className="w-4 h-4" /> {scanning ? t('purchasing.ocr.scanning') : t('purchasing.ocr.scan')}
        </button>
        <button onClick={() => { setScanInfo(null); pickJustif(null); setForm(emptyInvoice()); setShowForm(true) }} className="inline-flex items-center gap-1 px-4 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700">
          <Plus className="w-4 h-4" /> {t('purchasing.invoices.new')}
        </button>
      </div>

      <div className="bg-white border border-gray-200 rounded-xl overflow-hidden shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-gray-50"><tr>
            <SortTh k="invoice_number" label={t('purchasing.common.no')} sort={sort} onSort={toggle} />
            <SortTh k="supplier_name" label={t('purchasing.common.supplier')} sort={sort} onSort={toggle} />
            <SortTh k="invoice_date" label={t('purchasing.common.date')} sort={sort} onSort={toggle} />
            <SortTh k="total_amount" label={t('purchasing.common.totalTtc')} sort={sort} onSort={toggle} right />
            <SortTh k="paid_amount" label={t('purchasing.common.paid')} sort={sort} onSort={toggle} right />
            <SortTh k="remaining_amount" label={t('purchasing.invoices.remaining')} sort={sort} onSort={toggle} right />
            <SortTh k="status" label={t('purchasing.common.status')} sort={sort} onSort={toggle} />
            <Th right>{t('purchasing.common.actions')}</Th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {sorted.map((inv) => (
              <tr key={inv.id}>
                <Td>
                  <span className="inline-flex items-center gap-1.5">
                    {inv.invoice_number}
                    {inv.attachment && (
                      <a href={inv.attachment} target="_blank" rel="noreferrer" title={t('purchasing.invoices.attachmentOpen')}
                        className="text-gray-400 hover:text-brand-600">
                        <Paperclip className="w-3.5 h-3.5" />
                      </a>
                    )}
                  </span>
                </Td><Td>{inv.supplier_name}</Td><Td>{formatDate(inv.invoice_date)}</Td>
                <Td right>{fmt(inv.total_amount)}</Td><Td right>{fmt(inv.paid_amount)}</Td><Td right bold>{fmt(inv.remaining_amount)}</Td>
                <Td><span className={`px-2 py-0.5 rounded-full text-xs ${statusBadge(inv.status)}`}>{statusLbl(inv.status)}</span></Td>
                <Td right>{inv.remaining_amount > 0 && <button onClick={() => setPayFor(inv)} className="text-green-600 hover:text-green-700 inline-flex items-center gap-1 text-xs"><CreditCard className="w-4 h-4" /> {t('purchasing.invoices.pay')}</button>}</Td>
              </tr>
            ))}
            {invoices.length === 0 && <tr><td colSpan={8} className="px-3 py-6 text-center text-gray-400">{t('purchasing.invoices.empty')}</td></tr>}
          </tbody>
        </table>
      </div>

      {/* Modale création facture */}
      {showForm && (
        <Modal title={t('purchasing.invoices.new')} onClose={() => setShowForm(false)} wide>
          {scanInfo && (
            <div className="mb-3 rounded-lg bg-brand-50 border border-brand-200 px-3 py-2 text-xs text-brand-800">
              📄 {scanInfo} — {t('purchasing.ocr.checkHint')}
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <Field label={t('purchasing.common.supplierRequired')}>
              <ContactSelect value={form.supplier || null} onChange={(id) => setForm({ ...form, supplier: id ? String(id) : '' })} filters={SUPPLIER_FILTER} placeholder={t('purchasing.common.chooseSupplier')} />
            </Field>
            <Field label={t('purchasing.invoices.supplierInvoiceNo')}><input value={form.invoice_number} onChange={(e) => setForm({ ...form, invoice_number: e.target.value })} className="input" /></Field>
            <Field label={t('purchasing.common.dateRequired')}><input type="date" value={form.invoice_date} onChange={(e) => setForm({ ...form, invoice_date: e.target.value })} className="input" /></Field>
            <Field label={t('purchasing.invoices.dueDate')}><input type="date" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} className="input" /></Field>
          </div>

          {/* Justificatif : la photo ou le PDF de la facture du fournisseur. */}
          <div className="mt-3">
            <input ref={justifRef} type="file" accept=".pdf,image/*" capture="environment" className="hidden"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) pickJustif(f); e.target.value = '' }} />
            {justif ? (
              <div className="flex items-center gap-3 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2">
                {justifPreview
                  ? <img src={justifPreview} alt={justif.name} className="h-12 w-12 rounded object-cover border border-gray-200" />
                  : <FileText className="h-8 w-8 text-gray-400" />}
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm text-gray-800">{justif.name}</div>
                  <div className="text-xs text-gray-500">{t('purchasing.invoices.attachment')} · {Math.round(justif.size / 1024)} Ko</div>
                </div>
                <button type="button" onClick={() => justifRef.current?.click()} className="text-xs text-brand-600 hover:underline">
                  {t('purchasing.invoices.attachmentReplace')}
                </button>
                <button type="button" onClick={() => pickJustif(null)} title={t('purchasing.invoices.attachmentRemove')} className="text-gray-400 hover:text-red-500">
                  <X className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <button type="button" onClick={() => justifRef.current?.click()}
                className="inline-flex items-center gap-2 rounded-lg border border-dashed border-gray-300 px-3 py-2 text-sm text-gray-500 hover:border-brand-400 hover:text-brand-600">
                <ImagePlus className="h-4 w-4" /> {t('purchasing.invoices.attachmentAdd')}
              </button>
            )}
          </div>

          <div className="mt-4">
            <div className="flex justify-between items-center mb-2"><span className="font-medium text-sm">{t('purchasing.common.lines')}</span><button onClick={addLine} className="text-xs text-brand-600 inline-flex items-center gap-1"><Plus className="w-3 h-3" /> {t('purchasing.common.line')}</button></div>
            {form.line_items.map((l: any, i: number) => (
              <div key={i} className="grid grid-cols-12 gap-2 mb-2 items-end">
                <div className="col-span-3"><ArticleSelect value={l.article} onChange={(a) => { setLine(i, 'article', a?.id ?? null); if (a) { setLine(i, 'description', a.name); if (a.sale_price) setLine(i, 'unit_cost', parseFloat(String(a.sale_price)) || 0) } }} placeholder={t('purchasing.common.articleShort')} /></div>
                <div className="col-span-3"><input value={l.description} onChange={(e) => setLine(i, 'description', e.target.value)} placeholder={t('purchasing.common.description')} className="input" /></div>
                <div className="col-span-2"><input type="number" step="0.01" value={l.quantity || ''} placeholder={t('purchasing.common.qty')} onChange={(e) => setLine(i, 'quantity', parseFloat(e.target.value) || 0)} className="input" /></div>
                <div className="col-span-2"><input type="number" step="0.001" value={l.unit_cost || ''} placeholder={t('purchasing.common.unitCost')} onChange={(e) => setLine(i, 'unit_cost', parseFloat(e.target.value) || 0)} className="input" /></div>
                <div className="col-span-1"><input type="number" step="0.01" value={(l.tax_rate * 100) || ''} placeholder={t('purchasing.common.vatPct')} onChange={(e) => setLine(i, 'tax_rate', (parseFloat(e.target.value) || 0) / 100)} className="input" /></div>
                <div className="col-span-1"><button onClick={() => rmLine(i)} className="text-red-500"><Trash2 className="w-4 h-4" /></button></div>
              </div>
            ))}
            <div className="text-right font-semibold mt-2">{t('purchasing.common.estTotal', { total: fmt(total) })}</div>
          </div>

          <div className="flex justify-end gap-2 mt-4">
            <button onClick={() => setShowForm(false)} className="px-4 py-2 border rounded-lg">{t('purchasing.common.cancel')}</button>
            <button onClick={() => save.mutate()} disabled={!form.supplier || !form.invoice_number || save.isPending} className="inline-flex items-center gap-1 px-4 py-2 bg-brand-600 text-white rounded-lg disabled:opacity-50"><Save className="w-4 h-4" /> {t('purchasing.common.save')}</button>
          </div>
        </Modal>
      )}

      {payFor && <PaymentModal invoice={payFor} onClose={() => setPayFor(null)} onDone={() => { qc.invalidateQueries({ queryKey: ['purchase-invoices'] }); setPayFor(null) }} />}
    </div>
  )
}

const PaymentModal: React.FC<{ invoice: any; onClose: () => void; onDone: () => void }> = ({ invoice, onClose, onDone }) => {
  const { t } = useTranslation()
  const [amount, setAmount] = useState(String(invoice.remaining_amount))
  const [method, setMethod] = useState('bank_transfer')
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10))
  const pay = useMutation({
    mutationFn: () => apiService.recordSupplierPayment(invoice.id, { amount, payment_method: method, payment_date: date }),
    onSuccess: () => { toast.success(t('purchasing.payment.recorded')); onDone() },
    onError: () => toast.error(t('purchasing.payment.failed')),
  })
  return (
    <Modal title={t('purchasing.payment.title', { number: invoice.invoice_number })} onClose={onClose}>
      <p className="text-sm text-gray-500 mb-3">{t('purchasing.payment.remainingDue')} <strong>{fmt(invoice.remaining_amount)}</strong></p>
      <Field label={t('purchasing.payment.amount')}><input type="number" step="0.001" value={amount} onChange={(e) => setAmount(e.target.value)} className="input" /></Field>
      <Field label={t('purchasing.payment.method')}><select value={method} onChange={(e) => setMethod(e.target.value)} className="input"><option value="bank_transfer">{t('purchasing.payment.methods.bank_transfer')}</option><option value="cash">{t('purchasing.payment.methods.cash')}</option><option value="check">{t('purchasing.payment.methods.check')}</option><option value="card">{t('purchasing.payment.methods.card')}</option><option value="other">{t('purchasing.payment.methods.other')}</option></select></Field>
      <Field label={t('purchasing.common.date')}><input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="input" /></Field>
      <div className="flex justify-end gap-2 mt-4"><button onClick={onClose} className="px-4 py-2 border rounded-lg">{t('purchasing.common.cancel')}</button><button onClick={() => pay.mutate()} disabled={pay.isPending} className="px-4 py-2 bg-green-600 text-white rounded-lg disabled:opacity-50">{t('purchasing.payment.validate')}</button></div>
    </Modal>
  )
}

/* ---------------- Onglet 3 : impayés fournisseurs ---------------- */
const UnpaidTab: React.FC = () => {
  const { t } = useTranslation()
  const [supplier, setSupplier] = useState('')
  const { data } = useQuery({ queryKey: ['supplier-unpaid', supplier], queryFn: () => apiService.getSupplierUnpaid({ supplier: supplier || undefined }) })
  const rows = data?.rows || []
  return (
    <div className="space-y-4">
      <div className="bg-white border border-gray-200 rounded-xl px-4 py-3 flex flex-wrap items-center gap-6 shadow-sm">
        <div><div className="text-xs text-gray-500">{t('purchasing.unpaid.totalDue')}</div><div className="text-xl font-bold text-red-600">{fmt(data?.totals?.remaining)}</div></div>
        <div><div className="text-xs text-gray-500">{t('purchasing.unpaid.unpaidInvoices')}</div><div className="text-lg font-semibold">{data?.totals?.count ?? 0}</div></div>
        <div className="ml-auto min-w-[14rem]">
          <ContactSelect value={supplier || null} onChange={(id) => setSupplier(id ? String(id) : '')} filters={SUPPLIER_FILTER} placeholder={t('purchasing.unpaid.allSuppliers')} />
        </div>
      </div>
      {rows.map((g: any) => (
        <div key={g.supplier_id} className="bg-white border border-gray-200 rounded-xl overflow-hidden shadow-sm">
          <div className="px-4 py-2 border-b border-gray-100 font-semibold text-gray-800">{t('purchasing.unpaid.groupTitle', { supplier: g.supplier, total: fmt(g.total), count: g.count })}</div>
          <table className="w-full text-sm"><thead className="bg-gray-50"><tr><Th>{t('purchasing.common.no')}</Th><Th>{t('purchasing.common.date')}</Th><Th>{t('purchasing.invoices.dueDate')}</Th><Th right>{t('purchasing.unpaid.overdueDays')}</Th><Th right>{t('purchasing.common.total')}</Th><Th right>{t('purchasing.common.paid')}</Th><Th right>{t('purchasing.unpaid.remaining')}</Th></tr></thead>
            <tbody className="divide-y divide-gray-100">{g.invoices.map((i: any) => (
              <tr key={i.id}><Td>{i.invoice_number}</Td><Td>{formatDate(i.invoice_date)}</Td><Td>{i.due_date ? formatDate(i.due_date) : '—'}</Td><Td right>{i.overdue_days > 0 ? <span className="text-red-600 font-medium">{i.overdue_days}</span> : '—'}</Td><Td right>{fmt(i.total)}</Td><Td right>{fmt(i.paid)}</Td><Td right bold>{fmt(i.remaining)}</Td></tr>
            ))}</tbody>
          </table>
        </div>
      ))}
      {rows.length === 0 && <div className="text-center py-10 text-gray-400">{t('purchasing.unpaid.none')}</div>}
    </div>
  )
}

/* ---------------- helpers UI ---------------- */
const Modal: React.FC<{ title: string; onClose: () => void; wide?: boolean; children: React.ReactNode }> = ({ title, onClose, wide, children }) => (
  <div className="fixed inset-0 bg-black/40 flex items-start justify-center z-50 p-4 overflow-y-auto">
    <div className={`bg-white rounded-xl shadow-xl w-full ${wide ? 'max-w-3xl' : 'max-w-md'} my-8`}>
      <div className="flex items-center justify-between px-6 py-4 border-b"><h2 className="text-lg font-semibold">{title}</h2><button onClick={onClose} className="text-gray-400 hover:text-gray-700"><X className="w-5 h-5" /></button></div>
      <div className="px-6 py-4">{children}</div>
    </div>
  </div>
)
const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <label className="flex flex-col gap-1 text-sm mb-3"><span className="text-gray-600">{label}</span>{children}</label>
)
const Th: React.FC<{ children: React.ReactNode; right?: boolean }> = ({ children, right }) => (
  <th className={`px-3 py-2 text-xs font-semibold text-gray-600 uppercase ${right ? 'text-right' : 'text-left'}`}>{children}</th>
)
const Td: React.FC<{ children: React.ReactNode; right?: boolean; bold?: boolean }> = ({ children, right, bold }) => (
  <td className={`px-3 py-2 ${right ? 'text-right tabular-nums' : ''} ${bold ? 'font-semibold' : ''}`}>{children}</td>
)

export default PurchasingPage
