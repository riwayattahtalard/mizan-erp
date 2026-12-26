import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Plus, Trash2, X, Save, Lock, RefreshCw, AlertTriangle, FileLock2, Archive, Download } from 'lucide-react'

import apiService from '../../services/api'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

const JOURNALS = ['OD', 'VT', 'AC', 'BQ', 'CA']
const emptyLine = () => ({ account: '', label: '', debit: '', credit: '' })
const emptyEntry = () => ({
  journal: 'OD',
  date: new Date().toISOString().slice(0, 10),
  label: '',
  reference: '',
  lines: [emptyLine(), emptyLine()],
})

/**
 * Écritures comptables : le journal complet en consultation, et la saisie
 * manuelle des opérations diverses — régularisations, dotations, charges à
 * payer. Les écritures issues d'un document de gestion sont en lecture seule :
 * elles se régénèrent depuis leur source, les corriger ici serait perdu.
 */
const JournalEntries: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [journal, setJournal] = useState('')
  const [showForm, setShowForm] = useState(false)

  const { data: entries = [], isLoading } = useQuery<any[]>({
    queryKey: ['journal-entries', journal],
    queryFn: () => apiService.getJournalEntries(journal ? { journal } : undefined),
  })
  const { data: status } = useQuery<any>({
    queryKey: ['journal-status'],
    queryFn: () => apiService.getJournalStatus(),
  })

  const sync = useMutation({
    mutationFn: () => apiService.syncAccounting(),
    onSuccess: (r: any) => {
      qc.invalidateQueries({ queryKey: ['journal-entries'] })
      qc.invalidateQueries({ queryKey: ['journal-status'] })
      const errors = r?.errors?.length || 0
      if (errors) toast.error(t('accounting.journal.syncedWithErrors', { count: errors }))
      else toast.success(t('accounting.journal.synced'))
    },
    onError: () => toast.error(t('accounting.journal.syncFailed')),
  })

  const remove = useMutation({
    mutationFn: (id: number) => apiService.deleteJournalEntry(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['journal-entries'] })
      toast.success(t('accounting.journal.deleted'))
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('accounting.journal.deleteFailed')),
  })

  return (
    <div className="space-y-4">
      {status?.chart_seeded === false && (
        <div className="flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
          {t('accounting.journal.chartMissing')}
        </div>
      )}
      {status?.total_unposted > 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
          <div>
            <div className="font-medium">
              {t('accounting.journal.unposted', { count: status.total_unposted })}
            </div>
            <div className="mt-0.5 text-xs">
              {status.rows.filter((r: any) => r.count > 0)
                .map((r: any) => `${r.label} : ${r.count}`).join(' · ')}
            </div>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <select value={journal} onChange={(e) => setJournal(e.target.value)}
          className="rounded-lg border border-gray-300 px-3 py-2 text-sm">
          <option value="">{t('accounting.journal.allJournals')}</option>
          {JOURNALS.map((j) => <option key={j} value={j}>{j}</option>)}
        </select>

        <PeriodLock />
        <FiscalYearClosing />

        <div className="ml-auto flex gap-2">
          <button onClick={() => apiService.exportAccountingReport('entries', 'xlsx', {
            date_from: `${new Date().getFullYear()}-01-01`,
            date_to: new Date().toISOString().slice(0, 10),
          })}
            className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-4 py-2 text-sm hover:bg-gray-50"
            title={t('accounting.journal.exportHint')}>
            <Download className="h-4 w-4" /> {t('accounting.journal.export')}
          </button>
          <button onClick={() => sync.mutate()} disabled={sync.isPending}
            className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-4 py-2 text-sm hover:bg-gray-50 disabled:opacity-60">
            <RefreshCw className={`h-4 w-4 ${sync.isPending ? 'animate-spin' : ''}`} />
            {t('accounting.journal.sync')}
          </button>
          <button onClick={() => setShowForm(true)}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-4 py-2 text-sm text-white hover:bg-brand-700">
            <Plus className="h-4 w-4" /> {t('accounting.journal.new')}
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-gray-50">
            <tr>
              <Th>{t('accounting.journal.entryNumber')}</Th>
              <Th>{t('accounting.cols.date')}</Th>
              <Th>{t('accounting.journal.journal')}</Th>
              <Th>{t('accounting.journal.label')}</Th>
              <Th>{t('accounting.journal.origin')}</Th>
              <Th right>{t('accounting.cols.debit')}</Th>
              <Th right>{t('accounting.cols.credit')}</Th>
              <Th right>{t('purchasing.common.actions')}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {entries.map((entry) => (
              <React.Fragment key={entry.id}>
                <tr className="bg-white">
                  <Td>{entry.entry_number}</Td>
                  <Td>{formatDate(entry.date)}</Td>
                  <Td>{entry.journal}</Td>
                  <Td>{entry.label}</Td>
                  <Td>
                    {entry.source
                      ? <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{entry.source.label}</span>
                      : <span className="rounded bg-brand-50 px-1.5 py-0.5 text-xs text-brand-700">{t('accounting.journal.manual')}</span>}
                  </Td>
                  <Td right>{formatDT(entry.total_debit)}</Td>
                  <Td right>{formatDT(entry.total_credit)}</Td>
                  <Td right>
                    {!entry.is_generated && (
                      <button
                        onClick={() => window.confirm(t('accounting.journal.confirmDelete', { number: entry.entry_number })) && remove.mutate(entry.id)}
                        className="text-red-500 hover:text-red-600" title={t('accounting.journal.delete')}>
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </Td>
                </tr>
                {entry.lines?.map((line: any) => (
                  <tr key={line.id} className="bg-gray-50/60 text-xs text-gray-600">
                    <td />
                    <td className="px-3 py-1">{line.account_code}</td>
                    <td className="px-3 py-1" colSpan={3}>
                      {line.account_name}{line.partner_name ? ` — ${line.partner_name}` : ''}
                    </td>
                    <td className="px-3 py-1 text-right tabular-nums">{Number(line.debit) ? formatDT(line.debit) : ''}</td>
                    <td className="px-3 py-1 text-right tabular-nums">{Number(line.credit) ? formatDT(line.credit) : ''}</td>
                    <td />
                  </tr>
                ))}
              </React.Fragment>
            ))}
            {!isLoading && entries.length === 0 && (
              <tr><td colSpan={8} className="px-3 py-8 text-center text-gray-400">{t('accounting.journal.empty')}</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {showForm && <EntryForm onClose={() => setShowForm(false)} />}
    </div>
  )
}

/** Réglage du verrou de période : ce qui est figé ne bouge plus. */
const PeriodLock: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState('')

  const { data } = useQuery<any>({ queryKey: ['accounting-lock'], queryFn: () => apiService.getAccountingLock() })
  const save = useMutation({
    mutationFn: (lockDate: string | null) => apiService.setAccountingLock(lockDate),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['accounting-lock'] })
      qc.invalidateQueries({ queryKey: ['journal-status'] })
      setEditing(false)
      toast.success(t('accounting.lock.saved'))
    },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('accounting.lock.failed')),
  })

  if (editing) {
    return (
      <div className="flex items-center gap-2 rounded-lg border border-gray-300 px-2 py-1">
        <Lock className="h-4 w-4 text-gray-400" />
        <input type="date" value={value} onChange={(e) => setValue(e.target.value)}
          className="rounded border border-gray-300 px-2 py-1 text-sm" />
        <button onClick={() => save.mutate(value || null)} className="text-brand-600 hover:text-brand-700">
          <Save className="h-4 w-4" />
        </button>
        <button onClick={() => setEditing(false)} className="text-gray-400 hover:text-gray-600">
          <X className="h-4 w-4" />
        </button>
      </div>
    )
  }

  return (
    <button
      onClick={() => { setValue(data?.lock_date || ''); setEditing(true) }}
      title={t('accounting.lock.tooltip')}
      className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-sm ${data?.lock_date ? 'border-amber-300 bg-amber-50 text-amber-800' : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}
    >
      <FileLock2 className="h-4 w-4" />
      {data?.lock_date
        ? t('accounting.lock.lockedUntil', { date: formatDate(data.lock_date) })
        : t('accounting.lock.none')}
    </button>
  )
}

/**
 * Clôture d'exercice. On montre d'abord ce que la clôture ferait (résultat,
 * comptes soldés) : c'est une opération qui fige l'année, elle ne se déclenche
 * pas à l'aveugle.
 */
const FiscalYearClosing: React.FC = () => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [year, setYear] = useState(new Date().getFullYear() - 1)

  const { data: preview, isFetching } = useQuery<any>({
    queryKey: ['closing-preview', year],
    queryFn: () => apiService.getClosingPreview(year),
    enabled: open,
  })

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['closing-preview'] })
    qc.invalidateQueries({ queryKey: ['journal-entries'] })
    qc.invalidateQueries({ queryKey: ['accounting-lock'] })
  }

  const close = useMutation({
    mutationFn: () => apiService.closeFiscalYear(year),
    onSuccess: (r: any) => { invalidate(); toast.success(t('accounting.closing.done', { year, number: r.entry_number })) },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('accounting.closing.failed')),
  })
  const reopen = useMutation({
    mutationFn: () => apiService.reopenFiscalYear(year),
    onSuccess: () => { invalidate(); toast.success(t('accounting.closing.reopened', { year })) },
    onError: (e: any) => toast.error(e?.response?.data?.error || t('accounting.closing.failed')),
  })

  return (
    <>
      <button onClick={() => setOpen(true)}
        className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-600 hover:bg-gray-50">
        <Archive className="h-4 w-4" /> {t('accounting.closing.action')}
      </button>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-lg rounded-lg bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-gray-200 px-5 py-3">
              <h2 className="font-semibold text-gray-900">{t('accounting.closing.title')}</h2>
              <button onClick={() => setOpen(false)} className="text-gray-400 hover:text-gray-600">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4 px-5 py-4">
              <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800">
                {t('accounting.closing.explain')}
              </p>

              <div>
                <label className="mb-1 block text-xs font-medium text-gray-600">{t('accounting.fields.year')}</label>
                <input type="number" value={year} onChange={(e) => setYear(+e.target.value)}
                  className="w-32 rounded-md border border-gray-300 px-3 py-2 text-sm" />
              </div>

              {isFetching && <div className="text-sm text-gray-400">{t('common.loading')}</div>}

              {preview && !isFetching && (
                <div className="space-y-2 rounded-md border border-gray-200 p-3 text-sm">
                  <Row label={t('accounting.closing.period')}
                    value={`${formatDate(preview.start)} → ${formatDate(preview.end)}`} />
                  <Row label={t('accounting.closing.result')}
                    value={`${formatDT(preview.resultat)} (${preview.resultat_type})`} strong />
                  <Row label={t('accounting.closing.accountsToClose')} value={preview.accounts_to_close} />
                  <Row label={t('accounting.closing.state')}
                    value={preview.is_closed ? t('accounting.closing.closed') : t('accounting.closing.open')} />
                </div>
              )}

              <div className="flex justify-end gap-2">
                <button onClick={() => setOpen(false)} className="rounded-lg border px-4 py-2 text-sm">
                  {t('common.cancel')}
                </button>
                {preview?.is_closed ? (
                  <button onClick={() => window.confirm(t('accounting.closing.confirmReopen', { year })) && reopen.mutate()}
                    disabled={reopen.isPending}
                    className="rounded-lg border border-red-300 px-4 py-2 text-sm text-red-600 disabled:opacity-50">
                    {t('accounting.closing.reopen')}
                  </button>
                ) : (
                  <button onClick={() => window.confirm(t('accounting.closing.confirm', { year })) && close.mutate()}
                    disabled={close.isPending || !preview || preview.accounts_to_close === 0}
                    className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-4 py-2 text-sm text-white disabled:opacity-50">
                    <Archive className="h-4 w-4" /> {t('accounting.closing.confirmButton')}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  )
}

const Row: React.FC<{ label: string; value: React.ReactNode; strong?: boolean }> = ({ label, value, strong }) => (
  <div className="flex justify-between">
    <span className="text-gray-500">{label}</span>
    <span className={strong ? 'font-semibold text-gray-900' : 'text-gray-800'}>{value}</span>
  </div>
)

/** Saisie d'une opération diverse : lignes libres, équilibre vérifié en direct. */
const EntryForm: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [form, setForm] = useState<any>(emptyEntry())

  const { data: accounts = [] } = useQuery<any[]>({
    queryKey: ['ledger-accounts'],
    queryFn: () => apiService.getLedgerAccounts({ is_active: true }),
  })

  const totals = useMemo(() => {
    const debit = form.lines.reduce((s: number, l: any) => s + (parseFloat(l.debit) || 0), 0)
    const credit = form.lines.reduce((s: number, l: any) => s + (parseFloat(l.credit) || 0), 0)
    return { debit, credit, diff: debit - credit }
  }, [form.lines])

  const setLine = (i: number, key: string, v: any) =>
    setForm((f: any) => ({ ...f, lines: f.lines.map((l: any, j: number) => (j === i ? { ...l, [key]: v } : l)) }))
  const addLine = () => setForm((f: any) => ({ ...f, lines: [...f.lines, emptyLine()] }))
  const rmLine = (i: number) =>
    setForm((f: any) => ({ ...f, lines: f.lines.filter((_: any, j: number) => j !== i) }))

  const create = useMutation({
    mutationFn: () => apiService.createJournalEntry({
      journal: form.journal,
      date: form.date,
      label: form.label,
      reference: form.reference,
      lines: form.lines
        .filter((l: any) => l.account && (parseFloat(l.debit) || parseFloat(l.credit)))
        .map((l: any) => ({
          account: Number(l.account),
          label: l.label,
          debit: (parseFloat(l.debit) || 0).toFixed(3),
          credit: (parseFloat(l.credit) || 0).toFixed(3),
        })),
    }),
    onSuccess: (created: any) => {
      qc.invalidateQueries({ queryKey: ['journal-entries'] })
      toast.success(t('accounting.journal.created', { number: created.entry_number }))
      onClose()
    },
    onError: (e: any) => {
      const data = e?.response?.data
      const message = data?.error || data?.lines?.[0] || data?.date?.[0]
        || (typeof data === 'object' ? JSON.stringify(data) : null)
      toast.error(String(message || t('accounting.journal.createFailed')))
    },
  })

  const balanced = Math.abs(totals.diff) < 0.0005 && totals.debit > 0
  const canSave = balanced && form.label.trim() && !create.isPending

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-lg bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-gray-200 px-5 py-3">
          <h2 className="font-semibold text-gray-900">{t('accounting.journal.newTitle')}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
        </div>

        <div className="space-y-4 px-5 py-4">
          <p className="rounded-md bg-brand-50 px-3 py-2 text-xs text-brand-800">
            {t('accounting.journal.explain')}
          </p>

          <div className="grid grid-cols-4 gap-3">
            <Field label={t('accounting.journal.journal')}>
              <select value={form.journal} onChange={(e) => setForm({ ...form, journal: e.target.value })} className="input">
                {JOURNALS.map((j) => <option key={j} value={j}>{j}</option>)}
              </select>
            </Field>
            <Field label={t('accounting.cols.date')}>
              <input type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} className="input" />
            </Field>
            <Field label={t('accounting.journal.label')}>
              <input value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })}
                placeholder={t('accounting.journal.labelPlaceholder')} className="input" />
            </Field>
            <Field label={t('accounting.journal.reference')}>
              <input value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} className="input" />
            </Field>
          </div>

          <div className="overflow-hidden rounded-md border border-gray-200">
            <table className="w-full text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-600">{t('accounting.cols.account')}</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-600">{t('accounting.journal.lineLabel')}</th>
                  <th className="px-3 py-2 text-right text-xs font-semibold text-gray-600">{t('accounting.cols.debit')}</th>
                  <th className="px-3 py-2 text-right text-xs font-semibold text-gray-600">{t('accounting.cols.credit')}</th>
                  <th />
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {form.lines.map((line: any, i: number) => (
                  <tr key={i}>
                    <td className="px-2 py-1">
                      <select value={line.account} onChange={(e) => setLine(i, 'account', e.target.value)} className="input">
                        <option value="">—</option>
                        {accounts.map((a: any) => (
                          <option key={a.id} value={a.id}>{a.code} — {a.name}</option>
                        ))}
                      </select>
                    </td>
                    <td className="px-2 py-1">
                      <input value={line.label} onChange={(e) => setLine(i, 'label', e.target.value)} className="input" />
                    </td>
                    <td className="px-2 py-1">
                      <input type="number" step="0.001" min="0" value={line.debit}
                        onChange={(e) => setLine(i, 'debit', e.target.value)}
                        className="input text-right" />
                    </td>
                    <td className="px-2 py-1">
                      <input type="number" step="0.001" min="0" value={line.credit}
                        onChange={(e) => setLine(i, 'credit', e.target.value)}
                        className="input text-right" />
                    </td>
                    <td className="px-2 py-1">
                      {form.lines.length > 2 && (
                        <button onClick={() => rmLine(i)} className="text-red-500"><Trash2 className="h-4 w-4" /></button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="bg-gray-50 font-medium">
                <tr>
                  <td className="px-3 py-2" colSpan={2}>
                    <button onClick={addLine} className="inline-flex items-center gap-1 text-xs text-brand-600">
                      <Plus className="h-3 w-3" /> {t('accounting.journal.addLine')}
                    </button>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{formatDT(totals.debit)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{formatDT(totals.credit)}</td>
                  <td />
                </tr>
              </tfoot>
            </table>
          </div>

          <div className={`rounded-md px-3 py-2 text-sm ${balanced ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'}`}>
            {balanced
              ? t('accounting.journal.balanced')
              : t('accounting.journal.unbalanced', { amount: formatDT(Math.abs(totals.diff)) })}
          </div>

          <div className="flex justify-end gap-2">
            <button onClick={onClose} className="rounded-lg border px-4 py-2 text-sm">{t('common.cancel')}</button>
            <button onClick={() => create.mutate()} disabled={!canSave}
              className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-4 py-2 text-sm text-white disabled:opacity-50">
              <Save className="h-4 w-4" /> {t('common.save')}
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
const Td: React.FC<{ children?: React.ReactNode; right?: boolean }> = ({ children, right }) => (
  <td className={`px-3 py-2 ${right ? 'text-right tabular-nums' : ''}`}>{children}</td>
)
const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div>
    <label className="mb-1 block text-xs font-medium text-gray-600">{label}</label>
    {children}
  </div>
)

export default JournalEntries
