import React, { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { AlertTriangle, FileSignature, Plus, Trash2, X } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import ContactSelect from '../../components/ui/ContactSelect'
import ArticleSelect from '../../components/ui/ArticleSelect'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

/**
 * Contrats clients.
 *
 * À ne pas confondre avec les conventions de la fiche client : une convention
 * fixe un nombre de passages par mois et alimente la facturation mensuelle ;
 * un contrat est l'engagement commercial — durée, reconduction, préavis — sur
 * lequel s'appuient l'assistance (SLA, charge par contrat), le portail client
 * et les automatisations d'échéance.
 */

export const CONTRACT_STATUSES: Record<string, { label: string; color: string }> = {
  draft: { label: 'Brouillon', color: 'bg-gray-100 text-gray-700 dark:bg-ink-800 dark:text-gray-300' },
  pending_approval: { label: 'À valider', color: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300' },
  active: { label: 'Actif', color: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' },
  suspended: { label: 'Suspendu', color: 'bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-300' },
  expired: { label: 'Expiré', color: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300' },
  terminated: { label: 'Résilié', color: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300' },
  completed: { label: 'Terminé', color: 'bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300' },
}

const TYPES = [
  { value: 'service', label: 'Prestation de service' },
  { value: 'maintenance', label: 'Maintenance' },
  { value: 'cleaning', label: 'Nettoyage' },
  { value: 'supply', label: 'Fourniture' },
  { value: 'consulting', label: 'Conseil' },
  { value: 'subscription', label: 'Abonnement' },
  { value: 'one_time', label: 'Prestation ponctuelle' },
]

const FREQUENCIES = [
  { value: 'monthly', label: 'Mensuelle' },
  { value: 'quarterly', label: 'Trimestrielle' },
  { value: 'semi_annual', label: 'Semestrielle' },
  { value: 'annual', label: 'Annuelle' },
  { value: 'one_time', label: 'En une fois' },
  { value: 'milestone', label: 'Par jalons' },
]

interface Line {
  id?: number
  article: number | null
  article_name?: string
  site: number | null
  quantity: string
  unit_price: string
  discount_percent: string
  description: string
}

const emptyLine = (): Line => ({
  article: null, site: null, quantity: '1', unit_price: '', discount_percent: '0', description: '',
})

const emptyForm = (contact: number | null) => ({
  contact,
  contract_number: '',
  title: '',
  contract_type: 'service',
  status: 'draft',
  start_date: new Date().toISOString().slice(0, 10),
  end_date: '',
  auto_renewal: false,
  renewal_period_months: '12',
  renewal_notice_days: '30',
  payment_frequency: 'monthly',
  payment_terms_days: '30',
  terms_and_conditions: '',
  notes: '',
})

const lineTotal = (l: Line) => {
  const brut = (parseFloat(l.quantity) || 0) * (parseFloat(l.unit_price) || 0)
  return brut * (1 - (parseFloat(l.discount_percent) || 0) / 100)
}

const errorMessage = (e: any) => {
  const data = e?.response?.data
  if (e?.response?.status === 403) return "Vous n'avez pas le droit de gérer les contrats."
  const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
  return String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.')
}

// ---------------------------------------------------------------------------

const ContractEditor: React.FC<{
  contract: any | null
  defaultContact: number | null
  onClose: () => void
}> = ({ contract, defaultContact, onClose }) => {
  const queryClient = useQueryClient()
  const [form, setForm] = useState<any>(() => contract ? {
    ...emptyForm(contract.contact),
    ...Object.fromEntries(Object.keys(emptyForm(null)).map((k) => [k, contract[k] ?? ''])),
    auto_renewal: Boolean(contract.auto_renewal),
  } : emptyForm(defaultContact))
  const [lines, setLines] = useState<Line[]>(() => (contract?.lines || []).map((l: any) => ({
    id: l.id, article: l.article, article_name: l.article_name, site: l.site,
    quantity: String(l.quantity), unit_price: String(l.unit_price),
    discount_percent: String(l.discount_percent), description: l.description || '',
  })))

  // Les sites proposés sur les lignes sont ceux du client.
  const sitesQuery = useQuery<any>({
    queryKey: ['sites', 'contact', form.contact],
    queryFn: () => apiService.getSites({ contact: form.contact }),
    enabled: Boolean(form.contact),
  })
  const sites: any[] = sitesQuery.data?.results || sitesQuery.data || []

  const save = useMutation({
    mutationFn: () => {
      const payload = {
        ...form,
        end_date: form.end_date || null,
        renewal_period_months: Number(form.renewal_period_months) || 12,
        renewal_notice_days: Number(form.renewal_notice_days) || 0,
        payment_terms_days: Number(form.payment_terms_days) || 0,
        lines: lines.filter((l) => l.article).map((l) => ({
          ...(l.id ? { id: l.id } : {}),
          article: l.article, site: l.site, description: l.description,
          quantity: l.quantity || '1', unit_price: l.unit_price || '0',
          discount_percent: l.discount_percent || '0',
        })),
      }
      return contract
        ? apiService.updateContract(contract.id, payload)
        : apiService.createContract(payload)
    },
    onSuccess: () => {
      toast.success(contract ? 'Contrat mis à jour.' : 'Contrat créé.')
      queryClient.invalidateQueries({ queryKey: ['contracts'] })
      onClose()
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  const setLine = (i: number, patch: Partial<Line>) =>
    setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)))
  const total = lines.reduce((s, l) => s + lineTotal(l), 0)
  const field = (name: string, label: string, props: any = {}) => (
    <label className="block">
      <span className="text-sm text-gray-600 dark:text-gray-300">{label}</span>
      <input className="input mt-1" value={form[name] ?? ''}
             onChange={(e) => setForm({ ...form, [name]: e.target.value })} {...props} />
    </label>
  )

  return (
    <div className="card">
      <div className="card-content space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-gray-900 dark:text-white">
            {contract ? `Contrat ${contract.contract_number}` : 'Nouveau contrat'}
          </h3>
          <button type="button" onClick={onClose} aria-label="Fermer"
                  className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <ContactSelect label="Client" required value={form.contact}
                         onChange={(id) => setForm({ ...form, contact: id })} />
          {field('title', 'Objet', { placeholder: 'Entretien des bureaux' })}
          {field('contract_number', 'Référence', { placeholder: 'Attribuée automatiquement' })}
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Type</span>
            <select className="input mt-1" value={form.contract_type}
                    onChange={(e) => setForm({ ...form, contract_type: e.target.value })}>
              {TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Statut</span>
            <select className="input mt-1" value={form.status}
                    onChange={(e) => setForm({ ...form, status: e.target.value })}>
              {Object.entries(CONTRACT_STATUSES).map(([k, v]) =>
                <option key={k} value={k}>{v.label}</option>)}
            </select>
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Facturation</span>
            <select className="input mt-1" value={form.payment_frequency}
                    onChange={(e) => setForm({ ...form, payment_frequency: e.target.value })}>
              {FREQUENCIES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
          </label>
          {field('start_date', 'Début', { type: 'date' })}
          {field('end_date', 'Fin', { type: 'date' })}
          {field('payment_terms_days', 'Délai de paiement (jours)', { type: 'number', min: 0 })}
        </div>

        <div className="flex flex-wrap items-end gap-4">
          <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
            <input type="checkbox" checked={form.auto_renewal}
                   onChange={(e) => setForm({ ...form, auto_renewal: e.target.checked })} />
            Reconduction tacite
          </label>
          {form.auto_renewal && (
            <>
              <div className="w-40">{field('renewal_period_months', 'Durée (mois)', { type: 'number', min: 1 })}</div>
              <div className="w-40">{field('renewal_notice_days', 'Préavis (jours)', { type: 'number', min: 0 })}</div>
            </>
          )}
        </div>

        <div className="space-y-2">
          <h4 className="text-sm font-medium text-gray-900 dark:text-white">Prestations</h4>
          {lines.map((l, i) => (
            <div key={l.id ?? `n${i}`} className="grid items-end gap-2 sm:grid-cols-12">
              <div className="sm:col-span-4">
                <ArticleSelect value={l.article} placeholder={l.article_name || 'Article'}
                               onChange={(a) => setLine(i, {
                                 article: a?.id ?? null, article_name: a?.name,
                                 unit_price: l.unit_price || String(a?.sale_price ?? ''),
                               })} />
              </div>
              <select className="input sm:col-span-3" value={l.site ?? ''}
                      onChange={(e) => setLine(i, { site: e.target.value ? Number(e.target.value) : null })}>
                <option value="">Tous les sites</option>
                {sites.map((s) => <option key={s.id} value={s.id}>{s.designation}</option>)}
              </select>
              <input className="input sm:col-span-1" type="number" step="0.001" aria-label="Quantité"
                     value={l.quantity} onChange={(e) => setLine(i, { quantity: e.target.value })} />
              <input className="input sm:col-span-2" type="number" step="0.001" aria-label="Prix unitaire"
                     placeholder="Prix HT" value={l.unit_price}
                     onChange={(e) => setLine(i, { unit_price: e.target.value })} />
              <input className="input sm:col-span-1" type="number" step="0.01" aria-label="Remise %"
                     value={l.discount_percent}
                     onChange={(e) => setLine(i, { discount_percent: e.target.value })} />
              <button type="button" aria-label="Retirer la ligne"
                      className="text-gray-400 hover:text-red-500 sm:col-span-1 justify-self-center"
                      onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}>
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
          <div className="flex items-center justify-between">
            <Button variant="outline" size="sm" onClick={() => setLines((ls) => [...ls, emptyLine()])}>
              <Plus className="h-4 w-4 mr-1" /> Ajouter une prestation
            </Button>
            {lines.length > 0 && (
              <span className="text-sm text-gray-600 dark:text-gray-300">
                Total HT : <strong className="tabular-nums">{formatDT(total)}</strong>
              </span>
            )}
          </div>
        </div>

        <label className="block">
          <span className="text-sm text-gray-600 dark:text-gray-300">Conditions particulières</span>
          <textarea className="input mt-1" rows={3} value={form.terms_and_conditions}
                    onChange={(e) => setForm({ ...form, terms_and_conditions: e.target.value })} />
        </label>

        <div className="flex gap-2">
          <Button loading={save.isPending} disabled={!form.contact || !form.title.trim() || !form.start_date}
                  onClick={() => save.mutate()}>Enregistrer</Button>
          <Button variant="outline" onClick={onClose}>Annuler</Button>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------

const ContractsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [params, setParams] = useSearchParams()
  const contactFilter = params.get('contact') ? Number(params.get('contact')) : null
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [editing, setEditing] = useState<any | 'new' | null>(params.get('new') ? 'new' : null)

  useEffect(() => {
    if (params.get('new')) {
      params.delete('new')
      setParams(params, { replace: true })
    }
  }, [params, setParams])

  const contractsQuery = useQuery<any>({
    queryKey: ['contracts', currentCompany?.id, contactFilter, status, search],
    queryFn: () => apiService.getContracts({
      page_size: 200,
      ...(contactFilter ? { contact: contactFilter } : {}),
      ...(status ? { status } : {}),
      ...(search ? { search } : {}),
    }),
    enabled: Boolean(currentCompany),
  })
  const contracts: any[] = contractsQuery.data?.results || contractsQuery.data || []

  const remove = useMutation({
    mutationFn: (id: number) => apiService.deleteContract(id),
    onSuccess: () => { toast.success('Contrat supprimé.'); queryClient.invalidateQueries({ queryKey: ['contracts'] }) },
    onError: (e) => toast.error(errorMessage(e)),
  })

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour consulter ses contrats.
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Contrats</h1>
          <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
            Les engagements clients : durée, reconduction, préavis. Les quotas de passages
            mensuels restent dans les conventions de la fiche client.
          </p>
        </div>
        <Button onClick={() => setEditing('new')}>
          <Plus className="h-4 w-4 mr-1" /> Nouveau contrat
        </Button>
      </div>

      {editing && (
        <ContractEditor
          key={editing === 'new' ? 'new' : editing.id}
          contract={editing === 'new' ? null : editing}
          defaultContact={contactFilter}
          onClose={() => setEditing(null)} />
      )}

      <div className="flex flex-wrap items-center gap-2">
        <input className="input w-64" placeholder="Rechercher (référence, objet)"
               value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="input w-44" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Tous les statuts</option>
          {Object.entries(CONTRACT_STATUSES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        {contactFilter && (
          <button type="button" className="text-sm text-brand-600 hover:underline"
                  onClick={() => { params.delete('contact'); setParams(params) }}>
            Voir les contrats de tous les clients
          </button>
        )}
      </div>

      {contractsQuery.isLoading ? <LoadingSpinner /> : contractsQuery.isError ? (
        <div className="card"><div className="card-content text-center py-8 text-red-600">
          {errorMessage(contractsQuery.error)}
        </div></div>
      ) : contracts.length === 0 ? (
        <div className="card">
          <div className="card-content text-center py-12">
            <FileSignature className="h-10 w-10 mx-auto text-gray-400 mb-3" />
            <h3 className="font-medium text-gray-900 dark:text-white">Aucun contrat</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
              Un contrat daté permet d'être prévenu avant l'échéance, de suivre la charge
              d'assistance par client et de le montrer au client sur son portail.
            </p>
          </div>
        </div>
      ) : (
        <div className="card overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="text-left text-gray-500 dark:text-gray-400">
              <tr>
                <th className="px-4 py-2 font-medium">Référence</th>
                <th className="px-4 py-2 font-medium">Client</th>
                <th className="px-4 py-2 font-medium">Objet</th>
                <th className="px-4 py-2 font-medium">Période</th>
                <th className="px-4 py-2 font-medium">Statut</th>
                <th className="px-4 py-2 font-medium text-right">Valeur HT</th>
                <th className="px-4 py-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-mist-200 dark:divide-ink-700">
              {contracts.map((c) => {
                const st = CONTRACT_STATUSES[c.status] || CONTRACT_STATUSES.draft
                const bientot = c.status === 'active' && c.days_until_expiry !== null
                  && c.days_until_expiry <= 30
                return (
                  <tr key={c.id} className="hover:bg-mist-50 dark:hover:bg-ink-800 cursor-pointer"
                      onClick={() => setEditing(c)}>
                    <td className="px-4 py-2 font-medium text-gray-900 dark:text-white">{c.contract_number}</td>
                    <td className="px-4 py-2">
                      <Link to={`/contacts/${c.contact}`} className="hover:underline"
                            onClick={(e) => e.stopPropagation()}>{c.contact_name}</Link>
                    </td>
                    <td className="px-4 py-2">{c.title}</td>
                    <td className="px-4 py-2 whitespace-nowrap">
                      {formatDate(c.start_date)} → {c.end_date ? formatDate(c.end_date) : 'sans fin'}
                      {bientot && (
                        <span className="ml-2 inline-flex items-center gap-1 text-xs text-amber-700 dark:text-amber-400">
                          <AlertTriangle className="h-3 w-3" />
                          {c.days_until_expiry < 0 ? 'échu' : `${c.days_until_expiry} j`}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2">
                      <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.color}`}>{st.label}</span>
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">{formatDT(c.total_value)}</td>
                    <td className="px-4 py-2 text-right">
                      <button type="button" aria-label={`Supprimer ${c.contract_number}`}
                              className="text-gray-400 hover:text-red-500"
                              onClick={(e) => {
                                e.stopPropagation()
                                if (window.confirm(`Supprimer le contrat ${c.contract_number} ?`)) remove.mutate(c.id)
                              }}>
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

export default ContractsPage
