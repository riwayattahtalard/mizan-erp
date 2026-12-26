import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Plus, Trash2 } from 'lucide-react'

import { apiService } from '../../services/api'
import { formatDT } from '../../utils/currency'
import Button from '../../components/ui/Button'
import { formatDate } from '../../utils/date'

/**
 * Saisie de ce que la prévision ne peut pas deviner : le solde des comptes
 * (point de départ de la courbe) et les mouvements hors factures — salaires,
 * TVA, loyer, échéances de crédit. Sans eux, la courbe dit la variation et
 * non la position.
 */

const today = () => new Date().toISOString().slice(0, 10)
const emptyAccount = () => ({ name: '', kind: 'bank', balance: '', balance_date: today(), overdraft_limit: '0' })
const emptyEntry = () => ({ label: '', direction: 'out', amount: '', start_date: today(), recurrence: 'monthly', end_date: '' })

const errorMessage = (e: any) => {
  const data = e?.response?.data
  const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
  return String(Array.isArray(premier) ? premier[0] : premier || 'Enregistrement refusé.')
}

const CashSetup: React.FC = () => {
  const queryClient = useQueryClient()
  const [account, setAccount] = useState(emptyAccount())
  const [entry, setEntry] = useState(emptyEntry())

  const accountsQuery = useQuery<any[]>({ queryKey: ['cash-accounts'], queryFn: () => apiService.getCashAccounts() })
  const entriesQuery = useQuery<any[]>({ queryKey: ['cash-entries'], queryFn: () => apiService.getCashEntries() })

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['cash-accounts'] })
    queryClient.invalidateQueries({ queryKey: ['cash-entries'] })
    queryClient.invalidateQueries({ queryKey: ['cashflow-forecast'] })
  }
  const onError = (e: any) => toast.error(errorMessage(e))

  const saveAccount = useMutation({
    mutationFn: ({ data, id }: { data: any; id?: number }) => apiService.saveCashAccount(data, id),
    onSuccess: () => { setAccount(emptyAccount()); refresh() },
    onError,
  })
  const deleteAccount = useMutation({ mutationFn: (id: number) => apiService.deleteCashAccount(id), onSuccess: refresh, onError })
  const saveEntry = useMutation({
    mutationFn: () => apiService.saveCashEntry({ ...entry, end_date: entry.end_date || null }),
    onSuccess: () => { setEntry(emptyEntry()); refresh() },
    onError,
  })
  const deleteEntry = useMutation({ mutationFn: (id: number) => apiService.deleteCashEntry(id), onSuccess: refresh, onError })

  const accounts = accountsQuery.data || []
  const entries = entriesQuery.data || []

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="rounded-xl border border-gray-200 dark:border-gray-700 p-4 space-y-3">
        <h3 className="font-medium text-gray-900 dark:text-white">Comptes de trésorerie</h3>
        <ul className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
          {accounts.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span>
                {c.name}
                <span className="ml-2 text-xs text-gray-500">
                  {c.kind_display} · arrêté au {formatDate(c.balance_date)}{c.is_stale && ' · à rafraîchir'}
                </span>
              </span>
              <span className="flex items-center gap-2">
                <span className="tabular-nums font-medium">{formatDT(c.balance)}</span>
                <button type="button" className="text-xs text-brand-600 hover:underline"
                        onClick={() => {
                          const solde = window.prompt(`Nouveau solde de ${c.name} (au ${today()})`, c.balance)
                          if (solde !== null) saveAccount.mutate({ id: c.id, data: { balance: solde, balance_date: today() } })
                        }}>Mettre à jour</button>
                <button type="button" aria-label={`Supprimer ${c.name}`} className="text-gray-400 hover:text-red-500"
                        onClick={() => window.confirm(`Supprimer le compte ${c.name} ?`) && deleteAccount.mutate(c.id)}>
                  <Trash2 className="h-4 w-4" />
                </button>
              </span>
            </li>
          ))}
        </ul>
        <div className="grid gap-2 sm:grid-cols-5 items-end">
          <input className="input sm:col-span-2" placeholder="Libellé (BIAT courant)" value={account.name}
                 onChange={(e) => setAccount({ ...account, name: e.target.value })} />
          <select className="input" value={account.kind} onChange={(e) => setAccount({ ...account, kind: e.target.value })}>
            <option value="bank">Banque</option>
            <option value="cash">Caisse</option>
            <option value="credit_line">Ligne de crédit</option>
          </select>
          <input className="input" type="number" step="0.001" placeholder="Solde" value={account.balance}
                 onChange={(e) => setAccount({ ...account, balance: e.target.value })} />
          <input className="input" type="number" step="0.001" placeholder="Découvert autorisé" aria-label="Découvert autorisé"
                 value={account.overdraft_limit}
                 onChange={(e) => setAccount({ ...account, overdraft_limit: e.target.value })} />
        </div>
        <Button size="sm" loading={saveAccount.isPending} disabled={!account.name.trim() || account.balance === ''}
                onClick={() => saveAccount.mutate({ data: account })}>
          <Plus className="h-4 w-4 mr-1" /> Ajouter le compte
        </Button>
      </div>

      <div className="rounded-xl border border-gray-200 dark:border-gray-700 p-4 space-y-3">
        <h3 className="font-medium text-gray-900 dark:text-white">Mouvements prévus hors factures</h3>
        <ul className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
          {entries.map((m) => (
            <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span>
                {m.label}
                <span className="ml-2 text-xs text-gray-500">
                  {m.recurrence_display} · dès le {formatDate(m.start_date)}{m.end_date ? ` jusqu'au ${formatDate(m.end_date)}` : ''}
                </span>
              </span>
              <span className="flex items-center gap-2">
                <span className={`tabular-nums font-medium ${m.direction === 'out' ? 'text-red-600' : 'text-green-600'}`}>
                  {m.direction === 'out' ? '−' : '+'}{formatDT(m.amount)}
                </span>
                <button type="button" aria-label={`Supprimer ${m.label}`} className="text-gray-400 hover:text-red-500"
                        onClick={() => window.confirm(`Supprimer « ${m.label} » ?`) && deleteEntry.mutate(m.id)}>
                  <Trash2 className="h-4 w-4" />
                </button>
              </span>
            </li>
          ))}
        </ul>
        <div className="grid gap-2 sm:grid-cols-6 items-end">
          <input className="input sm:col-span-2" placeholder="Libellé (Salaires)" value={entry.label}
                 onChange={(e) => setEntry({ ...entry, label: e.target.value })} />
          <select className="input" value={entry.direction} onChange={(e) => setEntry({ ...entry, direction: e.target.value })}>
            <option value="out">Décaissement</option>
            <option value="in">Encaissement</option>
          </select>
          <input className="input" type="number" step="0.001" placeholder="Montant" value={entry.amount}
                 onChange={(e) => setEntry({ ...entry, amount: e.target.value })} />
          <input className="input" type="date" aria-label="Première échéance" value={entry.start_date}
                 onChange={(e) => setEntry({ ...entry, start_date: e.target.value })} />
          <select className="input" value={entry.recurrence} onChange={(e) => setEntry({ ...entry, recurrence: e.target.value })}>
            <option value="once">Une fois</option>
            <option value="monthly">Mensuel</option>
            <option value="quarterly">Trimestriel</option>
            <option value="yearly">Annuel</option>
          </select>
        </div>
        <Button size="sm" loading={saveEntry.isPending} disabled={!entry.label.trim() || !entry.amount}
                onClick={() => saveEntry.mutate()}>
          <Plus className="h-4 w-4 mr-1" /> Ajouter le mouvement
        </Button>
      </div>
    </div>
  )
}

export default CashSetup
