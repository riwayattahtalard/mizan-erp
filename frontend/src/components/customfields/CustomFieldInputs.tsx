import React from 'react'
import { useQuery } from '@tanstack/react-query'

import apiService from '../../services/api'

/**
 * Rend les champs qu'une société a ajoutés à une fiche.
 *
 * À poser dans n'importe quel formulaire de fiche extensible. Le composant
 * n'affiche rien tant qu'aucun champ n'est défini — c'est ce qui permet de
 * l'ajouter partout sans alourdir les formulaires des sociétés qui n'en
 * utilisent pas.
 *
 * Les valeurs sont pilotées par le parent (``value`` / ``onChange``) : c'est
 * lui qui possède le formulaire et qui enverra ``custom_data`` à l'API. Le
 * serveur revalide tout de toute façon (apps.customfields.values), donc les
 * contrôles ici ne servent qu'au confort de saisie.
 */

export interface CustomFieldDef {
  id: number
  key: string
  label: string
  field_type: 'text' | 'textarea' | 'number' | 'date' | 'boolean' | 'choice' | 'multichoice'
  choices: string[]
  help_text: string
  is_required: boolean
  is_active: boolean
  show_in_list: boolean
  position: number
}

interface Props {
  target: string
  value: Record<string, any>
  onChange: (value: Record<string, any>) => void
  disabled?: boolean
  /** Titre de la section. Vide = pas d'en-tête (formulaire déjà sectionné). */
  title?: string
  /**
   * Enveloppe le rendu dans une carte. À utiliser plutôt qu'une carte posée par
   * l'appelant : le composant ne rend rien quand aucun champ n'est défini, et
   * une carte extérieure resterait affichée, vide, sur tous les formulaires des
   * sociétés qui n'utilisent pas la fonction.
   */
  card?: boolean
}

/** Définitions actives d'une fiche — mutualisé entre le formulaire et les listes. */
export const useCustomFields = (target: string, enabled = true) =>
  useQuery<CustomFieldDef[]>({
    queryKey: ['custom-fields', target],
    queryFn: () => apiService.getCustomFields(target),
    enabled: enabled && Boolean(target),
    // Les définitions changent rarement : les recharger à chaque ouverture de
    // formulaire ajouterait un aller-retour pour un résultat presque toujours
    // identique.
    staleTime: 5 * 60 * 1000,
  })

const CustomFieldInputs: React.FC<Props> = ({
  target, value, onChange, disabled, title = 'Champs personnalisés', card = false,
}) => {
  const { data } = useCustomFields(target)
  const champs = (data || []).filter((c) => c.is_active)

  if (champs.length === 0) return null

  const maj = (cle: string, valeur: any) => onChange({ ...value, [cle]: valeur })

  const basculeMulti = (cle: string, option: string) => {
    const actuelles: string[] = Array.isArray(value[cle]) ? value[cle] : []
    maj(cle, actuelles.includes(option)
      ? actuelles.filter((o) => o !== option)
      : [...actuelles, option])
  }

  const contenu = (
    <div className="space-y-3">
      {title && (
        <h4 className="text-sm font-medium text-gray-700 dark:text-gray-200 border-t border-mist-200 dark:border-ink-700 pt-4">
          {title}
        </h4>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        {champs.map((champ) => {
          const valeur = value?.[champ.key]
          const id = `cf-${champ.key}`
          const commun = { id, disabled, className: 'input mt-1' }

          return (
            <div
              key={champ.id}
              className={champ.field_type === 'textarea' || champ.field_type === 'multichoice'
                ? 'sm:col-span-2' : ''}
            >
              <label htmlFor={id} className="text-sm text-gray-600 dark:text-gray-300">
                {champ.label}
                {champ.is_required && <span className="text-red-600 ml-0.5">*</span>}
              </label>

              {champ.field_type === 'textarea' && (
                <textarea
                  {...commun} rows={3} value={valeur ?? ''}
                  onChange={(e) => maj(champ.key, e.target.value)}
                />
              )}

              {champ.field_type === 'text' && (
                <input
                  {...commun} type="text" value={valeur ?? ''}
                  onChange={(e) => maj(champ.key, e.target.value)}
                />
              )}

              {champ.field_type === 'number' && (
                <input
                  {...commun} type="number" step="any" value={valeur ?? ''}
                  onChange={(e) => maj(champ.key, e.target.value)}
                />
              )}

              {champ.field_type === 'date' && (
                <input
                  {...commun} type="date" value={valeur ?? ''}
                  onChange={(e) => maj(champ.key, e.target.value)}
                />
              )}

              {champ.field_type === 'boolean' && (
                <div className="mt-2">
                  <label className="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
                    <input
                      id={id} type="checkbox" disabled={disabled}
                      checked={Boolean(valeur)}
                      onChange={(e) => maj(champ.key, e.target.checked)}
                      className="h-4 w-4 rounded border-gray-300"
                    />
                    Oui
                  </label>
                </div>
              )}

              {champ.field_type === 'choice' && (
                <select
                  {...commun} value={valeur ?? ''}
                  onChange={(e) => maj(champ.key, e.target.value)}
                >
                  <option value="">—</option>
                  {champ.choices.map((option) => (
                    <option key={option} value={option}>{option}</option>
                  ))}
                </select>
              )}

              {champ.field_type === 'multichoice' && (
                <div className="mt-1 flex flex-wrap gap-2">
                  {champ.choices.map((option) => {
                    const coche = Array.isArray(valeur) && valeur.includes(option)
                    return (
                      <label
                        key={option}
                        className={`cursor-pointer rounded-full border px-3 py-1 text-sm ${
                          coche
                            ? 'border-brand-600 bg-brand-50 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300'
                            : 'border-gray-300 dark:border-ink-600 text-gray-600 dark:text-gray-300'
                        }`}
                      >
                        <input
                          type="checkbox" className="sr-only" disabled={disabled}
                          checked={coche}
                          onChange={() => basculeMulti(champ.key, option)}
                        />
                        {option}
                      </label>
                    )
                  })}
                </div>
              )}

              {champ.help_text && (
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{champ.help_text}</p>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )

  return card ? <div className="card"><div className="card-content">{contenu}</div></div> : contenu
}

export default CustomFieldInputs
