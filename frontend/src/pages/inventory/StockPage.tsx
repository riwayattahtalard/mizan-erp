import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Plus, Package, AlertTriangle, Warehouse as WarehouseIcon, Trash2, X, Boxes, CalendarX } from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import ArticleSelect from '../../components/ui/ArticleSelect'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

type Tab = 'levels' | 'moves' | 'lots' | 'warehouses'

// Gestion de stock : niveaux (multi-dépôts, CUMP, alertes), mouvements,
// lots/péremptions et dépôts.
const StockPage: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [tab, setTab] = useState<Tab>('levels')
  const [showMove, setShowMove] = useState(false)
  const [showWarehouse, setShowWarehouse] = useState(false)

  const { data: levels = [], isLoading: levelsLoading } = useQuery({
    queryKey: ['stock-levels'], queryFn: () => apiService.getStockLevels(),
  })
  const { data: movesData, isLoading: movesLoading } = useQuery({
    queryKey: ['stock-moves'], queryFn: () => apiService.getStockMoves(), enabled: tab === 'moves',
  })
  const moves = movesData?.results ?? movesData ?? []
  const { data: expiring = [] } = useQuery({
    queryKey: ['stock-expiring'], queryFn: () => apiService.getExpiringLots(90), enabled: tab === 'lots' || tab === 'levels',
  })
  const { data: warehousesData } = useQuery({
    queryKey: ['warehouses'], queryFn: () => apiService.getWarehouses(),
  })
  const warehouses = warehousesData?.results ?? warehousesData ?? []

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['stock-levels'] })
    queryClient.invalidateQueries({ queryKey: ['stock-moves'] })
    queryClient.invalidateQueries({ queryKey: ['stock-expiring'] })
    queryClient.invalidateQueries({ queryKey: ['warehouses'] })
  }

  const deleteMove = useMutation({
    mutationFn: (id: number) => apiService.deleteStockMove(id),
    onSuccess: () => { invalidate(); toast.success(t('stock.moveDeleted')) },
  })

  const lowCount = levels.filter((l: any) => l.low_stock).length
  const expSoon = expiring.filter((e: any) => !e.expired).length
  const expDone = expiring.filter((e: any) => e.expired).length

  const TABS: { key: Tab; icon: any }[] = [
    { key: 'levels', icon: Boxes },
    { key: 'moves', icon: Package },
    { key: 'lots', icon: CalendarX },
    { key: 'warehouses', icon: WarehouseIcon },
  ]

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t('stock.title')}</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">{t('stock.subtitle')}</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setShowWarehouse(true)}>
            <WarehouseIcon className="h-4 w-4 mr-2" />{t('stock.newWarehouse')}
          </Button>
          <Button variant="primary" onClick={() => setShowMove(true)}>
            <Plus className="h-4 w-4 mr-2" />{t('stock.newMove')}
          </Button>
        </div>
      </div>

      {/* Alertes */}
      {(lowCount > 0 || expSoon > 0 || expDone > 0) && (
        <div className="flex flex-wrap gap-3">
          {lowCount > 0 && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-red-50 px-3 py-1 text-sm text-red-700">
              <AlertTriangle className="h-4 w-4" />{t('stock.lowAlert', { count: lowCount })}
            </span>
          )}
          {expDone > 0 && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-red-50 px-3 py-1 text-sm text-red-700">
              <CalendarX className="h-4 w-4" />{t('stock.expiredAlert', { count: expDone })}
            </span>
          )}
          {expSoon > 0 && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-3 py-1 text-sm text-amber-700">
              <CalendarX className="h-4 w-4" />{t('stock.expiringAlert', { count: expSoon })}
            </span>
          )}
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-gray-700 flex gap-1">
        {TABS.map(({ key, icon: Icon }) => (
          <button key={key} onClick={() => setTab(key)}
            className={`inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium border-b-2 -mb-px ${
              tab === key ? 'border-brand-600 text-brand-600' : 'border-transparent text-gray-500 hover:text-gray-700'
            }`}>
            <Icon className="h-4 w-4" />{t(`stock.tabs.${key}`)}
          </button>
        ))}
      </div>

      {/* Niveaux */}
      {tab === 'levels' && (levelsLoading ? <Spinner /> : (
        <TableWrap>
          <thead className="bg-gray-50 dark:bg-gray-800 text-left">
            <tr>
              <Th>{t('stock.cols.article')}</Th>
              <Th right>{t('stock.cols.quantity')}</Th>
              <Th>{t('stock.cols.byWarehouse')}</Th>
              <Th right>{t('stock.cols.avgCost')}</Th>
              <Th right>{t('stock.cols.value')}</Th>
              <Th>{t('stock.cols.alert')}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {levels.length === 0 && <EmptyRow cols={6} text={t('stock.emptyLevels')} />}
            {levels.map((l: any) => (
              <tr key={l.article_id} className={l.low_stock ? 'bg-red-50/50' : ''}>
                <td className="px-3 py-2 font-medium">{l.article}</td>
                <td className="px-3 py-2 text-right font-semibold">{l.quantity}</td>
                <td className="px-3 py-2 text-xs text-gray-500">
                  {l.by_warehouse.map((w: any) => `${w.warehouse}: ${w.quantity}`).join(' · ')}
                </td>
                <td className="px-3 py-2 text-right">{l.avg_cost != null ? formatDT(l.avg_cost) : '—'}</td>
                <td className="px-3 py-2 text-right">{l.stock_value != null ? formatDT(l.stock_value) : '—'}</td>
                <td className="px-3 py-2">
                  {l.low_stock && (
                    <span className="inline-flex items-center gap-1 text-xs text-red-600 font-medium">
                      <AlertTriangle className="h-3.5 w-3.5" />{t('stock.low')} (&lt; {l.min_stock_level})
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      ))}

      {/* Mouvements */}
      {tab === 'moves' && (movesLoading ? <Spinner /> : (
        <TableWrap>
          <thead className="bg-gray-50 dark:bg-gray-800 text-left">
            <tr>
              <Th>{t('stock.cols.date')}</Th><Th>{t('stock.cols.type')}</Th>
              <Th>{t('stock.cols.article')}</Th><Th>{t('stock.cols.warehouse')}</Th>
              <Th>{t('stock.cols.lot')}</Th><Th right>{t('stock.cols.quantity')}</Th>
              <Th right>{t('stock.cols.unitCost')}</Th><Th>{t('stock.cols.reference')}</Th><Th />
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {moves.length === 0 && <EmptyRow cols={9} text={t('stock.emptyMoves')} />}
            {moves.map((m: any) => (
              <tr key={m.id}>
                <td className="px-3 py-2 whitespace-nowrap">{formatDate(m.date)}</td>
                <td className="px-3 py-2"><MoveBadge type={m.move_type} /></td>
                <td className="px-3 py-2">{m.article_name}</td>
                <td className="px-3 py-2 text-xs">
                  {m.warehouse_name}{m.move_type === 'transfer' && m.warehouse_dest_name ? ` → ${m.warehouse_dest_name}` : ''}
                </td>
                <td className="px-3 py-2 text-xs">{m.lot_number || '—'}</td>
                <td className="px-3 py-2 text-right font-medium">{m.quantity}</td>
                <td className="px-3 py-2 text-right">{m.unit_cost != null ? formatDT(m.unit_cost) : '—'}</td>
                <td className="px-3 py-2 text-xs text-gray-500">{m.reference || '—'}</td>
                <td className="px-3 py-2 text-right">
                  <button title={t('common.delete')} className="p-1 text-gray-400 hover:text-red-600"
                    onClick={() => window.confirm(t('stock.confirmDeleteMove')) && deleteMove.mutate(m.id)}>
                    <Trash2 className="h-4 w-4" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      ))}

      {/* Lots / péremptions */}
      {tab === 'lots' && (
        <TableWrap>
          <thead className="bg-gray-50 dark:bg-gray-800 text-left">
            <tr>
              <Th>{t('stock.cols.lot')}</Th><Th>{t('stock.cols.article')}</Th>
              <Th>{t('stock.cols.expiry')}</Th><Th right>{t('stock.cols.daysLeft')}</Th>
              <Th right>{t('stock.cols.quantity')}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {expiring.length === 0 && <EmptyRow cols={5} text={t('stock.emptyLots')} />}
            {expiring.map((e: any) => (
              <tr key={e.lot_id} className={e.expired ? 'bg-red-50/60' : (e.days_left != null && e.days_left <= 30 ? 'bg-amber-50/60' : '')}>
                <td className="px-3 py-2 font-medium">{e.lot_number}</td>
                <td className="px-3 py-2">{e.article}</td>
                <td className="px-3 py-2">{e.expiry_date ? formatDate(e.expiry_date) : '—'}</td>
                <td className={`px-3 py-2 text-right font-medium ${e.expired ? 'text-red-600' : (e.days_left != null && e.days_left <= 30 ? 'text-amber-600' : '')}`}>
                  {e.expired ? t('stock.expired') : (e.days_left ?? '—')}
                </td>
                <td className="px-3 py-2 text-right">{e.quantity}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}

      {/* Dépôts */}
      {tab === 'warehouses' && (
        <TableWrap>
          <thead className="bg-gray-50 dark:bg-gray-800 text-left">
            <tr><Th>{t('stock.cols.warehouse')}</Th><Th>{t('stock.cols.code')}</Th><Th>{t('stock.cols.address')}</Th></tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
            {warehouses.length === 0 && <EmptyRow cols={3} text={t('stock.emptyWarehouses')} />}
            {warehouses.map((w: any) => (
              <tr key={w.id}>
                <td className="px-3 py-2 font-medium">{w.name}</td>
                <td className="px-3 py-2">{w.code || '—'}</td>
                <td className="px-3 py-2 text-gray-500">{w.address || '—'}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}

      {showMove && <MoveModal warehouses={warehouses} onClose={() => setShowMove(false)} onDone={invalidate} />}
      {showWarehouse && <WarehouseModal onClose={() => setShowWarehouse(false)} onDone={invalidate} />}
    </div>
  )
}

const Spinner = () => <div className="flex justify-center py-12"><LoadingSpinner size="lg" /></div>
const Th: React.FC<{ children?: React.ReactNode; right?: boolean }> = ({ children, right }) => (
  <th className={`px-3 py-2 text-xs font-semibold uppercase tracking-wide text-gray-500 ${right ? 'text-right' : ''}`}>{children}</th>
)
const TableWrap: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-700">
    <table className="w-full text-sm">{children}</table>
  </div>
)
const EmptyRow: React.FC<{ cols: number; text: string }> = ({ cols, text }) => (
  <tr><td colSpan={cols} className="px-3 py-10 text-center text-sm text-gray-400">{text}</td></tr>
)

const MoveBadge: React.FC<{ type: string }> = ({ type }) => {
  const { t } = useTranslation()
  const tones: Record<string, string> = {
    in: 'bg-green-100 text-green-700', out: 'bg-red-100 text-red-700',
    adjust: 'bg-brand-100 text-brand-700', transfer: 'bg-purple-100 text-purple-700',
  }
  return <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${tones[type] || ''}`}>{t(`stock.types.${type}`)}</span>
}

// ------------------------------------------------------------------ modals
const MoveModal: React.FC<{ warehouses: any[]; onClose: () => void; onDone: () => void }> = ({ warehouses, onClose, onDone }) => {
  const { t } = useTranslation()
  const [form, setForm] = useState<any>({
    move_type: 'in', article: null, warehouse: warehouses[0]?.id || '', warehouse_dest: '',
    quantity: '', unit_cost: '', date: new Date().toISOString().slice(0, 10),
    reference: '', lot_number: '', expiry_date: '',
  })
  const set = (k: string, v: any) => setForm((p: any) => ({ ...p, [k]: v }))

  // Le dépôt par défaut ne peut être choisi qu'une fois la liste chargée. Sans
  // ce rattrapage, ouvrir la fenêtre avant l'arrivée des dépôts laissait le
  // champ vide — alors que le `<select>` affichait le premier dépôt, faute
  // d'option neutre. L'utilisateur voyait un dépôt sélectionné, l'API recevait
  // une valeur nulle et refusait le mouvement avec « Ce champ ne peut être nul ».
  React.useEffect(() => {
    if (!form.warehouse && warehouses.length) set('warehouse', warehouses[0].id)
  }, [warehouses, form.warehouse])

  const save = useMutation({
    mutationFn: async () => {
      let lotId: number | undefined
      if (form.lot_number && form.article) {
        const lot = await apiService.createStockLot({
          article: form.article, lot_number: form.lot_number,
          expiry_date: form.expiry_date || null,
        })
        lotId = lot.id
      }
      return apiService.createStockMove({
        move_type: form.move_type, article: form.article,
        warehouse: form.warehouse,
        warehouse_dest: form.move_type === 'transfer' ? form.warehouse_dest : undefined,
        lot: lotId, quantity: form.quantity,
        unit_cost: form.move_type === 'in' && form.unit_cost ? form.unit_cost : undefined,
        date: form.date, reference: form.reference,
      })
    },
    onSuccess: () => { onDone(); onClose(); toast.success(t('stock.moveCreated')) },
    onError: (err: any) => {
      const data = err?.response?.data
      toast.error(typeof data === 'object' ? Object.values(data).flat().join(' ') : t('errors.generic'))
    },
  })

  return (
    <Modal title={t('stock.newMove')} onClose={onClose}>
      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <Labeled label={t('stock.cols.type')}>
            <select value={form.move_type} onChange={(e) => set('move_type', e.target.value)} className="input">
              {['in', 'out', 'adjust', 'transfer'].map((k) => <option key={k} value={k}>{t(`stock.types.${k}`)}</option>)}
            </select>
          </Labeled>
          <Labeled label={t('stock.cols.date')}>
            <input type="date" value={form.date} onChange={(e) => set('date', e.target.value)} className="input" />
          </Labeled>
        </div>
        <Labeled label={t('stock.cols.article')}>
          <ArticleSelect value={form.article} onChange={(a: any) => set('article', a ? a.id : null)} />
        </Labeled>
        <div className="grid grid-cols-2 gap-3">
          <Labeled label={form.move_type === 'transfer' ? t('stock.sourceWarehouse') : t('stock.cols.warehouse')}>
            <select value={form.warehouse} onChange={(e) => set('warehouse', e.target.value)} className="input">
              {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </Labeled>
          {form.move_type === 'transfer' && (
            <Labeled label={t('stock.destWarehouse')}>
              <select value={form.warehouse_dest} onChange={(e) => set('warehouse_dest', e.target.value)} className="input">
                <option value="">—</option>
                {warehouses.filter((w) => String(w.id) !== String(form.warehouse)).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            </Labeled>
          )}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Labeled label={t('stock.cols.quantity') + (form.move_type === 'adjust' ? ' (±)' : '')}>
            <input type="number" step="0.001" value={form.quantity} onChange={(e) => set('quantity', e.target.value)} className="input" />
          </Labeled>
          {form.move_type === 'in' && (
            <Labeled label={t('stock.cols.unitCost')}>
              <input type="number" step="0.001" value={form.unit_cost} onChange={(e) => set('unit_cost', e.target.value)} className="input" />
            </Labeled>
          )}
        </div>
        {form.move_type === 'in' && (
          <div className="grid grid-cols-2 gap-3">
            <Labeled label={t('stock.lotNumber')}>
              <input value={form.lot_number} onChange={(e) => set('lot_number', e.target.value)} placeholder={t('stock.lotOptional')} className="input" />
            </Labeled>
            <Labeled label={t('stock.cols.expiry')}>
              <input type="date" value={form.expiry_date} onChange={(e) => set('expiry_date', e.target.value)} className="input" />
            </Labeled>
          </div>
        )}
        <Labeled label={t('stock.cols.reference')}>
          <input value={form.reference} onChange={(e) => set('reference', e.target.value)} className="input" />
        </Labeled>
      </div>
      <div className="flex justify-end gap-2 mt-5">
        <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
        {/* Le dépôt fait partie des conditions : un mouvement sans dépôt est
            refusé par l'API, autant ne pas laisser cliquer. */}
        <Button variant="primary" disabled={!form.article || !form.quantity || !form.warehouse || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? t('common.loading') : t('common.save')}
        </Button>
      </div>
    </Modal>
  )
}

const WarehouseModal: React.FC<{ onClose: () => void; onDone: () => void }> = ({ onClose, onDone }) => {
  const { t } = useTranslation()
  const [form, setForm] = useState({ name: '', code: '', address: '' })
  const save = useMutation({
    mutationFn: () => apiService.createWarehouse(form),
    onSuccess: () => { onDone(); onClose(); toast.success(t('stock.warehouseCreated')) },
    onError: () => toast.error(t('errors.generic')),
  })
  return (
    <Modal title={t('stock.newWarehouse')} onClose={onClose}>
      <div className="space-y-3">
        <Labeled label={t('stock.cols.warehouse')}>
          <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="input" />
        </Labeled>
        <div className="grid grid-cols-2 gap-3">
          <Labeled label={t('stock.cols.code')}>
            <input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} className="input" />
          </Labeled>
          <Labeled label={t('stock.cols.address')}>
            <input value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} className="input" />
          </Labeled>
        </div>
      </div>
      <div className="flex justify-end gap-2 mt-5">
        <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="primary" disabled={!form.name || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? t('common.loading') : t('common.save')}
        </Button>
      </div>
    </Modal>
  )
}

const Modal: React.FC<{ title: string; onClose: () => void; children: React.ReactNode }> = ({ title, onClose, children }) => (
  <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
    <div className="bg-white rounded-xl shadow-xl w-full max-w-lg max-h-[90vh] overflow-auto p-5" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-center justify-between mb-4">
        <h2 className="font-semibold text-gray-900">{title}</h2>
        <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
      </div>
      {children}
    </div>
  </div>
)

const Labeled: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div>
    <label className="block text-xs font-medium text-gray-600 mb-1">{label}</label>
    {children}
  </div>
)

export default StockPage
