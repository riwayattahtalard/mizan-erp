import React, { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Camera, Loader2, Sparkles, X } from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'

/**
 * Saisie d'une note de frais, pilotée par le justificatif.
 *
 * Le geste attendu est : photographier le ticket, vérifier, envoyer. La lecture
 * automatique **pré-remplit** — elle ne valide jamais à la place de
 * l'utilisateur, et affiche toujours d'où vient sa proposition. Un montant
 * deviné qui part en comptabilité sans relecture coûte plus cher que la saisie
 * manuelle qu'il prétendait éviter.
 */
type Props = {
  projectId?: number | null
  onClose: () => void
  onSaved: () => void
}

const ExpenseForm: React.FC<Props> = ({ projectId, onClose, onSaved }) => {
  const fileInput = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [suggestion, setSuggestion] = useState<any>(null)
  const [form, setForm] = useState<any>({
    category: '', date: new Date().toISOString().slice(0, 10),
    amount_ttc: '', distance_km: '', merchant: '', description: '',
    payment_method: 'personal', is_billable: true,
  })

  const { data: categoriesData } = useQuery({
    queryKey: ['expense-categories'],
    queryFn: () => apiService.getExpenseCategories(),
  })
  const categories = categoriesData?.results ?? categoriesData ?? []
  const category = categories.find((c: any) => String(c.id) === String(form.category))

  useEffect(() => {
    if (!form.category && categories.length) {
      setForm((current: any) => ({ ...current, category: categories[0].id }))
    }
  }, [categories, form.category])

  const analyse = useMutation({
    mutationFn: (picked: File) => apiService.analyseReceipt(picked),
    onSuccess: (result: any) => {
      const parsed = result?.ocr?.parsed ?? {}
      const proposal = result?.suggestion ?? {}
      setSuggestion({ ...proposal, method: result?.ocr?.method })

      setForm((current: any) => ({
        ...current,
        // On ne remplace jamais ce que l'utilisateur a déjà tapé.
        amount_ttc: current.amount_ttc || (parsed.amount_ttc ?? ''),
        date: parsed.date || current.date,
        merchant: current.merchant || (parsed.merchant ?? ''),
        category: proposal.category ?? current.category,
      }))

      if (!proposal.category && !parsed.amount_ttc) {
        toast('Justificatif illisible — saisie manuelle.', { icon: '📄' })
      }
    },
    onError: () => toast.error('Lecture du justificatif impossible'),
  })

  const save = useMutation({
    mutationFn: async (andSubmit: boolean) => {
      const payload = new FormData()
      payload.append('category', String(form.category))
      payload.append('date', form.date)
      payload.append('payment_method', form.payment_method)
      payload.append('is_billable', String(form.is_billable))
      if (projectId) payload.append('project', String(projectId))
      if (form.merchant) payload.append('merchant', form.merchant)
      if (form.description) payload.append('description', form.description)
      if (category?.is_mileage) payload.append('distance_km', form.distance_km || '0')
      else payload.append('amount_ttc', form.amount_ttc || '0')
      if (file) payload.append('receipt', file)

      const created = await apiService.createExpense(payload)
      if (andSubmit) await apiService.submitExpense(created.id)
      return created
    },
    onSuccess: () => { onSaved(); onClose() },
    onError: (error: any) => {
      const data = error?.response?.data
      const message = data?.error
        || (typeof data === 'object' ? Object.values(data)[0] : null)
        || 'Enregistrement impossible'
      toast.error(String(message))
    },
  })

  const pick = (event: React.ChangeEvent<HTMLInputElement>) => {
    const picked = event.target.files?.[0]
    if (!picked) return
    setFile(picked)
    analyse.mutate(picked)
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-lg bg-white shadow-xl dark:bg-gray-800">
        <div className="flex items-center justify-between border-b border-gray-200 px-5 py-3 dark:border-gray-700">
          <h2 className="font-semibold text-gray-900 dark:text-white">Nouvelle note de frais</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-4 px-5 py-4">
          <div>
            <input
              ref={fileInput} type="file" accept="image/*,application/pdf"
              capture="environment" onChange={pick} className="hidden"
            />
            <button
              type="button" onClick={() => fileInput.current?.click()}
              className="flex w-full items-center justify-center gap-2 rounded-lg border-2 border-dashed border-gray-300 py-6 text-sm text-gray-500 hover:border-brand-400 hover:text-brand-600 dark:border-gray-600"
            >
              {analyse.isPending ? (
                <><Loader2 className="h-5 w-5 animate-spin" /> Lecture du justificatif…</>
              ) : file ? (
                <><Camera className="h-5 w-5" /> {file.name}</>
              ) : (
                <><Camera className="h-5 w-5" /> Photographier le justificatif</>
              )}
            </button>
          </div>

          {suggestion?.category_name && (
            <div className="flex items-start gap-2 rounded-md bg-violet-50 px-3 py-2 text-xs text-violet-800 dark:bg-violet-500/10 dark:text-violet-300">
              <Sparkles className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
              <span>
                Catégorie proposée : <strong>{suggestion.category_name}</strong>
                {suggestion.confidence
                  ? ` — confiance ${Math.round(suggestion.confidence * 100)} %` : ''}
                {suggestion.method === 'model' && ' (proposée par l\'IA)'}
                . Vérifiez avant d'envoyer.
              </span>
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-sm font-medium">Catégorie</label>
              <select
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              >
                {categories.map((option: any) => (
                  <option key={option.id} value={option.id}>{option.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">Date</label>
              <input
                type="date" value={form.date}
                onChange={(e) => setForm({ ...form, date: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              />
            </div>
          </div>

          {category?.is_mileage ? (
            <div>
              <label className="mb-1 block text-sm font-medium">Distance (km)</label>
              <input
                type="number" step="0.1" value={form.distance_km}
                onChange={(e) => setForm({ ...form, distance_km: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              />
              <p className="mt-1 text-xs text-gray-500">
                Barème : {category.mileage_rate} DT/km — le montant se calcule tout seul.
              </p>
            </div>
          ) : (
            <div>
              <label className="mb-1 block text-sm font-medium">Montant TTC</label>
              <input
                type="number" step="0.001" value={form.amount_ttc}
                onChange={(e) => setForm({ ...form, amount_ttc: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              />
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-sm font-medium">Commerçant</label>
              <input
                value={form.merchant}
                onChange={(e) => setForm({ ...form, merchant: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              />
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">Réglé par</label>
              <select
                value={form.payment_method}
                onChange={(e) => setForm({ ...form, payment_method: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
              >
                <option value="personal">Avance personnelle</option>
                <option value="company_card">Carte de l'entreprise</option>
                <option value="cash">Caisse</option>
              </select>
            </div>
          </div>

          <div>
            <label className="mb-1 block text-sm font-medium">Objet</label>
            <input
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              placeholder="Déplacement chantier Sfax"
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-900"
            />
          </div>

          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox" checked={form.is_billable}
              onChange={(e) => setForm({ ...form, is_billable: e.target.checked })}
            />
            Refacturable au client
          </label>

          {category?.requires_receipt && !category?.is_mileage && !file && (
            <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              Cette catégorie exige un justificatif : sans lui, la note pourra être
              enregistrée en brouillon mais pas envoyée à validation.
            </p>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" onClick={onClose}>Annuler</Button>
            <Button variant="outline" onClick={() => save.mutate(false)} disabled={save.isPending}>
              Brouillon
            </Button>
            <Button onClick={() => save.mutate(true)} disabled={save.isPending}>
              {save.isPending ? 'Envoi…' : 'Envoyer à validation'}
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}

export default ExpenseForm
