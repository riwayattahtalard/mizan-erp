import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Plus, Tags, Trash2 } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

/**
 * Grilles tarifaires : à quel prix ce client achète cet article.
 *
 * L'écran assume que le prix se lit toujours dans un ordre unique — le plus
 * spécifique gagne — et l'affiche en clair sous chaque grille. Une politique
 * tarifaire qu'on ne sait pas expliquer au client produit des remises qu'on ne
 * sait ni défendre ni corriger.
 */

type Mode = 'fixed' | 'discount' | 'margin'

interface Regle {
  id?: number
  article: number | null
  article_name?: string
  category: number | null
  category_name?: string
  min_quantity: string
  mode: Mode
  value: string
}

interface Grille {
  id: number
  name: string
  is_active: boolean
  categories: number[]
  contacts: number[]
  valid_from: string | null
  valid_to: string | null
  priority: number
  min_margin_percent: string | null
  rules: Regle[]
  rule_count: number
}

const MODES: { value: Mode; label: string; unite: string }[] = [
  { value: 'fixed', label: 'Prix fixe', unite: 'DT' },
  { value: 'discount', label: 'Remise sur catalogue', unite: '%' },
  { value: 'margin', label: "Marge sur le coût d'achat", unite: '%' },
]

const regleVierge = (): Regle => ({
  article: null, category: null, min_quantity: '0', mode: 'discount', value: '10',
})

const EditeurGrille: React.FC<{
  articles: any[]
  categoriesArticles: any[]
  segments: any[]
  initial?: Grille
  onCancel: () => void
  onSave: (data: any) => void
  enCours: boolean
}> = ({ articles, categoriesArticles, segments, initial, onCancel, onSave, enCours }) => {
  const [nom, setNom] = useState(initial?.name || '')
  const [priorite, setPriorite] = useState(String(initial?.priority ?? 0))
  const [debut, setDebut] = useState(initial?.valid_from || '')
  const [fin, setFin] = useState(initial?.valid_to || '')
  const [marge, setMarge] = useState(initial?.min_margin_percent || '')
  const [segmentsChoisis, setSegments] = useState<number[]>(initial?.categories || [])
  const [regles, setRegles] = useState<Regle[]>(initial?.rules?.length
    ? initial.rules : [regleVierge()])

  const majRegle = (index: number, patch: Partial<Regle>) =>
    setRegles((l) => l.map((r, i) => (i === index ? { ...r, ...patch } : r)))

  const soumettre = () => onSave({
    name: nom.trim(),
    priority: Number(priorite) || 0,
    valid_from: debut || null,
    valid_to: fin || null,
    min_margin_percent: marge === '' ? null : marge,
    categories: segmentsChoisis,
    rules: regles.map((r) => ({
      article: r.article || null,
      category: r.article ? null : r.category || null,
      min_quantity: r.min_quantity || '0',
      mode: r.mode,
      value: r.value || '0',
    })),
  })

  return (
    <div className="card">
      <div className="card-content space-y-5">
        <h3 className="font-semibold text-gray-900 dark:text-white">
          {initial ? 'Modifier la grille' : 'Nouvelle grille'}
        </h3>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Libellé</span>
            <input className="input mt-1" placeholder="Tarif revendeurs"
                   value={nom} onChange={(e) => setNom(e.target.value)} />
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Priorité</span>
            <input className="input mt-1" type="number"
                   value={priorite} onChange={(e) => setPriorite(e.target.value)} />
            <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">
              La plus haute l'emporte si deux grilles visent le même client.
            </span>
          </label>
        </div>

        <label className="block">
          <span className="text-sm text-gray-600 dark:text-gray-300">
            Pour quels clients
          </span>
          <select
            multiple className="input mt-1 h-24" value={segmentsChoisis.map(String)}
            onChange={(e) => setSegments(
              Array.from(e.target.selectedOptions).map((o) => Number(o.value)))}
          >
            {segments.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">
            Aucun segment sélectionné = la grille s'applique à tous les clients.
          </span>
        </label>

        <div className="grid gap-3 sm:grid-cols-3">
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">À partir du</span>
            <input className="input mt-1" type="date"
                   value={debut} onChange={(e) => setDebut(e.target.value)} />
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Jusqu'au</span>
            <input className="input mt-1" type="date"
                   value={fin} onChange={(e) => setFin(e.target.value)} />
          </label>
          <label className="block">
            <span className="text-sm text-gray-600 dark:text-gray-300">Marge minimale (%)</span>
            <input className="input mt-1" type="number" step="0.01" placeholder="Aucune"
                   value={marge} onChange={(e) => setMarge(e.target.value)} />
            <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">
              Un prix sous le coût majoré est relevé, jamais accepté.
            </span>
          </label>
        </div>

        <div className="space-y-2">
          <span className="text-sm font-medium text-gray-700 dark:text-gray-200">Règles</span>
          {regles.map((regle, index) => {
            const mode = MODES.find((m) => m.value === regle.mode)
            return (
              <div key={index}
                   className="flex flex-wrap items-end gap-2 rounded-lg border border-mist-200 dark:border-ink-700 p-3">
                <label className="block flex-1 min-w-[160px]">
                  <span className="text-xs text-gray-500 dark:text-gray-400">Sur quoi</span>
                  <select
                    className="input mt-1"
                    value={regle.article ? `a:${regle.article}`
                      : regle.category ? `c:${regle.category}` : 'all'}
                    onChange={(e) => {
                      const [type, id] = e.target.value.split(':')
                      majRegle(index, {
                        article: type === 'a' ? Number(id) : null,
                        category: type === 'c' ? Number(id) : null,
                      })
                    }}
                  >
                    <option value="all">Tout le catalogue</option>
                    <optgroup label="Catégorie d'articles">
                      {categoriesArticles.map((c: any) => (
                        <option key={c.id} value={`c:${c.id}`}>{c.name}</option>
                      ))}
                    </optgroup>
                    <optgroup label="Article précis">
                      {articles.map((a: any) => (
                        <option key={a.id} value={`a:${a.id}`}>{a.name}</option>
                      ))}
                    </optgroup>
                  </select>
                </label>
                <label className="block w-28">
                  <span className="text-xs text-gray-500 dark:text-gray-400">Dès la qté</span>
                  <input className="input mt-1" type="number" step="0.001"
                         value={regle.min_quantity}
                         onChange={(e) => majRegle(index, { min_quantity: e.target.value })} />
                </label>
                <label className="block flex-1 min-w-[170px]">
                  <span className="text-xs text-gray-500 dark:text-gray-400">Mode</span>
                  <select className="input mt-1" value={regle.mode}
                          onChange={(e) => majRegle(index, { mode: e.target.value as Mode })}>
                    {MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
                  </select>
                </label>
                <label className="block w-28">
                  <span className="text-xs text-gray-500 dark:text-gray-400">
                    Valeur ({mode?.unite})
                  </span>
                  <input className="input mt-1" type="number" step="0.001"
                         value={regle.value}
                         onChange={(e) => majRegle(index, { value: e.target.value })} />
                </label>
                {regles.length > 1 && (
                  <Button variant="ghost" size="sm"
                          aria-label={`Retirer la règle ${index + 1}`}
                          onClick={() => setRegles((l) => l.filter((_, i) => i !== index))}>
                    <Trash2 className="h-4 w-4" />
                  </Button>
                )}
              </div>
            )
          })}
          <Button variant="outline" size="sm"
                  onClick={() => setRegles((l) => [...l, regleVierge()])}>
            <Plus className="h-4 w-4 mr-1" /> Ajouter une règle
          </Button>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Le plus précis l'emporte : un article nommé bat sa catégorie, qui bat
            « tout le catalogue ». À égalité, la tranche de quantité la plus haute gagne.
          </p>
        </div>

        <div className="flex gap-2">
          <Button onClick={soumettre} loading={enCours} disabled={!nom.trim()}>
            Enregistrer
          </Button>
          <Button variant="outline" onClick={onCancel}>Annuler</Button>
        </div>
      </div>
    </div>
  )
}

const PriceListsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [edition, setEdition] = useState<Grille | 'nouveau' | null>(null)

  const actif = Boolean(currentCompany)

  const grillesQuery = useQuery<Grille[]>({
    queryKey: ['price-lists', currentCompany?.id],
    queryFn: () => apiService.getPriceLists(),
    enabled: actif,
  })
  const articlesQuery = useQuery({
    queryKey: ['articles-for-pricing', currentCompany?.id],
    queryFn: () => apiService.getArticles({ page_size: 500 }),
    enabled: actif,
  })
  const categoriesQuery = useQuery({
    queryKey: ['article-categories-for-pricing', currentCompany?.id],
    queryFn: () => apiService.getCategories(),
    enabled: actif,
  })
  const segmentsQuery = useQuery({
    queryKey: ['contact-categories-for-pricing', currentCompany?.id],
    queryFn: () => apiService.getContactCategories(),
    enabled: actif,
  })

  const liste = (data: any) => (Array.isArray(data) ? data : data?.results ?? [])

  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const enregistrer = useMutation({
    mutationFn: (data: any) => edition && edition !== 'nouveau'
      ? apiService.updatePriceList(edition.id, data)
      : apiService.createPriceList(data),
    onSuccess: () => {
      toast.success('Grille enregistrée.')
      setEdition(null)
      queryClient.invalidateQueries({ queryKey: ['price-lists'] })
    },
    onError: echec,
  })

  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deletePriceList(id),
    onSuccess: () => {
      toast.success('Grille supprimée.')
      queryClient.invalidateQueries({ queryKey: ['price-lists'] })
    },
    onError: echec,
  })

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour gérer ses tarifs.
      </div>
    )
  }

  const grilles = grillesQuery.data || []

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Grilles tarifaires</h1>
        <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
          Le prix d'un article peut dépendre du client, du volume et de la période.
          Les devis et factures appliquent la grille automatiquement — et le prix
          retenu reste figé sur le document, même si la grille change ensuite.
        </p>
      </div>

      {edition ? (
        <EditeurGrille
          articles={liste(articlesQuery.data)}
          categoriesArticles={liste(categoriesQuery.data)}
          segments={liste(segmentsQuery.data)}
          initial={edition === 'nouveau' ? undefined : edition}
          onCancel={() => setEdition(null)}
          onSave={(data) => enregistrer.mutate(data)}
          enCours={enregistrer.isPending}
        />
      ) : (
        <Button onClick={() => setEdition('nouveau')}>
          <Plus className="h-4 w-4 mr-1" /> Nouvelle grille
        </Button>
      )}

      {grillesQuery.isLoading ? <LoadingSpinner /> : grilles.length === 0 && !edition ? (
        <div className="card">
          <div className="card-content text-center py-12">
            <Tags className="h-10 w-10 mx-auto text-gray-400 mb-3" />
            <h3 className="font-medium text-gray-900 dark:text-white">Aucune grille</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
              Tant qu'aucune grille n'existe, c'est le prix de vente de l'article
              qui s'applique à tout le monde. Créez-en une le jour où un segment
              de clients n'achète pas au même prix que les autres.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {grilles.map((grille) => (
            <div key={grille.id} className="card">
              <div className="card-content flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="font-semibold text-gray-900 dark:text-white">
                    {grille.name}
                    {!grille.is_active && (
                      <span className="ml-2 text-xs font-normal text-gray-500">inactive</span>
                    )}
                  </h3>
                  <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                    {grille.categories.length > 0
                      ? `${grille.categories.length} segment${grille.categories.length > 1 ? 's' : ''} de clients`
                      : 'Tous les clients'}
                    {` · ${grille.rule_count} règle${grille.rule_count > 1 ? 's' : ''}`}
                    {` · priorité ${grille.priority}`}
                    {(grille.valid_from || grille.valid_to)
                      && ` · du ${grille.valid_from || '…'} au ${grille.valid_to || '…'}`}
                    {grille.min_margin_percent
                      && ` · marge minimale ${grille.min_margin_percent} %`}
                  </p>
                </div>
                <div className="flex gap-2 shrink-0">
                  <Button variant="outline" size="sm" onClick={() => setEdition(grille)}>
                    Modifier
                  </Button>
                  <Button
                    variant="ghost" size="sm"
                    aria-label={`Supprimer la grille ${grille.name}`}
                    onClick={() => {
                      if (window.confirm(
                        `Supprimer « ${grille.name} » ?\n\n`
                        + 'Les documents déjà émis gardent leurs prix : seuls les '
                        + 'nouveaux devis et factures repasseront au prix catalogue.')) {
                        supprimer.mutate(grille.id)
                      }
                    }}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default PriceListsPage
