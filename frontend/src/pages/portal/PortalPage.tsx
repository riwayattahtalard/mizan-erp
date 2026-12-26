import React, { useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import axios from 'axios'
import { FileText, Download, Building2, AlertCircle, ClipboardCheck, PenLine, CheckCircle2, X } from 'lucide-react'

import { formatDT } from '../../utils/currency'
import { formatDate } from '../../utils/date'
import PortalSupport from './PortalSupport'
import PortalDossier from './PortalDossier'

// Page PUBLIQUE du portail client (aucune authentification : le jeton secret
// de l'URL suffit). Le portail écrit désormais — le client peut ouvrir une
// demande d'assistance et y répondre —, d'où le débit limité côté serveur :
// le jeton n'est pas un mot de passe, quiconque le détient écrit.
const API_BASE = (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1'

const STATUS_LABELS: Record<string, { label: string; cls: string }> = {
  open: { label: 'À payer', cls: 'bg-brand-100 text-brand-700' },
  partially_paid: { label: 'Partiellement payée', cls: 'bg-amber-100 text-amber-700' },
  paid: { label: 'Payée', cls: 'bg-green-100 text-green-700' },
  overdue: { label: 'En retard', cls: 'bg-red-100 text-red-700' },
  cancelled: { label: 'Annulée', cls: 'bg-gray-100 text-gray-500' },
}

const QUOTE_STATUS: Record<string, { label: string; cls: string }> = {
  sent: { label: 'À signer', cls: 'bg-amber-100 text-amber-700' },
  confirmed: { label: 'Accepté', cls: 'bg-green-100 text-green-700' },
  converted: { label: 'Facturé', cls: 'bg-brand-100 text-brand-700' },
}

// Zone de signature manuscrite (souris/tactile) → PNG en base64.
const SignaturePad: React.FC<{ onReady: (dataUrl: string | null) => void }> = ({ onReady }) => {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const drawing = useRef(false)
  const dirty = useRef(false)

  const pos = (e: React.PointerEvent) => {
    const c = canvasRef.current!
    const r = c.getBoundingClientRect()
    return { x: e.clientX - r.left, y: e.clientY - r.top }
  }
  const start = (e: React.PointerEvent) => {
    drawing.current = true
    const ctx = canvasRef.current!.getContext('2d')!
    const p = pos(e)
    ctx.beginPath(); ctx.moveTo(p.x, p.y)
  }
  const move = (e: React.PointerEvent) => {
    if (!drawing.current) return
    const ctx = canvasRef.current!.getContext('2d')!
    const p = pos(e)
    ctx.lineTo(p.x, p.y); ctx.strokeStyle = '#111827'; ctx.lineWidth = 2; ctx.lineCap = 'round'; ctx.stroke()
    dirty.current = true
    onReady(canvasRef.current!.toDataURL('image/png'))
  }
  const end = () => { drawing.current = false }
  const clear = () => {
    const c = canvasRef.current!
    c.getContext('2d')!.clearRect(0, 0, c.width, c.height)
    dirty.current = false
    onReady(null)
  }

  return (
    <div>
      <canvas
        ref={canvasRef}
        width={440}
        height={160}
        onPointerDown={start}
        onPointerMove={move}
        onPointerUp={end}
        onPointerLeave={end}
        className="w-full touch-none rounded-md border border-dashed border-gray-300 bg-gray-50"
      />
      <button onClick={clear} className="mt-1 text-xs text-gray-500 hover:text-gray-700">Effacer</button>
    </div>
  )
}

const PortalPage: React.FC = () => {
  const { token } = useParams<{ token: string }>()
  const [data, setData] = useState<any>(null)
  const [quotes, setQuotes] = useState<any[]>([])
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(true)

  // Signature d'un devis
  const [signing, setSigning] = useState<any>(null)
  const [payingId, setPayingId] = useState<number | null>(null)

  // Paiement en ligne : crée la session chez la passerelle puis redirige.
  const payOnline = async (invoiceId: number) => {
    setPayingId(invoiceId)
    try {
      const r = await axios.post(`${API_BASE}/portal/${token}/invoices/${invoiceId}/pay/`,
        { return_url: window.location.href })
      window.location.href = r.data.pay_url
    } catch (e: any) {
      alert(e?.response?.data?.error || 'Le paiement en ligne est indisponible pour le moment.')
      setPayingId(null)
    }
  }
  const [signerName, setSignerName] = useState('')
  const [signature, setSignature] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [signMsg, setSignMsg] = useState<string | null>(null)
  const [signErr, setSignErr] = useState<string | null>(null)

  const loadQuotes = () => {
    axios.get(`${API_BASE}/portal/${token}/quotes/`).then((r) => setQuotes(r.data)).catch(() => {})
  }

  useEffect(() => {
    // axios "nu" : pas d'intercepteur d'auth (page publique)
    axios.get(`${API_BASE}/portal/${token}/`)
      .then((r) => { setData(r.data); loadQuotes() })
      .catch(() => setError(true))
      .finally(() => setLoading(false))
  }, [token])

  const submitSignature = () => {
    setSignErr(null)
    if (!signerName.trim()) { setSignErr('Veuillez saisir votre nom.'); return }
    if (!signature) { setSignErr('Veuillez signer dans le cadre.'); return }
    setSubmitting(true)
    axios.post(`${API_BASE}/portal/${token}/quotes/${signing.id}/accept/`, {
      signer_name: signerName, signature_data: signature,
    })
      .then((r) => {
        setSignMsg(r.data.message)
        setSigning(null); setSignerName(''); setSignature(null)
        loadQuotes()
      })
      .catch((e) => setSignErr(e?.response?.data?.error || 'Échec de la signature.'))
      .finally(() => setSubmitting(false))
  }

  if (loading) {
    return <div className="min-h-screen flex items-center justify-center bg-gray-50 text-gray-400">Chargement…</div>
  }

  if (error || !data) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gray-50 p-6">
        <div className="text-center max-w-sm">
          <AlertCircle className="h-12 w-12 text-red-400 mx-auto mb-3" />
          <h1 className="text-lg font-semibold text-gray-900 mb-1">Lien invalide ou expiré</h1>
          <p className="text-sm text-gray-500">
            Ce lien de portail client n'est plus valide. Contactez votre fournisseur pour en obtenir un nouveau.
          </p>
        </div>
      </div>
    )
  }

  const totalDue = parseFloat(data.total_due || 0)

  return (
    <div className="min-h-screen bg-gray-50">
      {/* En-tête société */}
      <header className="bg-white border-b border-gray-200">
        <div className="max-w-4xl mx-auto px-6 py-5 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-md bg-brand-600 flex items-center justify-center">
              <Building2 className="h-5 w-5 text-white" />
            </div>
            <div>
              <h1 className="font-bold text-gray-900">{data.company.name}</h1>
              <p className="text-xs text-gray-500">
                {[data.company.phone, data.company.email].filter(Boolean).join(' · ')}
              </p>
            </div>
          </div>
          <div className="text-right">
            <p className="text-xs text-gray-500">Espace client</p>
            <p className="font-medium text-gray-900">{data.client}</p>
          </div>
        </div>
      </header>

      <main className="max-w-4xl mx-auto px-6 py-8 space-y-6">
        {/* Encours */}
        <div className={`rounded-xl p-5 ${totalDue > 0 ? 'bg-red-50 border border-red-100' : 'bg-green-50 border border-green-100'}`}>
          <p className="text-sm text-gray-600">Montant restant dû</p>
          <p className={`text-3xl font-bold ${totalDue > 0 ? 'text-red-700' : 'text-green-700'}`}>
            {formatDT(totalDue)}
          </p>
        </div>

        {signMsg && (
          <div className="rounded-lg bg-green-50 border border-green-200 px-4 py-3 flex items-center gap-2 text-green-800">
            <CheckCircle2 className="h-5 w-5" /> <span className="text-sm">{signMsg}</span>
          </div>
        )}

        {/* Assistance : la raison pour laquelle un client rouvre son lien.
            Sans elle, le portail sert une fois puis s'oublie, et le standard
            continue de sonner. */}
        <PortalSupport token={token as string} />

        {/* Devis à signer */}
        {quotes.length > 0 && (
          <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
            <div className="px-5 py-4 border-b border-gray-100 flex items-center gap-2">
              <ClipboardCheck className="h-5 w-5 text-amber-600" />
              <h2 className="font-semibold text-gray-900">Vos devis ({quotes.length})</h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
                  <tr>
                    <th className="px-5 py-3">N°</th>
                    <th className="px-5 py-3">Date</th>
                    <th className="px-5 py-3">Statut</th>
                    <th className="px-5 py-3 text-right">Total</th>
                    <th className="px-5 py-3 text-right">PDF</th>
                    <th className="px-5 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {quotes.map((q: any) => {
                    const st = QUOTE_STATUS[q.status] || { label: q.status, cls: 'bg-gray-100 text-gray-600' }
                    return (
                      <tr key={q.id} className="hover:bg-gray-50">
                        <td className="px-5 py-3 font-medium text-gray-900">{q.number}</td>
                        <td className="px-5 py-3 whitespace-nowrap">{formatDate(q.date)}</td>
                        <td className="px-5 py-3">
                          <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${st.cls}`}>{st.label}</span>
                        </td>
                        <td className="px-5 py-3 text-right">{formatDT(q.total)}</td>
                        <td className="px-5 py-3 text-right">
                          <a href={`${API_BASE}/portal/${token}/quotes/${q.id}/pdf/`}
                            className="inline-flex items-center gap-1 text-brand-600 hover:text-brand-800" title="Voir le devis">
                            <Download className="h-4 w-4" />
                          </a>
                        </td>
                        <td className="px-5 py-3 text-right">
                          {q.signable ? (
                            <button onClick={() => { setSigning(q); setSignMsg(null) }}
                              className="inline-flex items-center gap-1 rounded-md bg-amber-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-600">
                              <PenLine className="h-3.5 w-3.5" /> Accepter &amp; signer
                            </button>
                          ) : q.signed ? (
                            <span className="text-xs text-gray-500">Signé{q.signer_name ? ` par ${q.signer_name}` : ''}</span>
                          ) : <span className="text-gray-300">—</span>}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Payer par virement : cible du QR de la facture PDF. */}
        {data.company.bank_rib && (
          <div className="bg-white rounded-xl border border-gray-200 p-5">
            <h2 className="font-semibold text-gray-900 mb-2">🏦 Payer par virement bancaire</h2>
            <div className="flex flex-wrap items-center gap-x-6 gap-y-1 text-sm text-gray-700">
              <span>Bénéficiaire : <strong>{data.company.name}</strong></span>
              {data.company.bank_name && <span>Banque : <strong>{data.company.bank_name}</strong></span>}
              <span className="inline-flex items-center gap-2">RIB : <strong className="font-mono">{data.company.bank_rib}</strong>
                <button
                  onClick={() => { navigator.clipboard.writeText(data.company.bank_rib); alert('RIB copié !') }}
                  className="rounded border border-gray-300 px-2 py-0.5 text-xs text-gray-600 hover:bg-gray-50"
                >Copier</button>
              </span>
            </div>
            <p className="mt-2 text-xs text-gray-400">Indiquez le numéro de facture en référence de votre virement.</p>
          </div>
        )}

        {/* Factures */}
        <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
          <div className="px-5 py-4 border-b border-gray-100 flex items-center gap-2">
            <FileText className="h-5 w-5 text-brand-600" />
            <h2 className="font-semibold text-gray-900">Vos factures ({data.invoices.length})</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
                <tr>
                  <th className="px-5 py-3">N°</th>
                  <th className="px-5 py-3">Date</th>
                  <th className="px-5 py-3">Statut</th>
                  <th className="px-5 py-3 text-right">Total</th>
                  <th className="px-5 py-3 text-right">Reste dû</th>
                  <th className="px-5 py-3 text-right">PDF</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {data.invoices.map((inv: any) => {
                  const st = STATUS_LABELS[inv.status] || { label: inv.status, cls: 'bg-gray-100 text-gray-600' }
                  return (
                    <tr key={inv.id} className="hover:bg-gray-50">
                      <td className="px-5 py-3 font-medium text-gray-900">{inv.number || '—'}</td>
                      <td className="px-5 py-3 whitespace-nowrap">{formatDate(inv.date)}</td>
                      <td className="px-5 py-3">
                        <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${st.cls}`}>{st.label}</span>
                      </td>
                      <td className="px-5 py-3 text-right">{formatDT(inv.total)}</td>
                      <td className={`px-5 py-3 text-right font-medium ${parseFloat(inv.remaining) > 0 ? 'text-red-600' : 'text-gray-400'}`}>
                        {formatDT(inv.remaining)}
                      </td>
                      <td className="px-5 py-3 text-right">
                        <span className="inline-flex items-center gap-3">
                          {/* Paiement en ligne : visible seulement si la passerelle de la société est configurée. */}
                          {data.online_payment && parseFloat(inv.remaining) > 0 && inv.status !== 'cancelled' && (
                            <button
                              onClick={() => payOnline(inv.id)}
                              disabled={payingId === inv.id}
                              className="inline-flex items-center gap-1 rounded-lg bg-green-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-green-700 disabled:opacity-60"
                            >
                              💳 {payingId === inv.id ? 'Redirection…' : 'Payer en ligne'}
                            </button>
                          )}
                          <a
                            href={`${API_BASE}/portal/${token}/invoices/${inv.id}/pdf/`}
                            className="inline-flex items-center gap-1 text-brand-600 hover:text-brand-800"
                            title="Télécharger le PDF"
                          >
                            <Download className="h-4 w-4" />
                          </a>
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* Contrats, interventions, pièces : les trois questions posées au
            standard entre deux factures. */}
        <PortalDossier token={token as string} />

        <p className="text-center text-xs text-gray-400">
          Espace client sécurisé — document généré par {data.company.name}.
        </p>
      </main>

      {/* Modal de signature */}
      {signing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-md rounded-xl bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-gray-100 px-5 py-4">
              <h3 className="font-semibold text-gray-900">Accepter le devis {signing.number}</h3>
              <button onClick={() => setSigning(null)} className="text-gray-400 hover:text-gray-600"><X className="h-5 w-5" /></button>
            </div>
            <div className="space-y-4 px-5 py-4">
              <p className="text-sm text-gray-600">
                En signant, vous acceptez le devis <strong>{signing.number}</strong> d'un montant de{' '}
                <strong>{formatDT(signing.total)}</strong>. Une facture sera émise.
              </p>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Votre nom *</label>
                <input value={signerName} onChange={(e) => setSignerName(e.target.value)}
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm" placeholder="Nom et prénom" />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Signature *</label>
                <SignaturePad onReady={setSignature} />
              </div>
              {signErr && <p className="text-sm text-red-600">{signErr}</p>}
            </div>
            <div className="flex justify-end gap-2 border-t border-gray-100 px-5 py-4">
              <button onClick={() => setSigning(null)} className="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50">Annuler</button>
              <button onClick={submitSignature} disabled={submitting}
                className="inline-flex items-center gap-1 rounded-md bg-amber-500 px-4 py-2 text-sm font-medium text-white hover:bg-amber-600 disabled:opacity-60">
                <PenLine className="h-4 w-4" /> {submitting ? 'Envoi…' : 'Signer et accepter'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default PortalPage
