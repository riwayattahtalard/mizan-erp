import React, { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import {
  Check, Copy, Download, Eye, FileSignature, Link2, RefreshCw, ShieldCheck,
} from 'lucide-react'

import { apiService } from '../../../services/api'
import FeatureGate from '../../../components/common/FeatureGate'
import { FEATURES } from '../../../config/features'
import { formatDate } from '../../../utils/date'

/**
 * Suivi d'un devis : lien de signature, accusé d'ouverture, chaîne de preuve.
 *
 * L'accusé d'ouverture est ce que le commercial vient chercher — « il l'a
 * regardé trois fois hier » vaut mieux qu'une relance à l'aveugle. La preuve de
 * signature, elle, ne sert qu'un jour sur mille : elle est donc rangée derrière
 * un bouton, pas étalée.
 */
const EVENT_ICONS: Record<string, any> = {
  link_sent: Link2,
  opened: Eye,
  downloaded: Download,
  signed: FileSignature,
  refused: Check,
}

const QuoteTracking: React.FC<{ quote: any }> = ({ quote }) => {
  const [link, setLink] = useState<string>('')

  const { data: tracking } = useQuery({
    queryKey: ['quote-events', quote.id],
    queryFn: () => apiService.getQuoteEvents(quote.id),
    retry: false,
  })

  const createLink = useMutation({
    mutationFn: (rotate: boolean) => apiService.createSignatureLink(quote.id, rotate),
    onSuccess: (data: any) => {
      setLink(data.url)
      navigator.clipboard?.writeText(data.url).catch(() => undefined)
      toast.success('Lien copié dans le presse-papier')
    },
    onError: (error: any) =>
      toast.error(error?.response?.data?.error || 'Lien impossible à générer'),
  })

  const events = tracking?.journal ?? []

  return (
    <div className="space-y-4">
      <FeatureGate feature={FEATURES.billing.esign}>
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <h3 className="mb-1 flex items-center gap-2 text-sm font-medium text-gray-900">
            <FileSignature className="h-4 w-4 text-brand-600" /> Signature à distance
          </h3>
          <p className="mb-3 text-xs text-gray-500">
            Un lien qui n'expose que ce devis — à envoyer à un interlocuteur qui n'a
            pas d'accès au portail client.
          </p>

          {link && (
            <div className="mb-3 flex items-center gap-2 rounded-md bg-gray-50 px-3 py-2">
              <input
                readOnly value={link}
                className="flex-1 bg-transparent text-xs text-gray-600 outline-none"
              />
              <button
                onClick={() => { navigator.clipboard?.writeText(link); toast.success('Copié') }}
                className="text-gray-400 hover:text-gray-600"
              >
                <Copy className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => createLink.mutate(false)}
              disabled={createLink.isPending}
              className="inline-flex items-center gap-1.5 rounded-md bg-brand-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-brand-700 disabled:opacity-50"
            >
              <Link2 className="h-3.5 w-3.5" /> Obtenir le lien de signature
            </button>
            {link && (
              <button
                onClick={() => createLink.mutate(true)}
                className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50"
                title="Invalide le lien précédent"
              >
                <RefreshCw className="h-3.5 w-3.5" /> Régénérer
              </button>
            )}
            {quote.signed_at && (
              <a
                href={apiService.signatureProofUrl(quote.id)}
                className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50"
              >
                <ShieldCheck className="h-3.5 w-3.5" /> Attestation de signature
              </a>
            )}
          </div>
        </div>
      </FeatureGate>

      <FeatureGate feature={FEATURES.billing.tracking}>
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <h3 className="mb-3 flex items-center gap-2 text-sm font-medium text-gray-900">
            <Eye className="h-4 w-4 text-brand-600" /> Suivi du devis
          </h3>

          {tracking?.premiere_ouverture ? (
            <p className="mb-3 rounded-md bg-brand-50 px-3 py-2 text-xs text-brand-800">
              Ouvert pour la première fois le {formatDate(tracking.premiere_ouverture)}
              {tracking.nombre_ouvertures > 1 && <> · {tracking.nombre_ouvertures} consultations</>}
            </p>
          ) : (
            <p className="mb-3 text-xs text-gray-400">
              Pas encore ouvert par le client.
            </p>
          )}

          {events.length > 0 && (
            <div className="space-y-1.5">
              {events.map((event: any, index: number) => {
                const Icon = EVENT_ICONS[event.code] ?? Eye
                return (
                  <div key={index} className="flex items-center gap-2 text-xs text-gray-600">
                    <Icon className="h-3.5 w-3.5 flex-shrink-0 text-gray-400" />
                    <span className="font-medium">{event.evenement}</span>
                    <span className="text-gray-400">{formatDate(event.quand)}</span>
                    {event.ip && <span className="ml-auto text-gray-300">{event.ip}</span>}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </FeatureGate>
    </div>
  )
}

export default QuoteTracking
