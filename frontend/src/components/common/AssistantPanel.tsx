import React from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, Bot, Check, Loader2, MapPin, Send, ShieldCheck, Sparkles, X } from 'lucide-react'
import { toast } from 'react-hot-toast'

import apiService from '../../services/api'
import { useAppSelector } from '../../store'

/**
 * Assistant de gestion — chat branché sur les données de la société.
 *
 * Un principe gouverne l'affichage : **les chiffres ne viennent jamais du
 * texte du modèle**. Le serveur renvoie, à côté de la réponse rédigée, les
 * résultats bruts des outils (`donnees`) ; ce sont eux qui alimentent la carte
 * de chiffres sous chaque réponse. Mesuré en test : un petit modèle restitue
 * « 99 249,960 DT » en « 99 249 960 TND ». Le modèle explique, il ne chiffre
 * pas.
 *
 * Le moteur d'inférence est auto-hébergé : aucune donnée client ne part chez
 * un tiers, d'où le repère « hébergé en Tunisie » affiché en pied de panneau.
 *
 * Second principe, pour les écritures : **l'assistant propose, l'utilisateur
 * dispose**. Une demande de création n'écrit rien ; elle produit une carte de
 * confirmation résumant ce qui sera fait. Le clic sur « Confirmer » n'envoie
 * qu'un identifiant — la charge utile exécutée est celle que le serveur a
 * préparée, jamais quelque chose que cette page pourrait modifier.
 */

type Donnee = { outil: string; resultat: Record<string, any> }

type ActionProposee = {
  id: number
  outil: string
  recapitulatif: string
  expire_a: string
}

type Message = {
  role: 'user' | 'assistant'
  content: string
  donnees?: Donnee[]
  neutralises?: string[]
  actionMentie?: boolean
  erreur?: boolean
  action?: ActionProposee
  actionEtat?: 'en_attente' | 'confirmee' | 'annulee'
  actionResultat?: string
}

// Libellés des champs renvoyés par les outils. Un champ absent d'ici n'est pas
// affiché : la carte reste lisible même si un outil s'enrichit côté serveur.
const LIBELLES: Record<string, string> = {
  total_impaye: 'Total impayé',
  nb_factures: 'Factures',
  clients_concernes: 'Clients concernés',
  total_ht: 'CA HT',
  total_ttc: 'CA TTC',
  a_encaisser: 'À encaisser',
  a_decaisser: 'À décaisser',
  solde_prevu: 'Solde prévu',
  encaissements_en_retard: 'Encaissements en retard',
  en_retard: 'En retard',
  urgentes: 'Urgentes',
  montant_total_a_payer: 'Montant à payer',
  total: 'Total',
  faits: 'Faits',
  planifies: 'Planifiés',
  articles_stock_bas: 'Articles en stock bas',
  lots_perimes: 'Lots périmés',
  lots_bientot_perimes: 'Lots bientôt périmés',
  affaires_ouvertes: 'Affaires ouvertes',
  montant_total: 'Montant total',
  prevision_ponderee: 'Prévision pondérée',
  ca_total: 'CA total',
  impaye: 'Impayé',
}

// Libellés des colonnes des tableaux de détail. Ordre = ordre d'affichage.
const COLONNES: Record<string, string> = {
  client: 'Client',
  facture: 'Facture',
  article: 'Article',
  obligation: 'Obligation',
  lot: 'Lot',
  etape: 'Étape',
  periode: 'Période',
  date: 'Date',
  semaine: 'Semaine',
  agent: 'Agent',
  statut: 'Statut',
  mois: 'Mois',
  nb: 'Nb',
  nb_factures: 'Factures',
  montant_du: 'Montant dû',
  montant: 'Montant',
  ht: 'HT',
  quantite: 'Quantité',
  seuil: 'Seuil',
  entrees: 'Entrées',
  sorties: 'Sorties',
  cumul: 'Cumul',
  date_limite: 'Échéance',
  echeance: 'Échéance',
  jours_de_retard: 'Retard',
  jours_restants: 'Jours restants',
  jours_de_retard_max: 'Retard max',
  heure: 'Heure',
}

/** Toute liste d'objets renvoyée par un outil devient un tableau lisible. */
const TableauDetail: React.FC<{ lignes: Record<string, any>[] }> = ({ lignes }) => {
  const cles = Object.keys(COLONNES).filter((c) => c in lignes[0])
  if (cles.length === 0) return null

  return (
    <div className="mt-2 overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b border-brand-200/60 dark:border-brand-500/20">
            {cles.map((c) => (
              <th key={c} className="whitespace-nowrap px-1.5 py-1 text-left font-medium text-gray-500 dark:text-gray-400">
                {COLONNES[c]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lignes.map((l, i) => (
            <tr key={i} className="border-b border-brand-100/50 last:border-0 dark:border-brand-500/10">
              {cles.map((c) => (
                <td
                  key={c}
                  className={`px-1.5 py-1 text-gray-800 dark:text-gray-200 ${
                    typeof l[c] === 'number' || String(l[c]).endsWith('DT')
                      ? 'whitespace-nowrap text-right font-medium tabular-nums'
                      : ''
                  }`}
                >
                  {String(l[c] ?? '—')}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/**
 * Chiffres exacts d'un appel d'outil, tels que le serveur les a calculés.
 *
 * Rend AUSSI les listes de détail, et c'est le point important : un petit
 * modèle abrège une énumération (observé — 3 clients listés sur 9). La prose
 * n'est donc pas une source fiable pour une liste ; ce tableau l'est.
 */
const CarteDonnees: React.FC<{ donnees: Donnee[] }> = ({ donnees }) => {
  const entrees = donnees.flatMap((d) =>
    Object.entries(d.resultat)
      .filter(([cle, val]) =>
        LIBELLES[cle] !== undefined && val !== null && val !== undefined && val !== '')
      .map(([cle, val]) => [LIBELLES[cle], String(val)] as const)
  )
  const tableaux = donnees.flatMap((d) =>
    Object.values(d.resultat).filter(
      (v): v is Record<string, any>[] =>
        Array.isArray(v) && v.length > 0 && typeof v[0] === 'object' && v[0] !== null
    )
  )
  // Où retrouver l'information dans l'application : c'est ce qui transforme un
  // constat en action.
  const chemins = donnees
    .map((d) => d.resultat?.ou_trouver)
    .filter((c): c is string => typeof c === 'string' && c.length > 0)

  if (entrees.length === 0 && tableaux.length === 0 && chemins.length === 0) return null

  return (
    <div className="mt-2 rounded-lg border border-brand-100 bg-brand-50/60 p-2.5 dark:border-brand-500/20 dark:bg-brand-500/10">
      {entrees.length > 0 && (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5">
          {entrees.map(([libelle, valeur], i) => (
            <div key={i} className="min-w-0">
              <dt className="truncate text-[10px] uppercase tracking-wide text-gray-500 dark:text-gray-400">
                {libelle}
              </dt>
              <dd className="truncate text-sm font-semibold text-gray-900 dark:text-white" title={valeur}>
                {valeur}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {tableaux.map((lignes, i) => <TableauDetail key={i} lignes={lignes} />)}
      {chemins.map((chemin, i) => (
        <p key={i} className="mt-2 flex items-center gap-1 border-t border-brand-100 pt-1.5 text-[11px] text-gray-500 dark:border-brand-500/20 dark:text-gray-400">
          <MapPin className="h-3 w-3 flex-shrink-0" />
          <span className="truncate" title={chemin}>{chemin}</span>
        </p>
      ))}
    </div>
  )
}

const AssistantPanel: React.FC<{ open: boolean; onClose: () => void }> = ({ open, onClose }) => {
  const { t } = useTranslation()
  const { currentCompany } = useAppSelector((state) => state.company)
  const [messages, setMessages] = React.useState<Message[]>([])
  const [question, setQuestion] = React.useState('')
  const [enCours, setEnCours] = React.useState(false)
  const finRef = React.useRef<HTMLDivElement>(null)
  const champRef = React.useRef<HTMLTextAreaElement>(null)

  const { data: statut } = useQuery({
    queryKey: ['ai-status', currentCompany?.id],
    queryFn: () => apiService.getAiStatus(),
    enabled: open && !!currentCompany,
    retry: 1,
    staleTime: 10 * 60 * 1000,
  })

  React.useEffect(() => {
    finRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, enCours])

  React.useEffect(() => {
    if (open) champRef.current?.focus()
  }, [open])

  // Suggestions calées sur les outils réellement disponibles : inutile de
  // proposer « mes impayés » à un utilisateur qui n'a pas la comptabilité.
  const suggestions = React.useMemo(() => {
    const outils: string[] = (statut?.tools || []).map((o: any) => o.name)
    const toutes: [string, string][] = [
      ['factures_impayees', 'Combien mes clients me doivent en tout ?'],
      ['passages', 'Quels passages sont en retard cette semaine ?'],
      ['echeances_fiscales', 'Ai-je des déclarations fiscales en retard ?'],
      ['tresorerie', 'Ai-je assez de trésorerie le mois prochain ?'],
      ['chiffre_affaires', "Quel est mon chiffre d'affaires cette année ?"],
      ['pipeline_commercial', 'Où en est mon pipeline commercial ?'],
    ]
    return toutes.filter(([outil]) => outils.includes(outil)).map(([, q]) => q).slice(0, 4)
  }, [statut])

  const envoyer = async (texte: string) => {
    const propre = texte.trim()
    if (!propre || enCours) return

    const historique = messages
      .filter((m) => !m.erreur)
      .map((m) => ({ role: m.role, content: m.content }))

    setMessages((prev) => [...prev, { role: 'user', content: propre }])
    setQuestion('')
    setEnCours(true)

    try {
      const res = await apiService.askAi({ question: propre, history: historique })
      setMessages((prev) => [...prev, {
        role: 'assistant',
        content: res.reponse || '—',
        donnees: res.donnees,
        neutralises: res.montants_neutralises,
        actionMentie: res.action_annoncee_a_tort,
        action: res.action_proposee || undefined,
        actionEtat: res.action_proposee ? 'en_attente' : undefined,
      }])
    } catch (err: any) {
      setMessages((prev) => [...prev, {
        role: 'assistant',
        erreur: true,
        content: err?.response?.data?.error
          || "L'assistant est indisponible. Vérifiez que le moteur d'IA est démarré.",
      }])
    } finally {
      setEnCours(false)
    }
  }

  // Confirmation / abandon d'une proposition. L'état vit dans le message
  // concerné : une conversation garde la trace de ce qui a été validé.
  const resoudreAction = async (index: number, confirmer: boolean) => {
    const message = messages[index]
    if (!message?.action) return
    try {
      const res = confirmer
        ? await apiService.confirmAiAction(message.action.id)
        : await apiService.cancelAiAction(message.action.id)
      setMessages((prev) => prev.map((m, i) => i === index ? {
        ...m,
        actionEtat: confirmer ? 'confirmee' : 'annulee',
        actionResultat: confirmer ? (res.message || 'Action effectuée.') : undefined,
      } : m))
      if (confirmer) toast.success(res.message || 'Action effectuée')
    } catch (err: any) {
      toast.error(err?.response?.data?.error || "L'action n'a pas pu aboutir.")
    }
  }

  if (!open) return null

  return (
    <>
      <div
        className="fixed inset-0 z-40 bg-black/20 backdrop-blur-[1px]"
        onClick={onClose}
        aria-hidden
      />
      <aside
        role="dialog"
        aria-label={t('assistant.title', 'Assistant')}
        className="fixed right-0 top-0 z-50 flex h-full w-full max-w-md flex-col border-l border-gray-200 bg-white shadow-2xl dark:border-gray-700 dark:bg-gray-800"
      >
        <header className="flex items-center justify-between border-b border-gray-200 px-4 py-3 dark:border-gray-700">
          <div className="flex items-center gap-2">
            <span className="rounded-lg bg-brand-600 p-1.5">
              <Bot className="h-4 w-4 text-white" />
            </span>
            <div>
              <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
                {t('assistant.title', 'Assistant')}
              </h2>
              <p className="text-[11px] text-gray-500 dark:text-gray-400">
                {currentCompany?.name}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-gray-700"
            aria-label={t('common.close', 'Fermer')}
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {messages.length === 0 && (
            <div className="pt-6 text-center">
              <Sparkles className="mx-auto mb-3 h-8 w-8 text-brand-500" />
              <p className="text-sm text-gray-600 dark:text-gray-300">
                {t('assistant.intro', 'Posez une question sur vos données.')}
              </p>
              <div className="mt-4 space-y-2">
                {suggestions.map((s) => (
                  <button
                    key={s}
                    onClick={() => envoyer(s)}
                    className="block w-full rounded-lg border border-gray-200 px-3 py-2 text-left text-sm text-gray-700 transition-colors hover:border-brand-300 hover:bg-brand-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-700"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m, i) => (
            <div key={i} className={m.role === 'user' ? 'flex justify-end' : ''}>
              <div
                className={`max-w-[88%] rounded-2xl px-3 py-2 text-sm ${
                  m.role === 'user'
                    ? 'bg-brand-600 text-white'
                    : m.erreur
                      ? 'bg-red-50 text-red-700 dark:bg-red-500/10 dark:text-red-300'
                      : 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-100'
                }`}
              >
                <p className="whitespace-pre-wrap">{m.content}</p>
                {m.donnees && m.donnees.length > 0 && <CarteDonnees donnees={m.donnees} />}
                {m.action && (
                  <CarteAction
                    action={m.action}
                    etat={m.actionEtat}
                    resultat={m.actionResultat}
                    onConfirmer={() => resoudreAction(i, true)}
                    onAnnuler={() => resoudreAction(i, false)}
                  />
                )}
                {/* Le modèle a annoncé une écriture qui n'a pas eu lieu. C'est
                    plus grave qu'un chiffre faux — l'utilisateur repartirait en
                    croyant son planning posé — donc c'est un vrai bandeau, pas
                    une note en bas de bulle. */}
                {m.actionMentie && (
                  <p className="mt-2 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                    {t('assistant.falseCompletion',
                      "L'assistant a annoncé une action accomplie. C'est faux : une conversation n'enregistre jamais rien. Seul le bouton Confirmer d'une proposition écrit en base.")}
                  </p>
                )}
                {/* Transparence : quand le serveur a dû corriger le modèle, on
                    le dit plutôt que de masquer la substitution. */}
                {m.neutralises && m.neutralises.length > 0 && (
                  <p className="mt-1.5 text-[10px] italic text-amber-600 dark:text-amber-400">
                    {t('assistant.corrected', {
                      count: m.neutralises.length,
                      defaultValue: '{{count}} montant erroné a été remplacé par le chiffre exact du tableau.',
                      defaultValue_other: '{{count}} montants erronés ont été remplacés par les chiffres exacts du tableau.',
                    })}
                  </p>
                )}
              </div>
            </div>
          ))}

          {enCours && (
            <div className="flex items-center gap-2 text-sm text-gray-500">
              <Loader2 className="h-4 w-4 animate-spin" />
              {t('assistant.thinking', 'Consultation de vos données…')}
            </div>
          )}
          <div ref={finRef} />
        </div>

        <footer className="border-t border-gray-200 p-3 dark:border-gray-700">
          <div className="flex items-end gap-2">
            <textarea
              ref={champRef}
              rows={1}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  envoyer(question)
                }
              }}
              placeholder={t('assistant.placeholder', 'Posez votre question…')}
              className="max-h-32 flex-1 resize-none rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-gray-600 dark:bg-gray-900 dark:text-white"
            />
            <button
              onClick={() => envoyer(question)}
              disabled={enCours || !question.trim()}
              className="rounded-lg bg-brand-600 p-2 text-white transition-colors hover:bg-brand-700 disabled:opacity-40"
              aria-label={t('assistant.send', 'Envoyer')}
            >
              <Send className="h-4 w-4" />
            </button>
          </div>
          <p className="mt-2 flex items-center gap-1 text-[10px] text-gray-400">
            <ShieldCheck className="h-3 w-3" />
            {t('assistant.hosting', 'Modèle auto-hébergé — vos données ne quittent pas la Tunisie.')}
            {statut?.model ? ` · ${statut.model}` : ''}
          </p>
        </footer>
      </aside>
    </>
  )
}

/**
 * Carte de confirmation d'une action proposée.
 *
 * Le récapitulatif vient du serveur, montants compris : cette page n'invente
 * ni ne reformate rien de ce qui sera écrit. Le bouton n'envoie qu'un
 * identifiant.
 */
const CarteAction: React.FC<{
  action: ActionProposee
  etat?: 'en_attente' | 'confirmee' | 'annulee'
  resultat?: string
  onConfirmer: () => void
  onAnnuler: () => void
}> = ({ action, etat, resultat, onConfirmer, onAnnuler }) => {
  if (etat === 'confirmee') {
    return (
      <div className="mt-2 flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">
        <Check className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
        <span>{resultat}</span>
      </div>
    )
  }
  if (etat === 'annulee') {
    return (
      <p className="mt-2 text-xs italic text-gray-400">Proposition abandonnée.</p>
    )
  }

  return (
    <div className="mt-2 rounded-lg border border-violet-200 bg-violet-50 p-3 dark:border-violet-500/30 dark:bg-violet-500/10">
      <p className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-violet-700 dark:text-violet-300">
        <Sparkles className="h-3 w-3" /> À confirmer
      </p>
      <p className="whitespace-pre-wrap text-xs text-gray-700 dark:text-gray-200">
        {action.recapitulatif}
      </p>
      <div className="mt-2.5 flex gap-2">
        <button
          onClick={onConfirmer}
          className="rounded-md bg-violet-600 px-3 py-1 text-xs font-medium text-white hover:bg-violet-700"
        >
          Confirmer
        </button>
        <button
          onClick={onAnnuler}
          className="rounded-md border border-gray-300 px-3 py-1 text-xs font-medium text-gray-600 hover:bg-white dark:border-gray-600 dark:text-gray-300"
        >
          Annuler
        </button>
      </div>
    </div>
  )
}

export default AssistantPanel
