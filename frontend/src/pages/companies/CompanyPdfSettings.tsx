import React, { useState, useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { ArrowLeft, Save, RotateCcw, Loader2 } from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

// Tout ce fichier est le miroir de apps/billing/pdf_config.py : mêmes clés,
// mêmes valeurs par défaut, mêmes bornes. Le backend revalide de toute façon.
const FONT_CHOICES = [
  { label: 'Arial / Helvetica', value: 'Liberation Sans, Arial, Helvetica, sans-serif' },
  { label: 'Times New Roman', value: 'Liberation Serif, Times New Roman, Times, serif' },
  { label: 'Courier', value: 'Liberation Mono, Courier New, monospace' },
  { label: 'Calibri (Carlito)', value: 'Carlito, Calibri, sans-serif' },
  { label: 'Cambria (Caladea)', value: 'Caladea, Cambria, serif' },
  { label: 'Lato', value: 'Lato, sans-serif' },
  { label: 'Open Sans', value: 'Open Sans, sans-serif' },
  { label: 'DejaVu Sans', value: 'DejaVu Sans, sans-serif' },
  { label: 'DejaVu Serif', value: 'DejaVu Serif, serif' },
  { label: 'DejaVu Sans Mono', value: 'DejaVu Sans Mono, monospace' },
  { label: 'FreeSans', value: 'FreeSans, sans-serif' },
  { label: 'FreeSerif', value: 'FreeSerif, serif' },
]

const ELEMENT_DEFAULTS: Record<string, any> = {
  brand: { font_family: '', font_size: 15, color: '', bold: true, italic: false, uppercase: false },
  doc_title: { font_family: '', font_size: 14, color: '', bold: true, italic: false, uppercase: false },
  doc_ref: { font_family: '', font_size: 8, color: '', bold: true, italic: false, uppercase: false },
  boxes: { font_family: '', font_size: 8.5, color: '', bold: false, italic: false, uppercase: false },
  table_header: { font_family: '', font_size: 8, color: '', bold: true, italic: false, uppercase: false },
  table_body: { font_family: '', font_size: 8.5, color: '', bold: false, italic: false, uppercase: false },
  totals: { font_family: '', font_size: 8, color: '', bold: false, italic: false, uppercase: false },
  amount_words: { font_family: '', font_size: 9, color: '', bold: true, italic: false, uppercase: false },
  net_amount: { font_family: '', font_size: 9.5, color: '', bold: true, italic: false, uppercase: false },
  notes: { font_family: '', font_size: 8, color: '', bold: false, italic: true, uppercase: false },
  signature: { font_family: '', font_size: 8, color: '', bold: true, italic: false, uppercase: false },
  footer: { font_family: '', font_size: 8, color: '', bold: false, italic: false, uppercase: false },
}
const ELEMENT_KEYS = Object.keys(ELEMENT_DEFAULTS)

// Libellés imprimés, groupés comme sur la facture. La valeur est le texte
// français par défaut : elle sert de placeholder, donc rien à traduire ici.
const LABEL_GROUPS: { title: string; keys: [string, string][] }[] = [
  {
    title: 'Cartouche du document',
    keys: [
      ['invoice_number', 'N°Facture'], ['credit_note_number', 'N°Avoir'],
      ['date', 'Date'], ['due_date', 'Échéance'],
    ],
  },
  {
    title: 'Encadré émetteur',
    keys: [
      ['bank', 'Banque'], ['agency', 'Agence'], ['bank_account', 'C.C.B'],
      ['registration', 'R.C'], ['tax_id', 'Mat.Fisc'], ['pay_qr', 'Payer par virement'],
    ],
  },
  {
    title: 'Encadré client',
    keys: [
      ['client', 'Client'], ['client_name', 'Raison Sociale'], ['address', 'Adresse'],
      ['phone', 'Tél'], ['fax', 'Fax'], ['client_tax_id', 'Mat.Fisc'],
      ['exoneration', 'Exonération'], ['purchase_order', 'BC N°'],
    ],
  },
  {
    title: 'Colonnes des lignes',
    keys: [
      ['col_item', 'Item'], ['col_description', 'Désignation'], ['col_quantity', 'Qté'],
      ['col_unit_price', 'P.U HT'], ['col_tax', 'Taxe'], ['col_discount', 'Remise'],
      ['col_net', 'MT NET'],
    ],
  },
  {
    title: 'Récapitulatif des taxes',
    keys: [
      ['tax_code', 'Code'], ['tax_base', 'Base'], ['tax_rate', 'Taux'],
      ['tax_amount', 'Taxe'], ['tax_label', 'TVA'], ['total', 'Total'],
    ],
  },
  {
    title: 'Totaux',
    keys: [
      ['total_ht', 'Total HT'], ['total_discount', 'Montant Remise'], ['fodec', 'FODEC'],
      ['stamp_duty', 'Timbre'], ['total_ttc', 'Total TTC'], ['net_to_pay', 'NET A PAYER'],
      ['amount_words', 'Arrêté la présente facture à la somme de :'],
      ['amount_words_credit', "Arrêté la présente note d'avoir à la somme de :"],
    ],
  },
  {
    title: 'Pied de page',
    keys: [
      ['footer_address', 'Adresse'], ['footer_phone', 'Tél'], ['footer_web', 'Web'],
      ['footer_email', 'Email'], ['signature', 'Emargement Client'],
    ],
  },
]

const BLOCK_KEYS = [
  'show_bank', 'show_client_box', 'show_qr', 'show_tax_table', 'show_amount_words',
  'show_signature', 'show_footer', 'show_item_numbers', 'show_discount_column', 'show_due_date',
  'show_notes',
] as const

const DEFAULTS: Record<string, any> = {
  font_family: 'Liberation Sans, Arial, Helvetica, sans-serif',
  base_font_size: 8.5,
  text_color: '#1a1a1a',
  accent_color: '#4d4d4d',
  brand_color: '#8a8a8a',
  logo_position: 'left',
  logo_max_height: 64,
  show_bank: true,
  show_client_box: true,
  show_qr: true,
  show_tax_table: true,
  show_amount_words: true,
  show_signature: true,
  show_footer: true,
  show_item_numbers: true,
  show_discount_column: true,
  show_due_date: false,
  show_notes: false,
  notes_text: '',
  client_box_position: 'right',
  items_min_height: 10,
  signature_width: 36,
  signature_height: 2.2,
  table_style: 'blocks',
  table_border_style: 'solid',
  table_border_width: 1,
  table_border_color: '#9a9a9a',
  table_header_bg: '#d9d9d9',
  table_header_text: '',
  table_cell_bg: '#f2f2f2',
  table_total_bg: '#d9d9d9',
  table_cell_padding: 5,
  zebra_rows: false,
  zebra_color: '#f7f7f7',
  box_border_style: 'solid',
  box_border_width: 1,
  box_border_color: '#1a1a1a',
  footer_note: '',
  margin_top: 1.5,
  margin_right: 1.5,
  margin_bottom: 3.5,
  margin_left: 1.5,
  labels: {},
  elements: ELEMENT_DEFAULTS,
}

const mergeSettings = (saved: any): Record<string, any> => ({
  ...DEFAULTS,
  ...(saved || {}),
  labels: { ...(saved?.labels || {}) },
  elements: Object.fromEntries(
    ELEMENT_KEYS.map((k) => [k, { ...ELEMENT_DEFAULTS[k], ...((saved?.elements || {})[k] || {}) }]),
  ),
})

type Tab = 'general' | 'tables' | 'layout' | 'blocks' | 'zones' | 'labels'

const CompanyPdfSettings: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()

  const [settings, setSettings] = useState<Record<string, any>>(DEFAULTS)
  const [tab, setTab] = useState<Tab>('general')
  const [docType, setDocType] = useState<'invoice' | 'sales_order'>('invoice')
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)

  const { data: company, isLoading } = useQuery({
    queryKey: ['company', id],
    queryFn: () => apiService.getCompany(Number(id)),
    enabled: !!id,
  })

  // Seed the form from the saved settings (merged over defaults).
  useEffect(() => {
    if (company) {
      setSettings(mergeSettings(company.pdf_settings))
    }
  }, [company])

  const set = (key: string, value: any) => setSettings((prev) => ({ ...prev, [key]: value }))
  const setElement = (zone: string, field: string, value: any) =>
    setSettings((prev) => ({
      ...prev,
      elements: { ...prev.elements, [zone]: { ...prev.elements[zone], [field]: value } },
    }))
  const setLabel = (key: string, value: string) =>
    setSettings((prev) => ({ ...prev, labels: { ...prev.labels, [key]: value } }))

  // Debounced live preview.
  const settingsKey = useMemo(() => JSON.stringify(settings) + docType, [settings, docType])
  useEffect(() => {
    if (!id) return
    let cancelled = false
    let objectUrl: string | null = null
    setPreviewLoading(true)
    const handle = setTimeout(() => {
      apiService
        .previewCompanyPdf(Number(id), docType, settings)
        .then((url) => {
          if (cancelled) { URL.revokeObjectURL(url); return }
          objectUrl = url
          setPreviewUrl(url)
          setPreviewError(null)
        })
        .catch((err) => {
          if (cancelled) return
          setPreviewUrl(null)
          setPreviewError(
            err?.response?.status === 404
              ? t('companies.pdf.noSample')
              : t('companies.pdf.previewError'),
          )
        })
        .finally(() => { if (!cancelled) setPreviewLoading(false) })
    }, 500)
    return () => {
      cancelled = true
      clearTimeout(handle)
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [settingsKey])

  const saveMutation = useMutation({
    mutationFn: () => apiService.updateCompany(Number(id), { pdf_settings: settings }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['company', id] })
      toast.success(t('companies.pdf.saved'))
    },
    onError: () => toast.error(t('companies.pdf.saveError')),
  })

  if (isLoading) {
    return <div className="flex justify-center items-center h-64"><LoadingSpinner size="lg" /></div>
  }

  const inputClass = 'w-full px-2 py-1.5 border border-gray-300 rounded-md text-sm'

  const numberField = (key: string, label: string, min: number, max: number, step = 1) => (
    <div key={key}>
      <label className="block text-xs font-medium text-gray-600 mb-1">{label}</label>
      <input
        type="number" min={min} max={max} step={step}
        value={settings[key]}
        onChange={(e) => set(key, e.target.value === '' ? '' : Number(e.target.value))}
        className={inputClass}
      />
    </div>
  )

  const colorField = (key: string, label: string, clearable = false) => (
    <div key={key}>
      <label className="block text-xs font-medium text-gray-600 mb-1">{label}</label>
      <div className="flex items-center gap-1">
        <input
          type="color"
          value={settings[key] || '#4d4d4d'}
          onChange={(e) => set(key, e.target.value)}
          className="h-9 w-full border border-gray-300 rounded-md"
        />
        {clearable && settings[key] && (
          <button type="button" onClick={() => set(key, '')}
            className="text-xs text-gray-400 hover:text-gray-600 underline whitespace-nowrap">
            {t('companies.pdf.autoColor')}
          </button>
        )}
      </div>
    </div>
  )

  const selectField = (key: string, label: string, options: { value: string; label: string }[]) => (
    <div key={key}>
      <label className="block text-xs font-medium text-gray-600 mb-1">{label}</label>
      <select value={settings[key]} onChange={(e) => set(key, e.target.value)} className={inputClass}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </div>
  )

  const checkField = (key: string, label: string) => (
    <label key={key} className="flex items-center gap-2 text-sm text-gray-700">
      <input type="checkbox" checked={!!settings[key]} onChange={(e) => set(key, e.target.checked)} />
      {label}
    </label>
  )

  const borderStyleOptions = [
    { value: 'solid', label: t('companies.pdf.borderStyles.solid') },
    { value: 'dashed', label: t('companies.pdf.borderStyles.dashed') },
    { value: 'dotted', label: t('companies.pdf.borderStyles.dotted') },
    { value: 'double', label: t('companies.pdf.borderStyles.double') },
  ]

  const TABS: { key: Tab; label: string }[] = [
    { key: 'general', label: t('companies.pdf.tabs.general') },
    { key: 'tables', label: t('companies.pdf.tabs.tables') },
    { key: 'layout', label: t('companies.pdf.tabs.layout') },
    { key: 'blocks', label: t('companies.pdf.tabs.blocks') },
    { key: 'zones', label: t('companies.pdf.tabs.zones') },
    { key: 'labels', label: t('companies.pdf.tabs.labels') },
  ]

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-3">
          <Button variant="outline" onClick={() => navigate('/companies')} className="flex items-center">
            <ArrowLeft className="h-4 w-4 mr-2" />{t('common.back')}
          </Button>
          <div>
            <h1 className="text-xl font-bold text-gray-900">{t('companies.pdf.title')}</h1>
            <p className="text-sm text-gray-600">{company?.name}</p>
          </div>
        </div>
        <div className="flex items-center space-x-2">
          <Button variant="outline" onClick={() => setSettings(mergeSettings({}))} className="flex items-center">
            <RotateCcw className="h-4 w-4 mr-2" />{t('companies.pdf.reset')}
          </Button>
          <Button variant="primary" onClick={() => saveMutation.mutate()} disabled={saveMutation.isPending} className="flex items-center">
            {saveMutation.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Save className="h-4 w-4 mr-2" />}
            {t('common.save')}
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Contrôles */}
        <div className="card">
          <div className="card-header">
            <div className="flex flex-wrap gap-1">
              {TABS.map((s) => (
                <button key={s.key} onClick={() => setTab(s.key)}
                  className={`px-3 py-1.5 text-sm rounded-md ${tab === s.key ? 'bg-brand-600 text-white' : 'bg-gray-100 text-gray-700'}`}>
                  {s.label}
                </button>
              ))}
            </div>
          </div>
          <div className="card-content space-y-4 max-h-[75vh] overflow-y-auto">

            {tab === 'general' && (
              <>
                <div>
                  <label className="block text-xs font-medium text-gray-600 mb-1">{t('companies.pdf.font')}</label>
                  <select value={settings.font_family} onChange={(e) => set('font_family', e.target.value)} className={inputClass}>
                    {FONT_CHOICES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
                  </select>
                </div>
                <div className="grid grid-cols-4 gap-3">
                  {numberField('base_font_size', t('companies.pdf.fontSize'), 6, 14, 0.5)}
                  {colorField('text_color', t('companies.pdf.textColor'))}
                  {colorField('accent_color', t('companies.pdf.accentColor'))}
                  {colorField('brand_color', t('companies.pdf.brandColor'))}
                </div>
                <div className="grid grid-cols-2 gap-3">
                  {selectField('logo_position', t('companies.pdf.logoPosition'), [
                    { value: 'left', label: t('companies.pdf.left') },
                    { value: 'center', label: t('companies.pdf.center') },
                    { value: 'right', label: t('companies.pdf.right') },
                  ])}
                  {numberField('logo_max_height', t('companies.pdf.logoHeight'), 24, 160, 1)}
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-600 mb-2">{t('companies.pdf.margins')}</label>
                  <div className="grid grid-cols-4 gap-3">
                    {numberField('margin_top', t('companies.pdf.top'), 0.3, 5, 0.1)}
                    {numberField('margin_right', t('companies.pdf.right'), 0.3, 5, 0.1)}
                    {numberField('margin_bottom', t('companies.pdf.bottom'), 0.3, 6, 0.1)}
                    {numberField('margin_left', t('companies.pdf.left'), 0.3, 5, 0.1)}
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-600 mb-1">{t('companies.pdf.notesText')}</label>
                  <textarea value={settings.notes_text} onChange={(e) => set('notes_text', e.target.value)} rows={3}
                    maxLength={1000} placeholder={t('companies.pdf.notesPlaceholder')} className={inputClass} />
                  <p className="mt-1 text-xs text-gray-500">{t('companies.pdf.notesHint')}</p>
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-600 mb-1">{t('companies.pdf.footerNote')}</label>
                  <textarea value={settings.footer_note} onChange={(e) => set('footer_note', e.target.value)} rows={2}
                    className={inputClass} />
                </div>
              </>
            )}

            {tab === 'tables' && (
              <>
                <div className="grid grid-cols-2 gap-3">
                  {selectField('table_style', t('companies.pdf.tableStyle'), [
                    { value: 'blocks', label: t('companies.pdf.tableStyles.blocks') },
                    { value: 'grid', label: t('companies.pdf.tableStyles.grid') },
                    { value: 'lines', label: t('companies.pdf.tableStyles.lines') },
                    { value: 'none', label: t('companies.pdf.tableStyles.none') },
                  ])}
                  {selectField('table_border_style', t('companies.pdf.borderStyle'), borderStyleOptions)}
                </div>
                <div className="grid grid-cols-3 gap-3">
                  {numberField('table_border_width', t('companies.pdf.borderWidth'), 0.5, 3, 0.5)}
                  {colorField('table_border_color', t('companies.pdf.borderColor'))}
                  {numberField('table_cell_padding', t('companies.pdf.cellPadding'), 1, 14, 1)}
                </div>
                <div className="grid grid-cols-4 gap-3">
                  {colorField('table_header_bg', t('companies.pdf.headerBg'))}
                  {colorField('table_header_text', t('companies.pdf.headerText'), true)}
                  {colorField('table_cell_bg', t('companies.pdf.cellBg'))}
                  {colorField('table_total_bg', t('companies.pdf.totalBg'))}
                </div>
                <div className="grid grid-cols-2 gap-3 items-end">
                  {checkField('zebra_rows', t('companies.pdf.zebra'))}
                  {colorField('zebra_color', t('companies.pdf.zebraColor'))}
                </div>
              </>
            )}

            {tab === 'layout' && (
              <>
                <div className="grid grid-cols-3 gap-3">
                  {selectField('box_border_style', t('companies.pdf.boxBorderStyle'), borderStyleOptions)}
                  {numberField('box_border_width', t('companies.pdf.borderWidth'), 0.5, 3, 0.5)}
                  {colorField('box_border_color', t('companies.pdf.borderColor'))}
                </div>
                <div className="grid grid-cols-2 gap-3">
                  {selectField('client_box_position', t('companies.pdf.clientBoxPosition'), [
                    { value: 'right', label: t('companies.pdf.right') },
                    { value: 'left', label: t('companies.pdf.left') },
                  ])}
                  {numberField('items_min_height', t('companies.pdf.itemsMinHeight'), 0, 18, 0.5)}
                </div>
                <div className="grid grid-cols-2 gap-3">
                  {numberField('signature_width', t('companies.pdf.signatureWidth'), 15, 60, 1)}
                  {numberField('signature_height', t('companies.pdf.signatureHeight'), 0.8, 5, 0.1)}
                </div>
              </>
            )}

            {tab === 'blocks' && (
              <div className="grid grid-cols-2 gap-3">
                {BLOCK_KEYS.map((k) => checkField(k, t(`companies.pdf.blocks.${k}`)))}
              </div>
            )}

            {tab === 'zones' && (
              <div className="space-y-3">
                {ELEMENT_KEYS.map((zone) => {
                  const el = settings.elements[zone]
                  return (
                    <div key={zone} className="rounded-md border border-gray-200 p-3 space-y-2">
                      <div className="text-xs font-semibold text-gray-700">{t(`companies.pdf.zones.${zone}`)}</div>
                      <div className="grid grid-cols-2 gap-2">
                        <select
                          value={el.font_family}
                          onChange={(e) => setElement(zone, 'font_family', e.target.value)}
                          className="px-2 py-1.5 border border-gray-300 rounded-md text-sm"
                        >
                          <option value="">{t('companies.pdf.inheritFont')}</option>
                          {FONT_CHOICES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
                        </select>
                        <div className="flex items-center gap-2">
                          <input
                            type="number" min={5} max={36} step={0.5}
                            value={el.font_size}
                            onChange={(e) => setElement(zone, 'font_size', e.target.value === '' ? '' : Number(e.target.value))}
                            className="w-20 px-2 py-1.5 border border-gray-300 rounded-md text-sm"
                            title={t('companies.pdf.fontSize')}
                          />
                          <span className="text-xs text-gray-400">pt</span>
                          <input
                            type="color"
                            value={el.color || '#4d4d4d'}
                            onChange={(e) => setElement(zone, 'color', e.target.value)}
                            className="h-8 w-10 border border-gray-300 rounded-md"
                            title={t('companies.pdf.accentColor')}
                          />
                          {el.color && (
                            <button type="button" onClick={() => setElement(zone, 'color', '')}
                              className="text-xs text-gray-400 hover:text-gray-600 underline">
                              {t('companies.pdf.autoColor')}
                            </button>
                          )}
                        </div>
                      </div>
                      <div className="flex items-center gap-5">
                        {(['bold', 'italic', 'uppercase'] as const).map((flag) => (
                          <label key={flag} className="flex items-center gap-1.5 text-xs text-gray-700">
                            <input type="checkbox" checked={!!el[flag]}
                              onChange={(e) => setElement(zone, flag, e.target.checked)} />
                            {t(`companies.pdf.${flag}`)}
                          </label>
                        ))}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}

            {tab === 'labels' && (
              <div className="space-y-4">
                <p className="text-xs text-gray-500">{t('companies.pdf.labelsHint')}</p>
                {LABEL_GROUPS.map((group) => (
                  <div key={group.title} className="rounded-md border border-gray-200 p-3">
                    <div className="text-xs font-semibold text-gray-700 mb-2">{group.title}</div>
                    <div className="grid grid-cols-2 gap-2">
                      {group.keys.map(([key, fallback]) => (
                        <input
                          key={key}
                          type="text"
                          maxLength={60}
                          value={settings.labels?.[key] ?? ''}
                          placeholder={fallback}
                          onChange={(e) => setLabel(key, e.target.value)}
                          className={inputClass}
                        />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Aperçu */}
        <div className="card">
          <div className="card-header flex items-center justify-between">
            <div className="inline-flex rounded-md border border-gray-200 overflow-hidden text-sm">
              <button onClick={() => setDocType('invoice')}
                className={`px-3 py-1.5 ${docType === 'invoice' ? 'bg-brand-600 text-white' : 'bg-white text-gray-700'}`}>
                {t('companies.pdf.invoice')}
              </button>
              <button onClick={() => setDocType('sales_order')}
                className={`px-3 py-1.5 ${docType === 'sales_order' ? 'bg-brand-600 text-white' : 'bg-white text-gray-700'}`}>
                {t('companies.pdf.quote')}
              </button>
            </div>
            {previewLoading && <Loader2 className="h-4 w-4 animate-spin text-gray-400" />}
          </div>
          <div className="card-content">
            {previewError ? (
              <div className="h-[75vh] flex items-center justify-center text-center text-sm text-gray-500 px-6">{previewError}</div>
            ) : previewUrl ? (
              <iframe title="pdf-preview" src={previewUrl} className="w-full h-[75vh] border border-gray-200 rounded" />
            ) : (
              <div className="h-[75vh] flex items-center justify-center"><LoadingSpinner size="lg" /></div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

export default CompanyPdfSettings
