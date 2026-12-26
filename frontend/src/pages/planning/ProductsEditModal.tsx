import React, { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { X, Plus, Minus, Trash2, Package, Search } from 'lucide-react'

import { apiService } from '../../services/api'
import { formatDate } from '../../utils/date'

interface Line { article: number | null; article_name: string; quantity: number }
interface Article { id: number; name: string }

interface Props {
  passage: any
  onClose: () => void
  onSaved: () => void
}

const ProductsEditModal: React.FC<Props> = ({ passage, onClose, onSaved }) => {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Article[]>([])
  const [lines, setLines] = useState<Line[]>(
    (passage.products_used || []).map((p: any) => ({
      article: p.article ?? null,
      article_name: p.article_name || '',
      quantity: Number(p.quantity) || 1,
    })),
  )
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!query.trim()) { setResults([]); return }
    const h = setTimeout(async () => {
      try {
        const res = await apiService.getArticles({ search: query, page_size: 8 })
        setResults((res?.results ?? res ?? []) as Article[])
      } catch { setResults([]) }
    }, 300)
    return () => clearTimeout(h)
  }, [query])

  const addArticle = (a: Article) => {
    setLines(prev => {
      const found = prev.find(l => l.article === a.id)
      if (found) return prev.map(l => (l.article === a.id ? { ...l, quantity: l.quantity + 1 } : l))
      return [...prev, { article: a.id, article_name: a.name, quantity: 1 }]
    })
    setQuery(''); setResults([])
  }

  const addFree = () => {
    if (!query.trim()) return
    setLines(prev => [...prev, { article: null, article_name: query.trim(), quantity: 1 }])
    setQuery(''); setResults([])
  }

  const setQty = (idx: number, delta: number) =>
    setLines(prev => prev.map((l, i) => (i === idx ? { ...l, quantity: Math.max(0, +(l.quantity + delta).toFixed(2)) } : l)))

  const setQtyValue = (idx: number, text: string) => {
    const n = parseFloat(text.replace(',', '.').replace(/[^0-9.]/g, ''))
    setLines(prev => prev.map((l, i) => (i === idx ? { ...l, quantity: isNaN(n) ? 0 : n } : l)))
  }

  const removeLine = (idx: number) => setLines(prev => prev.filter((_, i) => i !== idx))

  const save = async () => {
    setSaving(true); setError('')
    try {
      await apiService.setAppointmentProducts(passage.id, lines.filter(l => l.quantity > 0))
      onSaved()
    } catch (e: any) {
      setError(e?.response?.data?.detail || t('planning.toast.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg max-h-[90vh] flex flex-col" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-4 border-b border-gray-100">
          <div className="flex items-center gap-2">
            <Package className="w-5 h-5 text-brand-600" />
            <div>
              <h2 className="font-semibold text-gray-900">{t('passages.productsUsed')}</h2>
              <p className="text-xs text-gray-500">{passage.client_name} · {formatDate(passage.date)} {(passage.start_time || '').slice(0, 5)}</p>
            </div>
          </div>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>

        <div className="p-5 space-y-3 overflow-auto">
          <div className="flex gap-2">
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                autoFocus
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder={t('productsModal.searchProduct')}
                className="w-full pl-9 pr-3 py-2 border border-gray-200 rounded-lg text-sm"
              />
              {results.length > 0 && (
                <div className="absolute z-10 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-52 overflow-auto">
                  {results.map(a => (
                    <button key={a.id} onClick={() => addArticle(a)} className="w-full flex items-center justify-between px-3 py-2 text-sm hover:bg-brand-50 text-left">
                      <span className="truncate">{a.name}</span><Plus className="w-4 h-4 text-brand-600 shrink-0" />
                    </button>
                  ))}
                </div>
              )}
            </div>
            <button onClick={addFree} className="px-3 py-2 rounded-lg bg-gray-100 text-gray-700 text-sm font-medium hover:bg-gray-200">{t('productsModal.free')}</button>
          </div>

          <div className="space-y-2">
            <p className="text-xs font-semibold text-gray-500 uppercase">{t('productsModal.productsCount', { count: lines.length })}</p>
            {lines.length === 0 && <p className="text-sm text-gray-400 text-center py-4">{t('productsModal.noProduct')}</p>}
            {lines.map((l, idx) => (
              <div key={idx} className="flex items-center gap-2 bg-gray-50 rounded-lg p-2">
                <span className="flex-1 text-sm text-gray-800 truncate">{l.article_name}</span>
                <button onClick={() => setQty(idx, -1)} className="w-7 h-7 rounded border border-gray-200 bg-white flex items-center justify-center hover:bg-gray-100"><Minus className="w-3.5 h-3.5" /></button>
                <input
                  value={String(l.quantity)}
                  onChange={e => setQtyValue(idx, e.target.value)}
                  className="w-14 text-center text-sm font-semibold border border-gray-200 rounded py-1"
                />
                <button onClick={() => setQty(idx, 1)} className="w-7 h-7 rounded border border-gray-200 bg-white flex items-center justify-center hover:bg-gray-100"><Plus className="w-3.5 h-3.5" /></button>
                <button onClick={() => removeLine(idx)} className="text-red-500 hover:text-red-700 ml-1"><Trash2 className="w-4 h-4" /></button>
              </div>
            ))}
          </div>

          {error && <p className="text-sm text-red-600">{error}</p>}
        </div>

        <div className="px-5 py-4 border-t border-gray-100 flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border border-gray-300 text-gray-700 text-sm font-medium hover:bg-gray-50">{t('common.cancel')}</button>
          <button onClick={save} disabled={saving} className="px-4 py-2 rounded-lg bg-brand-600 text-white text-sm font-medium hover:bg-brand-700 disabled:opacity-50">
            {saving ? t('planning.saving') : t('productsModal.saveProducts')}
          </button>
        </div>
      </div>
    </div>
  )
}

export default ProductsEditModal
