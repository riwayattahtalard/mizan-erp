import React, { useEffect, useState } from 'react'
import axios from 'axios'
import { CalendarCheck, FileArchive, ScrollText } from 'lucide-react'

import { formatDate } from '../../utils/date'

/**
 * Le dossier du client : contrats, interventions, pièces.
 *
 * Répond aux trois questions posées au standard entre deux factures : « qu'est-ce
 * que couvre mon contrat ? », « quelqu'un est-il passé cette semaine ? », « où
 * est l'attestation que vous m'aviez envoyée ? ».
 */

const API_BASE = (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1'

const Bloc: React.FC<{
  titre: string
  icone: React.ElementType
  vide: string
  enfants: React.ReactNode
  compte: number
}> = ({ titre, icone: Icone, vide, enfants, compte }) => (
  <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
    <div className="px-5 py-4 border-b border-gray-100 flex items-center gap-2">
      <Icone className="h-5 w-5 text-brand-600" />
      <h2 className="font-semibold text-gray-900">{titre}</h2>
      {compte > 0 && <span className="text-xs text-gray-400">({compte})</span>}
    </div>
    {compte === 0 ? <p className="p-5 text-sm text-gray-500">{vide}</p> : enfants}
  </div>
)

const PortalDossier: React.FC<{ token: string }> = ({ token }) => {
  const [contrats, setContrats] = useState<any[]>([])
  const [passages, setPassages] = useState<any[]>([])
  const [pieces, setPieces] = useState<any[]>([])

  useEffect(() => {
    const rien = () => {}
    axios.get(`${API_BASE}/portal/${token}/contracts/`).then((r) => setContrats(r.data)).catch(rien)
    axios.get(`${API_BASE}/portal/${token}/interventions/`).then((r) => setPassages(r.data)).catch(rien)
    axios.get(`${API_BASE}/portal/${token}/documents/`).then((r) => setPieces(r.data)).catch(rien)
  }, [token])

  const prochains = passages.filter((p) => p.upcoming)
  const passes = passages.filter((p) => !p.upcoming).slice(0, 12)

  return (
    <div className="space-y-6">
      <Bloc
        titre="Vos contrats" icone={ScrollText} compte={contrats.length}
        vide="Aucun contrat en cours."
        enfants={
          <ul className="divide-y divide-gray-100">
            {contrats.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3">
                <span className="min-w-0">
                  <span className="font-medium text-gray-900">{c.title}</span>
                  <span className="block text-xs text-gray-500">
                    {c.number} · du {formatDate(c.start_date)} au {formatDate(c.end_date)}
                    {c.auto_renewal && ' · reconduction tacite'}
                  </span>
                </span>
                <span className="shrink-0 rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600">
                  {c.status_display}
                </span>
              </li>
            ))}
          </ul>
        }
      />

      <Bloc
        titre="Vos interventions" icone={CalendarCheck} compte={passages.length}
        vide="Aucune intervention enregistrée sur les six derniers mois."
        enfants={
          <div>
            {prochains.length > 0 && (
              <div className="border-b border-gray-100 bg-brand-50/50 px-5 py-3">
                <p className="mb-2 text-xs font-medium uppercase tracking-wide text-brand-700">
                  À venir
                </p>
                <ul className="space-y-1 text-sm text-gray-700">
                  {prochains.map((p) => (
                    <li key={p.id}>
                      {formatDate(p.date)} · {p.start_time?.slice(0, 5)}
                      {p.site && ` · ${p.site}`}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <ul className="divide-y divide-gray-100">
              {passes.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-sm">
                  <span>
                    {formatDate(p.date)}
                    {p.site && ` · ${p.site}`}
                    {p.agent && ` · ${p.agent}`}
                  </span>
                  <span className={`shrink-0 text-xs ${
                    p.checked_in ? 'text-green-700' : 'text-gray-400'}`}>
                    {p.checked_in ? 'Passage confirmé' : 'Non pointé'}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        }
      />

      <Bloc
        titre="Vos documents" icone={FileArchive} compte={pieces.length}
        vide="Aucune pièce partagée."
        enfants={
          <ul className="divide-y divide-gray-100">
            {pieces.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3">
                <span className="min-w-0">
                  <a href={d.file} target="_blank" rel="noreferrer"
                     className="font-medium text-brand-700 hover:underline">
                    {d.title}
                  </a>
                  <span className="block text-xs text-gray-500">
                    {d.document_type && `${d.document_type} · `}
                    déposé le {formatDate(d.created_at)}
                    {d.expiry_date && ` · valable jusqu'au ${formatDate(d.expiry_date)}`}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        }
      />
    </div>
  )
}

export default PortalDossier
