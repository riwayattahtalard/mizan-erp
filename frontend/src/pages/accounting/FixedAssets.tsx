import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Plus, X, Save, Trash2, ChevronDown, Landmark, CalendarClock } from 'lucide-react'

import apiService from '../../services/api'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

const today = () => new Date().toISOString().slice(0, 10)

/**
 * Registre des immobilisations : ce que vaut le patrimoine, ce qui a été amorti,
 * et ce qu'il reste à amortir. Chaque bien se déplie sur son plan, annuité par
 * annuité, en distinguant ce qui est comptabilisé de ce qui est encore prévu.
 */
const FixedAssets: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [open, setOpen] = useState<Record<number, boolean>>({})
  const [asOf, setAsOf] = useState(today())
  const [disposing, setDisposing] = useState<any>(null)

  const { data: assets = [] } = useQuery<any[]>({
    queryKey: ['fixed-assets'], queryFn: () => apiService.getFixedAssets(),
  })
  const { data: register } = useQuery<any>({
    queryKey: ['asset-register', asOf], queryFn: () => apiService.getAssetRegister(asOf),
  })

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['fixed-assets'] })
    qc.invalidateQueries({ queryKey: ['asset-register'] })
    qc.invalidateQueries({ queryKey: ['journal-entries'] })
  }

  const postDepreciation = useMutation({
    mutationFn: (year: number) => apiService.postAssetDepreciation(year),
    onSuccess: (r: any) => { invalidate(); toast.success(t('accounting.assets.posted', { year: r.year, total: formatDT(r.total) })) },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('accounting.assets.postFailed')),
  })
  const remove = useMutation({
    mutationFn: (id: number) => apiService.deleteFixedAsset(id),
    onSuccess: () => { invalidate(); toast.success(t('accounting.assets.deleted')) },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('accounting.assets.deleteFailed')),
  })

  const statusTone = (s: string) => ({
    running: 'bg-brand-100 text-brand-700',
    fully_depreciated: 'bg-gray-100 text-gray-600',
    disposed: 'bg-orange-100 text-orange-700',
    draft: 'bg-amber-100 text-amber-700',
  }[s] || 'bg-gray-100 text-gray-600')

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3 rounded-lg bg-gray-50 p-4">
        <div>
          <label className="mb-1 block text-xs font-medium text-gray-600">{t('accounting.assets.asOf')}</label>
          <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)}
            className="rounded-md border border-gray-300 px-3 py-2 text-sm" />
        </div>
        {register && (
          <div className="flex flex-wrap gap-6 text-sm">
            <Stat label={t('accounting.assets.gross')} value={formatDT(register.totals.gross)} />
            <Stat label={t('accounting.assets.accumulated')} value={formatDT(register.totals.accumulated)} />
            <Stat label={t('accounting.assets.net')} value={formatDT(register.totals.net)} strong />
          </div>
        )}
        <div className="ml-auto flex gap-2">
          <button
            onClick={() => {
              const year = Number(window.prompt(t('accounting.assets.whichYear'), String(new Date().getFullYear() - 1)))
              if (year) postDepreciation.mutate(year)
            }}
            disabled={postDepreciation.isPending}
            className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-4 py-2 text-sm hover:bg-gray-50 disabled:opacity-60">
            <CalendarClock className="h-4 w-4" /> {t('accounting.assets.postDepreciation')}
          </button>
          <button onClick={() => setShowForm(true)}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-4 py-2 text-sm text-white hover:bg-brand-700">
            <Plus className="h-4 w-4" /> {t('accounting.assets.new')}
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-gray-50">
            <tr>
              <Th>{t('accounting.assets.reference')}</Th>
              <Th>{t('accounting.assets.name')}</Th>
              <Th>{t('accounting.assets.inService')}</Th>
              <Th right>{t('accounting.assets.duration')}</Th>
              <Th right>{t('accounting.assets.gross')}</Th>
              <Th right>{t('accounting.assets.accumulated')}</Th>
              <Th right>{t('accounting.assets.net')}</Th>
              <Th>{t('accounting.cols.status')}</Th>
              <Th right>{t('purchasing.common.actions')}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {assets.map((asset) => (
              <React.Fragment key={asset.id}>
                <tr className="cursor-pointer hover:bg-gray-50"
                  onClick={() => setOpen((o) => ({ ...o, [asset.id]: !o[asset.id] }))}>
                  <Td>
                    <span className="inline-flex items-center gap-1">
                      <ChevronDown className={`h-3.5 w-3.5 text-gray-400 transition-transform ${open[asset.id] ? '' : '-rotate-90'}`} />
                      {asset.reference || '—'}
                    </span>
                  </Td>
                  <Td>{asset.name}</Td>
                  <Td>{formatDate(asset.in_service_date)}</Td>
                  <Td right>{asset.duration_years} {t('accounting.assets.years')}</Td>
                  <Td right>{formatDT(asset.acquisition_cost)}</Td>
                  <Td right>{formatDT(asset.accumulated)}</Td>
                  <Td right bold>{formatDT(asset.net_book_value)}</Td>
                  <Td>
                    <span className={`rounded-full px-2 py-0.5 text-xs ${statusTone(asset.status)}`}>
                      {asset.status_display}
                    </span>
                  </Td>
                  <Td right>
                    <span className="inline-flex gap-2" onClick={(e) => e.stopPropagation()}>
                      {asset.status !== 'disposed' && (
                        <button onClick={() => setDisposing(asset)} title={t('accounting.assets.dispose')}
                          className="text-orange-600 hover:text-orange-700">
                          <Landmark className="h-4 w-4" />
                        </button>
                      )}
                      <button
                        onClick={() => window.confirm(t('accounting.assets.confirmDelete', { name: asset.name })) && remove.mutate(asset.id)}
                        className="text-red-500 hover:text-red-600" title={t('common.delete')}>
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </span>
                  </Td>
                </tr>
                {open[asset.id] && (
                  <tr>
                    <td colSpan={9} className="bg-gray-50/70 px-6 py-3">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="text-gray-500">
                            <th className="px-2 py-1 text-left">{t('accounting.assets.year')}</th>
                            <th className="px-2 py-1 text-left">{t('accounting.assets.period')}</th>
                            <th className="px-2 py-1 text-right">{t('accounting.assets.annuity')}</th>
                            <th className="px-2 py-1 text-right">{t('accounting.assets.accumulated')}</th>
                            <th className="px-2 py-1 text-right">{t('accounting.assets.net')}</th>
                            <th className="px-2 py-1 text-left">{t('accounting.assets.entry')}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(asset.depreciation_lines || []).map((line: any) => (
                            <tr key={line.id} className={line.is_posted ? 'text-gray-800' : 'text-gray-400'}>
                              <td className="px-2 py-1">{line.year}</td>
                              <td className="px-2 py-1">{formatDate(line.period_start)} → {formatDate(line.period_end)}</td>
                              <td className="px-2 py-1 text-right tabular-nums">{formatDT(line.amount)}</td>
                              <td className="px-2 py-1 text-right tabular-nums">{formatDT(line.accumulated)}</td>
                              <td className="px-2 py-1 text-right tabular-nums">{formatDT(line.net_book_value)}</td>
                              <td className="px-2 py-1">
                                {line.is_posted
                                  ? <span className="rounded bg-green-100 px-1.5 py-0.5 text-green-700">{line.entry_number}</span>
                                  : <span className="text-gray-400">{t('accounting.assets.planned')}</span>}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </td>
                  </tr>
                )}
              </React.Fragment>
            ))}
            {assets.length === 0 && (
              <tr><td colSpan={9} className="px-3 py-8 text-center text-gray-400">{t('accounting.assets.empty')}</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <p className="text-xs text-gray-500">{t('accounting.assets.methodNote')}</p>

      {showForm && <AssetForm onClose={() => setShowForm(false)} onSaved={invalidate} />}
      {disposing && (
        <DisposeModal asset={disposing} onClose={() => setDisposing(null)} onDone={invalidate} />
      )}
    </div>
  )
}

const AssetForm: React.FC<{ onClose: () => void; onSaved: () => void }> = ({ onClose, onSaved }) => {
  const { t } = useTranslation()
  const [form, setForm] = useState<any>({
    name: '', reference: '', acquisition_date: today(), in_service_date: today(),
    acquisition_cost: '', salvage_value: '0', duration_years: 5,
    asset_account: '', depreciation_account: '', expense_account: '',
  })

  const { data: accounts = [] } = useQuery<any[]>({
    queryKey: ['ledger-accounts'], queryFn: () => apiService.getLedgerAccounts({ is_active: true }),
  })

  // Comptes proposés par défaut : valeur brute 22, amortissements 28, dotation 68.
  React.useEffect(() => {
    if (!accounts.length || form.asset_account) return
    const pick = (code: string) => accounts.find((a: any) => a.code === code)?.id || ''
    setForm((f: any) => ({
      ...f, asset_account: pick('22'), depreciation_account: pick('28'), expense_account: pick('68'),
    }))
  }, [accounts, form.asset_account])

  const save = useMutation({
    mutationFn: () => apiService.createFixedAsset({
      ...form,
      acquisition_cost: String(form.acquisition_cost || 0),
      salvage_value: String(form.salvage_value || 0),
      duration_years: Number(form.duration_years),
      asset_account: Number(form.asset_account),
      depreciation_account: Number(form.depreciation_account),
      expense_account: Number(form.expense_account),
    }),
    onSuccess: () => { onSaved(); toast.success(t('accounting.assets.created')); onClose() },
    onError: (e: any) => {
      const d = e?.response?.data
      toast.error(String(d?.error || Object.values(d || {})[0] || t('accounting.assets.saveFailed')))
    },
  })

  const canSave = form.name.trim() && Number(form.acquisition_cost) > 0
    && Number(form.duration_years) > 0 && form.asset_account && !save.isPending

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-lg bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-gray-200 px-5 py-3">
          <h2 className="font-semibold text-gray-900">{t('accounting.assets.newTitle')}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
        </div>

        <div className="space-y-4 px-5 py-4">
          <p className="rounded-md bg-brand-50 px-3 py-2 text-xs text-brand-800">
            {t('accounting.assets.explain')}
          </p>

          <div className="grid grid-cols-2 gap-3">
            <Field label={t('accounting.assets.name')}>
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="input" />
            </Field>
            <Field label={t('accounting.assets.reference')}>
              <input value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} className="input" />
            </Field>
            <Field label={t('accounting.assets.acquisitionDate')}>
              <input type="date" value={form.acquisition_date}
                onChange={(e) => setForm({ ...form, acquisition_date: e.target.value })} className="input" />
            </Field>
            <Field label={t('accounting.assets.inServiceDate')}>
              <input type="date" value={form.in_service_date}
                onChange={(e) => setForm({ ...form, in_service_date: e.target.value })} className="input" />
            </Field>
            <Field label={t('accounting.assets.cost')}>
              <input type="number" step="0.001" value={form.acquisition_cost}
                onChange={(e) => setForm({ ...form, acquisition_cost: e.target.value })} className="input" />
            </Field>
            <Field label={t('accounting.assets.salvage')}>
              <input type="number" step="0.001" value={form.salvage_value}
                onChange={(e) => setForm({ ...form, salvage_value: e.target.value })} className="input" />
            </Field>
            <Field label={t('accounting.assets.duration')}>
              <input type="number" min="1" value={form.duration_years}
                onChange={(e) => setForm({ ...form, duration_years: e.target.value })} className="input" />
            </Field>
          </div>

          <div className="grid grid-cols-3 gap-3">
            {([
              ['asset_account', t('accounting.assets.assetAccount')],
              ['depreciation_account', t('accounting.assets.depreciationAccount')],
              ['expense_account', t('accounting.assets.expenseAccount')],
            ] as const).map(([key, label]) => (
              <Field key={key} label={label}>
                <select value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} className="input">
                  <option value="">—</option>
                  {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                </select>
              </Field>
            ))}
          </div>

          <div className="flex justify-end gap-2">
            <button onClick={onClose} className="rounded-lg border px-4 py-2 text-sm">{t('common.cancel')}</button>
            <button onClick={() => save.mutate()} disabled={!canSave}
              className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-4 py-2 text-sm text-white disabled:opacity-50">
              <Save className="h-4 w-4" /> {t('common.save')}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

const DisposeModal: React.FC<{ asset: any; onClose: () => void; onDone: () => void }> = ({ asset, onClose, onDone }) => {
  const { t } = useTranslation()
  const [date, setDate] = useState(today())
  const [amount, setAmount] = useState('0')

  const dispose = useMutation({
    mutationFn: () => apiService.disposeFixedAsset(asset.id, { date, amount: String(amount || 0) }),
    onSuccess: (r: any) => {
      onDone()
      toast.success(t('accounting.assets.disposed', { type: r.gain_type, amount: formatDT(Math.abs(r.gain)) }))
      onClose()
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('accounting.assets.disposeFailed')),
  })

  const gain = Number(amount || 0) - Number(asset.net_book_value || 0)

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-md rounded-lg bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-gray-200 px-5 py-3">
          <h2 className="font-semibold text-gray-900">{t('accounting.assets.disposeTitle', { name: asset.name })}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
        </div>
        <div className="space-y-4 px-5 py-4">
          <p className="rounded-md bg-orange-50 px-3 py-2 text-xs text-orange-800">
            {t('accounting.assets.disposeExplain')}
          </p>
          <Field label={t('accounting.assets.disposalDate')}>
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="input" />
          </Field>
          <Field label={t('accounting.assets.disposalPrice')}>
            <input type="number" step="0.001" value={amount} onChange={(e) => setAmount(e.target.value)} className="input" />
          </Field>
          <div className="flex justify-between rounded-md bg-gray-50 px-3 py-2 text-sm">
            <span className="text-gray-600">{t('accounting.assets.netAtDisposal')}</span>
            <span className="font-medium">{formatDT(asset.net_book_value)}</span>
          </div>
          <div className={`flex justify-between rounded-md px-3 py-2 text-sm ${gain >= 0 ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'}`}>
            <span>{gain >= 0 ? t('accounting.assets.gain') : t('accounting.assets.loss')}</span>
            <span className="font-semibold">{formatDT(Math.abs(gain))}</span>
          </div>
          <div className="flex justify-end gap-2">
            <button onClick={onClose} className="rounded-lg border px-4 py-2 text-sm">{t('common.cancel')}</button>
            <button onClick={() => dispose.mutate()} disabled={dispose.isPending}
              className="rounded-lg bg-orange-600 px-4 py-2 text-sm text-white disabled:opacity-50">
              {t('accounting.assets.confirmDispose')}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

const Th: React.FC<{ children: React.ReactNode; right?: boolean }> = ({ children, right }) => (
  <th className={`px-3 py-2 text-xs font-semibold uppercase text-gray-600 ${right ? 'text-right' : 'text-left'}`}>{children}</th>
)
const Td: React.FC<{ children?: React.ReactNode; right?: boolean; bold?: boolean }> = ({ children, right, bold }) => (
  <td className={`px-3 py-2 ${right ? 'text-right tabular-nums' : ''} ${bold ? 'font-semibold' : ''}`}>{children}</td>
)
const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div>
    <label className="mb-1 block text-xs font-medium text-gray-600">{label}</label>
    {children}
  </div>
)
const Stat: React.FC<{ label: string; value: string; strong?: boolean }> = ({ label, value, strong }) => (
  <div className="flex flex-col">
    <span className="text-xs text-gray-500">{label}</span>
    <span className={strong ? 'font-bold text-gray-900' : 'text-gray-800'}>{value}</span>
  </div>
)

export default FixedAssets
