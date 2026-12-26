import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  Banknote, Check, Paperclip, Plus, Receipt, Send, Trash2, X,
} from 'lucide-react'

import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { formatDT } from '../../utils/currency'
import ExpenseForm from './components/ExpenseForm'
import { formatDate } from '../../utils/date'

const STATUS_LABELS: Record<string, string> = {
  draft: 'Brouillon', submitted: 'À valider', approved: 'Validée',
  rejected: 'Refusée', reimbursed: 'Remboursée',
}

const STATUS_STYLES: Record<string, string> = {
  draft: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-300',
  submitted: 'bg-amber-100 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300',
  approved: 'bg-brand-100 text-brand-700 dark:bg-brand-500/20 dark:text-brand-300',
  rejected: 'bg-red-100 text-red-700 dark:bg-red-500/20 dark:text-red-300',
  reimbursed: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300',
}

const TABS = [
  { key: 'submitted', label: 'À valider' },
  { key: 'draft', label: 'Mes brouillons' },
  { key: 'approved', label: 'À rembourser' },
  { key: 'reimbursed', label: 'Remboursées' },
  { key: 'rejected', label: 'Refusées' },
]

/**
 * Notes de frais : file de validation et remboursements.
 *
 * L'onglet ouvert par défaut est « À valider » — c'est la seule chose qui
 * bloque quelqu'un d'autre. Le reste est de la consultation.
 */
const ExpensesPage: React.FC = () => {
  const queryClient = useQueryClient()
  const [tab, setTab] = useState('submitted')
  const [showForm, setShowForm] = useState(false)
  const [selected, setSelected] = useState<number[]>([])

  const { data: summary } = useQuery({
    queryKey: ['expense-summary'],
    queryFn: () => apiService.getExpenseSummary(),
  })
  const canReview = summary?.can_review

  const { data: listData, isLoading } = useQuery({
    queryKey: ['expenses', tab],
    queryFn: () => apiService.getExpenses(
      tab === 'draft' ? { status: 'draft', mine: 'true' } : { status: tab },
    ),
  })
  const expenses = listData?.results ?? listData ?? []

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['expenses'] })
    queryClient.invalidateQueries({ queryKey: ['expense-summary'] })
    setSelected([])
  }

  const submit = useMutation({
    mutationFn: (id: number) => apiService.submitExpense(id),
    onSuccess: () => { invalidate(); toast.success('Note envoyée à validation') },
    onError: (error: any) =>
      toast.error(error?.response?.data?.error || 'Envoi impossible'),
  })
  const review = useMutation({
    mutationFn: ({ id, approved, note }: any) => apiService.reviewExpense(id, approved, note),
    onSuccess: () => { invalidate(); toast.success('Note traitée') },
    onError: (error: any) =>
      toast.error(error?.response?.data?.error || 'Action impossible'),
  })
  const remove = useMutation({
    mutationFn: (id: number) => apiService.deleteExpense(id),
    onSuccess: invalidate,
  })
  const reimburse = useMutation({
    mutationFn: (reference: string) => apiService.reimburseExpenses(selected, reference),
    onSuccess: (data: any) => { invalidate(); toast.success(`${data.reimbursed} note(s) remboursée(s)`) },
    onError: (error: any) =>
      toast.error(error?.response?.data?.error || 'Remboursement impossible'),
  })

  const reject = (id: number) => {
    const note = window.prompt('Motif du refus (obligatoire) :')
    if (note) review.mutate({ id, approved: false, note })
  }

  const payOut = () => {
    if (!selected.length) return
    const reference = window.prompt('Référence de paiement (virement, caisse…) :') ?? ''
    reimburse.mutate(reference)
  }

  const counts = summary?.by_status ?? {}

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-gray-900 dark:text-white">
            <Receipt className="h-6 w-6 text-brand-600" />
            Notes de frais
          </h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Carburant, péages, repas — ce qui manque à la marge d'un chantier quand on l'oublie.
          </p>
        </div>
        <Button onClick={() => setShowForm(true)}>
          <Plus className="mr-1.5 h-4 w-4" /> Nouvelle note
        </Button>
      </div>

      <div className="flex flex-wrap gap-2">
        {TABS.map((item) => (
          <button
            key={item.key} onClick={() => { setTab(item.key); setSelected([]) }}
            className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
              tab === item.key
                ? 'bg-brand-600 text-white'
                : 'bg-white text-gray-600 hover:bg-gray-50 dark:bg-gray-800 dark:text-gray-300 dark:hover:bg-gray-700'
            }`}
          >
            {item.label}
            {counts[item.key]?.count ? (
              <span className="ml-1.5 text-xs opacity-80">{counts[item.key].count}</span>
            ) : null}
          </button>
        ))}
      </div>

      {tab === 'approved' && canReview && selected.length > 0 && (
        <div className="flex items-center justify-between rounded-lg border border-brand-200 bg-brand-50 px-4 py-3 dark:border-brand-500/30 dark:bg-brand-500/10">
          <span className="text-sm text-brand-800 dark:text-brand-200">
            {selected.length} note(s) sélectionnée(s)
          </span>
          <Button onClick={payOut} disabled={reimburse.isPending}>
            <Banknote className="mr-1.5 h-4 w-4" /> Marquer remboursées
          </Button>
        </div>
      )}

      <div className="card">
        <div className="card-content p-0">
          {isLoading ? (
            <div className="flex justify-center py-10"><LoadingSpinner /></div>
          ) : expenses.length === 0 ? (
            <p className="px-6 py-12 text-center text-sm text-gray-500">
              Rien dans cet onglet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="border-b border-gray-200 text-left text-xs uppercase tracking-wide text-gray-500 dark:border-gray-700">
                  <tr>
                    {tab === 'approved' && canReview && <th className="w-10 px-4 py-3" />}
                    <th className="px-4 py-3 font-medium">Date</th>
                    <th className="px-4 py-3 font-medium">Qui</th>
                    <th className="px-4 py-3 font-medium">Catégorie</th>
                    <th className="px-4 py-3 font-medium">Projet</th>
                    <th className="px-4 py-3 font-medium text-right">Montant</th>
                    <th className="px-4 py-3 font-medium">Statut</th>
                    <th className="px-4 py-3" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {expenses.map((expense: any) => (
                    <tr key={expense.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/40">
                      {tab === 'approved' && canReview && (
                        <td className="px-4 py-3">
                          <input
                            type="checkbox"
                            checked={selected.includes(expense.id)}
                            onChange={(e) => setSelected(
                              e.target.checked
                                ? [...selected, expense.id]
                                : selected.filter((id) => id !== expense.id),
                            )}
                          />
                        </td>
                      )}
                      <td className="px-4 py-3 text-gray-600 dark:text-gray-300">{formatDate(expense.date)}</td>
                      <td className="px-4 py-3 text-gray-600 dark:text-gray-300">{expense.user_name}</td>
                      <td className="px-4 py-3">
                        <span className="text-gray-900 dark:text-gray-100">{expense.category_name}</span>
                        {expense.merchant && (
                          <p className="text-xs text-gray-400">{expense.merchant}</p>
                        )}
                      </td>
                      <td className="px-4 py-3 text-gray-600 dark:text-gray-300">
                        {expense.project_name || <span className="text-gray-400">—</span>}
                      </td>
                      <td className="px-4 py-3 text-right font-medium tabular-nums">
                        {formatDT(expense.amount_ttc)}
                      </td>
                      <td className="px-4 py-3">
                        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLES[expense.status]}`}>
                          {STATUS_LABELS[expense.status]}
                        </span>
                        {expense.review_note && (
                          <p className="mt-0.5 max-w-[14rem] truncate text-xs text-gray-400"
                             title={expense.review_note}>
                            {expense.review_note}
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          {expense.receipt && (
                            <a href={expense.receipt} target="_blank" rel="noreferrer"
                               className="text-gray-400 hover:text-brand-600" title="Justificatif">
                              <Paperclip className="h-4 w-4" />
                            </a>
                          )}
                          {expense.status === 'draft' && (
                            <>
                              <button onClick={() => submit.mutate(expense.id)}
                                      className="text-gray-400 hover:text-brand-600" title="Envoyer">
                                <Send className="h-4 w-4" />
                              </button>
                              <button onClick={() => remove.mutate(expense.id)}
                                      className="text-gray-400 hover:text-red-500" title="Supprimer">
                                <Trash2 className="h-4 w-4" />
                              </button>
                            </>
                          )}
                          {expense.status === 'submitted' && canReview && (
                            <>
                              <button
                                onClick={() => review.mutate({ id: expense.id, approved: true })}
                                className="text-gray-400 hover:text-emerald-600" title="Valider"
                              >
                                <Check className="h-4 w-4" />
                              </button>
                              <button onClick={() => reject(expense.id)}
                                      className="text-gray-400 hover:text-red-500" title="Refuser">
                                <X className="h-4 w-4" />
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {showForm && (
        <ExpenseForm onClose={() => setShowForm(false)} onSaved={invalidate} />
      )}
    </div>
  )
}

export default ExpensesPage
