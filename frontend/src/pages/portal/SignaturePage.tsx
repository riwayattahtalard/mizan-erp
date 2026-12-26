import React, { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import axios from 'axios'
import {
  AlertCircle, Building2, CheckCircle2, Clock, Download, PenLine, XCircle,
} from 'lucide-react'

import SignaturePad from '../../components/common/SignaturePad'
import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'

/**
 * Page PUBLIQUE de signature d'un devis.
 *
 * Contrairement au portail client — qui ouvre tout le dossier d'un contact —
 * ce lien n'expose qu'un seul devis. C'est ce qu'on envoie à un interlocuteur
 * ponctuel : un acheteur, un gérant de site, quelqu'un qui n'a pas à voir la
 * comptabilité de son entreprise.
 *
 * Deux réponses sont possibles, et c'est délibéré : signer, ou **refuser avec
 * un motif**. Un pipeline qui ne sait pas pourquoi il perd n'apprend rien.
 */
const API_BASE = (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1'

const SignaturePage: React.FC = () => {
  const { token } = useParams<{ token: string }>()
  const [quote, setQuote] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [mode, setMode] = useState<'idle' | 'sign' | 'refuse'>('idle')
  const [signerName, setSignerName] = useState('')
  const [signature, setSignature] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<'signed' | 'refused' | null>(null)
  const [formError, setFormError] = useState('')

  useEffect(() => {
    axios.get(`${API_BASE}/signature/${token}/`)
      .then((res) => setQuote(res.data))
      .catch(() => setError("Ce lien n'est plus valide. Contactez votre interlocuteur."))
      .finally(() => setLoading(false))
  }, [token])

  const submitSignature = async () => {
    if (!signerName.trim()) { setFormError('Indiquez votre nom.'); return }
    if (!signature) { setFormError('Signez dans le cadre.'); return }
    setBusy(true); setFormError('')
    try {
      await axios.post(`${API_BASE}/signature/${token}/sign/`, {
        signer_name: signerName.trim(), signature_data: signature,
      })
      setDone('signed')
    } catch (err: any) {
      setFormError(err?.response?.data?.error || "La signature n'a pas pu être enregistrée.")
    } finally {
      setBusy(false)
    }
  }

  const submitRefusal = async () => {
    if (!reason.trim()) { setFormError('Merci d\'indiquer le motif.'); return }
    setBusy(true); setFormError('')
    try {
      await axios.post(`${API_BASE}/signature/${token}/refuse/`, { motif: reason.trim() })
      setDone('refused')
    } catch (err: any) {
      setFormError(err?.response?.data?.error || "Votre réponse n'a pas pu être enregistrée.")
    } finally {
      setBusy(false)
    }
  }

  if (loading) {
    return <div className="p-10 text-center text-gray-500">Chargement…</div>
  }

  if (error || !quote) {
    return (
      <div className="mx-auto max-w-md p-10 text-center">
        <AlertCircle className="mx-auto h-8 w-8 text-red-400" />
        <p className="mt-3 text-sm text-gray-600">{error}</p>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-gray-50 py-8">
      <div className="mx-auto max-w-2xl px-4">
        <div className="mb-5 flex items-center gap-2 text-gray-600">
          <Building2 className="h-5 w-5" />
          <span className="font-medium">{quote.societe}</span>
        </div>

        <div className="rounded-lg border border-gray-200 bg-white shadow-sm">
          <div className="border-b border-gray-100 px-5 py-4">
            <h1 className="text-lg font-semibold text-gray-900">Devis {quote.numero}</h1>
            <p className="mt-0.5 text-sm text-gray-500">
              Pour {quote.client} · émis le {formatDate(quote.date)}
              {quote.validite && <> · valable jusqu'au {formatDate(quote.validite)}</>}
            </p>
          </div>

          <div className="px-5 py-4">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase tracking-wide text-gray-400">
                  <th className="pb-2 font-medium">Désignation</th>
                  <th className="pb-2 text-right font-medium">Qté</th>
                  <th className="pb-2 text-right font-medium">P.U.</th>
                  <th className="pb-2 text-right font-medium">Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {(quote.lignes || []).map((line: any, index: number) => (
                  <tr key={index}>
                    <td className="py-2 text-gray-700">{line.description}</td>
                    <td className="py-2 text-right tabular-nums text-gray-600">{line.quantite}</td>
                    <td className="py-2 text-right tabular-nums text-gray-600">{formatDT(line.prix_unitaire)}</td>
                    <td className="py-2 text-right tabular-nums font-medium">{formatDT(line.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div className="mt-4 flex items-baseline justify-between border-t border-gray-200 pt-3">
              <span className="text-sm text-gray-500">Total TTC</span>
              <span className="text-xl font-semibold tabular-nums">{formatDT(quote.total)}</span>
            </div>

            <a
              href={`${API_BASE}/signature/${token}/pdf/`}
              target="_blank" rel="noreferrer"
              className="mt-3 inline-flex items-center gap-1.5 text-sm text-brand-600 hover:underline"
            >
              <Download className="h-4 w-4" /> Télécharger le devis en PDF
            </a>
          </div>
        </div>

        {done === 'signed' && (
          <Outcome
            tone="success" icon={CheckCircle2}
            title="Devis signé"
            message="Merci. Votre interlocuteur en est informé et vous recevrez la facture correspondante."
          />
        )}
        {done === 'refused' && (
          <Outcome
            tone="neutral" icon={XCircle}
            title="Réponse enregistrée"
            message="Merci de votre retour. Votre interlocuteur en est informé."
          />
        )}
        {quote.signe && !done && (
          <Outcome
            tone="success" icon={CheckCircle2}
            title="Devis déjà signé"
            message={`Signé par ${quote.signataire} le ${formatDate(quote.signe_le)}.`}
          />
        )}
        {quote.expire && !quote.signe && !done && (
          <Outcome
            tone="warning" icon={Clock}
            title="Devis expiré"
            message="Sa date de validité est dépassée. Contactez votre interlocuteur pour le renouveler."
          />
        )}

        {quote.signable && !done && (
          <div className="mt-5 rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
            {mode === 'idle' && (
              <div className="flex flex-col gap-2 sm:flex-row">
                <button
                  onClick={() => setMode('sign')}
                  className="flex flex-1 items-center justify-center gap-2 rounded-md bg-brand-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-brand-700"
                >
                  <PenLine className="h-4 w-4" /> Accepter et signer
                </button>
                <button
                  onClick={() => setMode('refuse')}
                  className="flex items-center justify-center gap-2 rounded-md border border-gray-300 px-4 py-2.5 text-sm font-medium text-gray-600 hover:bg-gray-50"
                >
                  Refuser
                </button>
              </div>
            )}

            {mode === 'sign' && (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block text-sm font-medium">Votre nom et prénom</label>
                  <input
                    value={signerName} onChange={(e) => setSignerName(e.target.value)}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm"
                    placeholder="Ahmed Ben Salah"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-sm font-medium">Votre signature</label>
                  <SignaturePad onReady={setSignature} />
                </div>
                <p className="text-xs text-gray-500">
                  En signant, vous acceptez ce devis. La date, votre adresse IP et une
                  empreinte du document sont enregistrées pour attester de votre accord.
                </p>
                {formError && <p className="text-sm text-red-600">{formError}</p>}
                <div className="flex gap-2">
                  <button
                    onClick={submitSignature} disabled={busy}
                    className="rounded-md bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50"
                  >
                    {busy ? 'Enregistrement…' : 'Signer le devis'}
                  </button>
                  <button
                    onClick={() => { setMode('idle'); setFormError('') }}
                    className="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-600"
                  >
                    Retour
                  </button>
                </div>
              </div>
            )}

            {mode === 'refuse' && (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block text-sm font-medium">
                    Pourquoi ce devis ne convient-il pas ?
                  </label>
                  <textarea
                    value={reason} onChange={(e) => setReason(e.target.value)} rows={3}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm"
                    placeholder="Prix trop élevé, délai trop long, prestation à revoir…"
                  />
                </div>
                {formError && <p className="text-sm text-red-600">{formError}</p>}
                <div className="flex gap-2">
                  <button
                    onClick={submitRefusal} disabled={busy}
                    className="rounded-md bg-gray-800 px-4 py-2 text-sm font-medium text-white hover:bg-gray-900 disabled:opacity-50"
                  >
                    {busy ? 'Envoi…' : 'Envoyer ma réponse'}
                  </button>
                  <button
                    onClick={() => { setMode('idle'); setFormError('') }}
                    className="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-600"
                  >
                    Retour
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

const Outcome: React.FC<{
  tone: 'success' | 'warning' | 'neutral'
  icon: any
  title: string
  message: string
}> = ({ tone, icon: Icon, title, message }) => {
  const styles = {
    success: 'border-emerald-200 bg-emerald-50 text-emerald-800',
    warning: 'border-amber-200 bg-amber-50 text-amber-800',
    neutral: 'border-gray-200 bg-white text-gray-700',
  }[tone]
  return (
    <div className={`mt-5 flex items-start gap-3 rounded-lg border p-4 ${styles}`}>
      <Icon className="mt-0.5 h-5 w-5 flex-shrink-0" />
      <div>
        <p className="font-medium">{title}</p>
        <p className="mt-0.5 text-sm opacity-90">{message}</p>
      </div>
    </div>
  )
}

export default SignaturePage
