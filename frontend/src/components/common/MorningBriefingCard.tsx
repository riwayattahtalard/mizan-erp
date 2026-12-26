import React from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, MapPin, Package, SearchCheck, Sparkles } from 'lucide-react'

import apiService from '../../services/api'
import { FEATURES } from '../../config/features'
import { useFeature } from '../../hooks/useFeature'

/**
 * Le briefing du matin : trois phrases sur ce qui mérite l'attention aujourd'hui.
 *
 * Deux choses à ne pas défaire :
 *
 * 1. **Les chiffres affichés viennent de `donnees`, jamais de `contenu`.** Le
 *    texte est rédigé par un modèle local, et un petit modèle déplace la
 *    virgule des millimes (voir apps/ai/verification.py). Le serveur neutralise
 *    déjà les montants inventés, mais les pastilles ci-dessous restent la
 *    source de vérité : elles sortent des mêmes calculs que les rapports.
 * 2. **On n'affiche rien plutôt qu'une erreur.** Pas de briefing (tâche de nuit
 *    non passée, assistant coupé, utilisateur restreint) = pas de carte. Un
 *    encart d'erreur sur un tableau de bord n'appelle aucune action.
 */

type Signal = { outil: string; resultat: any }

type Briefing = {
  date: string
  contenu: string
  donnees: Signal[]
  outils: string[]
  modele: string
  genere_le: string
}

type Pastille = {
  cle: string
  icone: React.ElementType
  libelle: string
  valeur: string
  precision?: string
  urgent: boolean
  href: string
}

/** Les chiffres exacts, extraits des résultats d'outils tels que le serveur les a rendus. */
const pastilles = (donnees: Signal[]): Pastille[] => {
  const out: Pastille[] = []
  for (const { outil, resultat } of donnees || []) {
    if (!resultat || resultat.erreur) continue

    if (outil === 'factures_impayees' && resultat.nb_factures > 0) {
      out.push({
        cle: outil,
        icone: AlertTriangle,
        libelle: 'Impayés',
        // Déjà formaté côté serveur (« 35 855,775 DT ») : on le recopie, on ne
        // le reformate pas — c'est tout l'intérêt.
        valeur: resultat.total_impaye,
        precision: `${resultat.nb_factures} facture(s) — ${resultat.clients_concernes} client(s)`,
        urgent: true,
        href: '/billing/invoices',
      })
    }

    if (outil === 'passages' && resultat.total > 0) {
      out.push({
        cle: outil,
        icone: MapPin,
        libelle: "Passages aujourd'hui",
        valeur: `${resultat.faits}/${resultat.total}`,
        precision: resultat.en_retard > 0 ? `${resultat.en_retard} en retard` : 'Aucun retard',
        urgent: resultat.en_retard > 0,
        href: '/passages',
      })
    }

    if (outil === 'anomalies' && resultat.nb_anomalies > 0) {
      // Ce qui a été OUBLIÉ, par opposition à ce qu'on savait déjà. La liste
      // exacte est en infobulle : chaque règle sait où elle se traite.
      out.push({
        cle: outil,
        icone: SearchCheck,
        libelle: 'Anomalies',
        valeur: String(resultat.nb_anomalies),
        precision: (resultat.anomalies || [])
          .map((a: any) => `${a.libelle} (${a.nombre})`)
          .join(' · '),
        urgent: resultat.nb_urgentes > 0,
        href: '/billing/invoices',
      })
    }

    if (outil === 'alertes_stock') {
      const alertes = (resultat.articles_stock_bas || 0) + (resultat.lots_perimes || 0)
      if (alertes > 0) {
        out.push({
          cle: outil,
          icone: Package,
          libelle: 'Alertes stock',
          valeur: String(alertes),
          precision: `${resultat.articles_stock_bas} sous le seuil, ${resultat.lots_perimes} périmé(s)`,
          urgent: (resultat.lots_perimes || 0) > 0,
          href: '/stock',
        })
      }
    }
  }
  return out
}

const MorningBriefingCard: React.FC<{ enabled?: boolean; companyId?: number }> = ({
  enabled = true,
  companyId,
}) => {
  const navigate = useNavigate()
  const hasAssistant = useFeature(FEATURES.ai.briefing)

  const { data, isError } = useQuery<Briefing | null>({
    queryKey: ['ai-briefing-today', companyId],
    queryFn: () => apiService.getAiBriefingToday(),
    enabled: enabled && hasAssistant,
    retry: false,
    // Écrit une fois par nuit : le regarder plus souvent ne sert à rien.
    staleTime: 30 * 60 * 1000,
  })

  if (!hasAssistant || isError || !data?.contenu) return null

  const chips = pastilles(data.donnees)
  const heure = data.genere_le
    ? new Date(data.genere_le).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })
    : null

  return (
    <div className="relative overflow-hidden rounded-2xl border border-brand-200/60 bg-gradient-to-br from-brand-50/90 via-white/70 to-violet-50/80 p-5 shadow-sm backdrop-blur-xl dark:border-brand-500/20 dark:from-brand-500/10 dark:via-gray-800/60 dark:to-violet-500/10">
      {/* Halo décoratif — purement esthétique, hors du flux et non cliquable. */}
      <div
        aria-hidden
        className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-brand-400/20 blur-3xl dark:bg-brand-400/10"
      />

      <div className="relative flex items-start gap-4">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-violet-500 text-white shadow-md">
          <Sparkles className="h-5 w-5 animate-pulse" />
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h3 className="font-semibold text-gray-900 dark:text-white">Votre briefing du matin</h3>
            <span className="rounded-full bg-brand-100/80 px-2 py-0.5 text-[11px] font-medium text-brand-700 dark:bg-brand-500/20 dark:text-brand-300">
              Assistant IA
            </span>
          </div>

          <p className="mt-2 whitespace-pre-line text-[15px] leading-relaxed text-gray-700 dark:text-gray-200">
            {data.contenu}
          </p>

          {chips.length > 0 && (
            <div className="mt-4 flex flex-wrap gap-2">
              {chips.map((chip) => {
                const Icone = chip.icone
                return (
                  <button
                    key={chip.cle}
                    onClick={() => navigate(chip.href)}
                    title={chip.precision}
                    className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-left text-sm transition-shadow hover:shadow-md ${
                      chip.urgent
                        ? 'border-red-200 bg-red-50/80 text-red-700 dark:border-red-500/20 dark:bg-red-500/10 dark:text-red-300'
                        : 'border-gray-200 bg-white/70 text-gray-700 dark:border-gray-700 dark:bg-gray-800/70 dark:text-gray-200'
                    }`}
                  >
                    <Icone className="h-4 w-4 shrink-0" />
                    <span className="min-w-0">
                      <span className="block text-[11px] uppercase tracking-wide opacity-70">
                        {chip.libelle}
                      </span>
                      <span className="block font-semibold tabular-nums">{chip.valeur}</span>
                    </span>
                  </button>
                )
              })}
            </div>
          )}

          <p className="mt-3 text-[11px] text-gray-400 dark:text-gray-500">
            Rédigé{heure ? ` à ${heure}` : ''} par l'assistant, à partir de vos données. Les
            chiffres ci-dessus sont ceux de vos rapports.
          </p>
        </div>
      </div>
    </div>
  )
}

export default MorningBriefingCard
