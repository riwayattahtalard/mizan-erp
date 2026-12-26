import React, { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { Eye, EyeOff, Plus, SlidersHorizontal, Trash2 } from 'lucide-react'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import type { CustomFieldDef } from '../../components/customfields/CustomFieldInputs'

/**
 * Paramétrage des champs propres à la société.
 *
 * C'est l'écran qui décide si un nouveau secteur coûte un développement ou
 * trois clics : un cabinet ajoute « N° de dossier » sur la fiche client, un
 * syndic « N° de lot » sur le site, une école « Classe » sur l'élève — sans
 * migration, sans déploiement.
 *
 * Ce qu'il ne fait volontairement pas : ni calcul, ni contrainte d'unicité, ni
 * effet sur la comptabilité. Un besoin qui réclame ça n'est pas du
 * paramétrage, c'est un vrai champ à écrire dans le modèle.
 */

interface Cible {
  key: string
  label: string
  module: string
  field_count: number
}

const TYPES: { value: CustomFieldDef['field_type']; label: string; aListe: boolean }[] = [
  { value: 'text', label: 'Texte court', aListe: false },
  { value: 'textarea', label: 'Texte long', aListe: false },
  { value: 'number', label: 'Nombre', aListe: false },
  { value: 'date', label: 'Date', aListe: false },
  { value: 'boolean', label: 'Oui / Non', aListe: false },
  { value: 'choice', label: 'Liste de choix', aListe: true },
  { value: 'multichoice', label: 'Choix multiples', aListe: true },
]

// La clé est l'identifiant technique des valeurs déjà écrites : on la dérive du
// libellé à la création, puis elle ne bouge plus (le serveur refuse de la
// changer, sinon toutes les valeurs saisies deviendraient orphelines).
const cleDepuisLibelle = (libelle: string) =>
  libelle
    .normalize('NFD').replace(/[̀-ͯ]/g, '')
    .toLowerCase().replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '').slice(0, 40) || 'champ'

const formulaireVierge = {
  label: '', field_type: 'text' as CustomFieldDef['field_type'],
  choices: '', help_text: '', is_required: false, show_in_list: false,
}

const CustomFieldsPage: React.FC = () => {
  const queryClient = useQueryClient()
  const currentCompany = useAppSelector((s) => s.company.currentCompany)
  const [cible, setCible] = useState<string>('')
  const [form, setForm] = useState(formulaireVierge)
  const [ouvert, setOuvert] = useState(false)

  const ciblesQuery = useQuery<Cible[]>({
    queryKey: ['custom-field-targets', currentCompany?.id],
    queryFn: () => apiService.getCustomFieldTargets(),
    enabled: Boolean(currentCompany),
  })

  const cibles = useMemo(() => ciblesQuery.data || [], [ciblesQuery.data])
  const cibleActive = cible || cibles[0]?.key || ''

  const champsQuery = useQuery<CustomFieldDef[]>({
    queryKey: ['custom-fields', cibleActive],
    queryFn: () => apiService.getCustomFields(cibleActive),
    enabled: Boolean(currentCompany && cibleActive),
  })

  const rafraichir = () => {
    queryClient.invalidateQueries({ queryKey: ['custom-fields'] })
    queryClient.invalidateQueries({ queryKey: ['custom-field-targets'] })
  }

  const echec = (e: any) => {
    const data = e?.response?.data
    const premier = data && typeof data === 'object' ? Object.values(data)[0] : null
    toast.error(String(Array.isArray(premier) ? premier[0] : premier || 'Opération refusée.'))
  }

  const creer = useMutation({
    mutationFn: () => {
      const type = TYPES.find((t) => t.value === form.field_type)
      return apiService.createCustomField({
        target: cibleActive,
        key: cleDepuisLibelle(form.label),
        label: form.label.trim(),
        field_type: form.field_type,
        choices: type?.aListe
          ? form.choices.split(',').map((c) => c.trim()).filter(Boolean)
          : [],
        help_text: form.help_text.trim(),
        is_required: form.is_required,
        show_in_list: form.show_in_list,
        position: (champsQuery.data || []).length,
      })
    },
    onSuccess: () => {
      toast.success('Champ ajouté.')
      setForm(formulaireVierge)
      setOuvert(false)
      rafraichir()
    },
    onError: echec,
  })

  const basculer = useMutation({
    mutationFn: ({ id, actif }: { id: number; actif: boolean }) =>
      // Un champ obligatoire ne peut pas être désactivé côté serveur : on lève
      // d'abord l'obligation pour que le geste aboutisse au lieu d'un 400.
      apiService.updateCustomField(id, actif
        ? { is_active: true }
        : { is_active: false, is_required: false }),
    onSuccess: () => rafraichir(),
    onError: echec,
  })

  const supprimer = useMutation({
    mutationFn: (id: number) => apiService.deleteCustomField(id),
    onSuccess: () => { toast.success('Champ supprimé.'); rafraichir() },
    onError: echec,
  })

  if (!currentCompany) {
    return (
      <div className="text-center py-16 text-gray-500 dark:text-gray-400">
        Sélectionnez une société pour paramétrer ses champs.
      </div>
    )
  }

  const typeCourant = TYPES.find((t) => t.value === form.field_type)
  const champs = champsQuery.data || []

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Champs personnalisés</h1>
        <p className="text-gray-500 dark:text-gray-400 max-w-2xl">
          Ajoutez à vos fiches les informations propres à votre métier. Elles apparaissent
          dans les formulaires, se recherchent et s'exportent comme les autres.
        </p>
      </div>

      {ciblesQuery.isLoading ? <LoadingSpinner /> : (
        <>
          <nav className="flex gap-1 border-b border-gray-200 dark:border-ink-700 overflow-x-auto">
            {cibles.map((c) => (
              <button
                key={c.key}
                onClick={() => { setCible(c.key); setOuvert(false) }}
                className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px whitespace-nowrap ${
                  cibleActive === c.key
                    ? 'border-brand-600 text-brand-700 dark:text-brand-400'
                    : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
                }`}
              >
                {c.label}
                {c.field_count > 0 && (
                  <span className="ml-2 rounded-full bg-gray-100 dark:bg-ink-800 px-2 py-0.5 text-xs">
                    {c.field_count}
                  </span>
                )}
              </button>
            ))}
          </nav>

          {ouvert ? (
            <div className="card">
              <div className="card-content space-y-4">
                <h3 className="font-semibold text-gray-900 dark:text-white">Nouveau champ</h3>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block">
                    <span className="text-sm text-gray-600 dark:text-gray-300">Libellé</span>
                    <input
                      className="input mt-1" placeholder="N° de dossier"
                      value={form.label}
                      onChange={(e) => setForm({ ...form, label: e.target.value })}
                    />
                    {form.label.trim() && (
                      <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                        Clé technique : <code>{cleDepuisLibelle(form.label)}</code> — définitive.
                      </p>
                    )}
                  </label>
                  <label className="block">
                    <span className="text-sm text-gray-600 dark:text-gray-300">Type</span>
                    <select
                      className="input mt-1" value={form.field_type}
                      onChange={(e) => setForm({
                        ...form, field_type: e.target.value as CustomFieldDef['field_type'],
                      })}
                    >
                      {TYPES.map((t) => (
                        <option key={t.value} value={t.value}>{t.label}</option>
                      ))}
                    </select>
                  </label>
                </div>

                {typeCourant?.aListe && (
                  <label className="block">
                    <span className="text-sm text-gray-600 dark:text-gray-300">
                      Options, séparées par des virgules
                    </span>
                    <input
                      className="input mt-1" placeholder="Bureau, Usine, Résidence"
                      value={form.choices}
                      onChange={(e) => setForm({ ...form, choices: e.target.value })}
                    />
                  </label>
                )}

                <label className="block">
                  <span className="text-sm text-gray-600 dark:text-gray-300">
                    Aide affichée sous le champ (facultatif)
                  </span>
                  <input
                    className="input mt-1" value={form.help_text}
                    onChange={(e) => setForm({ ...form, help_text: e.target.value })}
                  />
                </label>

                <div className="flex flex-wrap gap-5">
                  <label className="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
                    <input
                      type="checkbox" className="h-4 w-4 rounded border-gray-300"
                      checked={form.is_required}
                      onChange={(e) => setForm({ ...form, is_required: e.target.checked })}
                    />
                    Obligatoire à la saisie
                  </label>
                  <label className="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
                    <input
                      type="checkbox" className="h-4 w-4 rounded border-gray-300"
                      checked={form.show_in_list}
                      onChange={(e) => setForm({ ...form, show_in_list: e.target.checked })}
                    />
                    Afficher en colonne dans la liste
                  </label>
                </div>

                {form.is_required && (
                  <p className="text-sm rounded-lg bg-amber-50 dark:bg-amber-900/20 text-amber-800 dark:text-amber-300 p-3">
                    Les fiches déjà enregistrées ne seront pas corrigées automatiquement :
                    le champ ne sera exigé qu'à leur prochaine modification complète.
                  </p>
                )}

                <div className="flex gap-2">
                  <Button
                    onClick={() => creer.mutate()}
                    loading={creer.isPending}
                    disabled={!form.label.trim()
                      || (Boolean(typeCourant?.aListe) && !form.choices.trim())}
                  >
                    Ajouter
                  </Button>
                  <Button variant="outline" onClick={() => { setOuvert(false); setForm(formulaireVierge) }}>
                    Annuler
                  </Button>
                </div>
              </div>
            </div>
          ) : (
            <Button onClick={() => setOuvert(true)}>
              <Plus className="h-4 w-4 mr-1" /> Ajouter un champ
            </Button>
          )}

          {champsQuery.isLoading ? <LoadingSpinner /> : champs.length === 0 ? (
            <div className="card">
              <div className="card-content text-center py-12">
                <SlidersHorizontal className="h-10 w-10 mx-auto text-gray-400 mb-3" />
                <h3 className="font-medium text-gray-900 dark:text-white">Aucun champ ajouté</h3>
                <p className="mt-1 text-sm text-gray-500 dark:text-gray-400 max-w-lg mx-auto">
                  Cette fiche n'a que ses champs d'origine. Ajoutez-en un si votre métier
                  suit une information que Mizan ne prévoit pas — un numéro de dossier,
                  une immatriculation, un type de local.
                </p>
              </div>
            </div>
          ) : (
            <div className="card">
              <div className="card-content p-0 divide-y divide-mist-200 dark:divide-ink-700">
                {champs.map((champ) => (
                  <div key={champ.id} className="flex flex-wrap items-center gap-3 p-4">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-gray-900 dark:text-white">
                        {champ.label}
                        {champ.is_required && (
                          <span className="ml-2 text-xs text-amber-700 dark:text-amber-400">
                            obligatoire
                          </span>
                        )}
                        {!champ.is_active && (
                          <span className="ml-2 text-xs text-gray-500">masqué</span>
                        )}
                      </p>
                      <p className="text-sm text-gray-500 dark:text-gray-400">
                        <code>{champ.key}</code>
                        {' · '}
                        {TYPES.find((t) => t.value === champ.field_type)?.label}
                        {champ.choices?.length > 0 && ` · ${champ.choices.join(', ')}`}
                      </p>
                    </div>
                    <div className="flex gap-1 shrink-0">
                      <Button
                        variant="ghost" size="sm"
                        title={champ.is_active
                          ? 'Masquer des formulaires — les valeurs déjà saisies sont conservées'
                          : 'Réafficher dans les formulaires'}
                        onClick={() => basculer.mutate({ id: champ.id, actif: !champ.is_active })}
                      >
                        {champ.is_active
                          ? <Eye className="h-4 w-4" />
                          : <EyeOff className="h-4 w-4" />}
                      </Button>
                      <Button
                        variant="ghost" size="sm"
                        title="Supprimer — les valeurs déjà saisies deviendront illisibles"
                        onClick={() => {
                          if (window.confirm(
                            `Supprimer « ${champ.label} » ?\n\n`
                            + 'Les valeurs déjà saisies resteront en base mais ne seront '
                            + "plus affichées nulle part. Pour les garder lisibles, masquez "
                            + 'le champ au lieu de le supprimer.')) {
                            supprimer.mutate(champ.id)
                          }
                        }}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}

export default CustomFieldsPage
