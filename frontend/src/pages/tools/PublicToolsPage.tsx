import React, { useEffect, useMemo, useState } from 'react'
import { Calculator, Percent, BadgeCheck, XCircle, CheckCircle2 } from 'lucide-react'

// Page PUBLIQUE d'outils gratuits (acquisition SEO, sans authentification) :
// calculateur TVA, calculateur de retenue à la source, vérificateur de
// matricule fiscal. 100 % côté client — aucune donnée envoyée au serveur.

const fmt = (n: number) =>
  `${n.toLocaleString('fr-TN', { minimumFractionDigits: 3, maximumFractionDigits: 3 })} DT`

const VAT_RATES = [19, 13, 7] as const
const RS_RATES = [
  { value: 1, label: '1 % — acquisitions ≥ 1 000 DT (IS 15 %)' },
  { value: 1.5, label: '1,5 % — acquisitions ≥ 1 000 DT (IS autre taux)' },
  { value: 3, label: '3 % — honoraires (régime réel)' },
  { value: 10, label: '10 % — honoraires (autres cas), loyers' },
  { value: 5, label: '5 % — loyers d\'hôtels' },
]

const PublicToolsPage: React.FC = () => {
  useEffect(() => { document.title = 'Outils fiscaux tunisiens gratuits — TVA, retenue à la source, matricule fiscal' }, [])

  // --- Calculateur TVA -----------------------------------------------------
  const [vatRate, setVatRate] = useState<number>(19)
  const [vatMode, setVatMode] = useState<'ht' | 'ttc'>('ht')
  const [vatInput, setVatInput] = useState('')
  const [stamp, setStamp] = useState(true) // timbre fiscal 1,000 DT (factures)
  const vat = useMemo(() => {
    const v = parseFloat(vatInput.replace(',', '.'))
    if (!Number.isFinite(v) || v <= 0) return null
    const ht = vatMode === 'ht' ? v : v / (1 + vatRate / 100)
    const tva = ht * (vatRate / 100)
    const timbre = stamp ? 1 : 0
    return { ht, tva, timbre, ttc: ht + tva + timbre }
  }, [vatInput, vatMode, vatRate, stamp])

  // --- Calculateur de retenue à la source ----------------------------------
  const [rsRate, setRsRate] = useState<number>(1.5)
  const [rsInput, setRsInput] = useState('')
  const rs = useMemo(() => {
    const v = parseFloat(rsInput.replace(',', '.'))
    if (!Number.isFinite(v) || v <= 0) return null
    const retenue = v * (rsRate / 100)
    return { retenue, net: v - retenue }
  }, [rsInput, rsRate])

  // --- Vérificateur de matricule fiscal -------------------------------------
  const [mf, setMf] = useState('')
  const mfCheck = useMemo(() => {
    const raw = mf.trim()
    if (!raw) return null
    const compact = raw.replace(/[^0-9A-Za-z]/g, '').toUpperCase()
    // Format court : 7 chiffres + clé (ex. 1234567X) — celui exigé par TEJ.
    const short = /^(\d{7})([A-Z])$/.exec(compact)
    // Format complet : 7 chiffres + clé + code TVA + catégorie + n° étab. (13 c.)
    const full = /^(\d{7})([A-Z])([ABDNP])([MCPNE])(\d{3})$/.exec(compact)
    if (full) {
      return {
        ok: true,
        normalized: `${full[1]}/${full[2]}/${full[4]}/${full[5]}`,
        tej: `${full[1]}${full[2]}`,
        detail: `Clé ${full[2]} · code TVA ${full[3]} · catégorie ${full[4]} · établissement ${full[5]}`,
      }
    }
    if (short) {
      return { ok: true, normalized: `${short[1]}${short[2]}`, tej: `${short[1]}${short[2]}`,
               detail: 'Format court valide (7 chiffres + clé) — celui attendu par la plateforme TEJ.' }
    }
    return { ok: false, normalized: '', tej: '',
             detail: 'Format attendu : 7 chiffres + lettre clé (ex. 1234567X), ou complet 1234567X/A/M/000.' }
  }, [mf])

  return (
    <div className="min-h-screen bg-gray-50 py-10 px-4">
      <div className="mx-auto max-w-3xl space-y-8">
        <header className="text-center">
          <h1 className="text-3xl font-bold text-gray-900">Outils fiscaux tunisiens gratuits</h1>
          <p className="mt-2 text-gray-500">
            Calculateur TVA, retenue à la source et vérificateur de matricule fiscal — gratuits,
            sans inscription. Vos données ne quittent pas votre navigateur.
          </p>
        </header>

        {/* Calculateur TVA */}
        <section className="rounded-2xl bg-white p-6 shadow-sm border border-gray-200">
          <h2 className="flex items-center gap-2 text-lg font-semibold text-gray-900">
            <Calculator className="h-5 w-5 text-brand-600" /> Calculateur TVA (HT ⇄ TTC)
          </h2>
          <div className="mt-4 flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1 text-xs text-gray-600">
              Montant
              <input value={vatInput} onChange={(e) => setVatInput(e.target.value)} placeholder="1000"
                className="w-36 rounded-lg border border-gray-300 px-3 py-2 text-sm" />
            </label>
            <label className="flex flex-col gap-1 text-xs text-gray-600">
              Ce montant est
              <select value={vatMode} onChange={(e) => setVatMode(e.target.value as any)}
                className="rounded-lg border border-gray-300 px-3 py-2 text-sm">
                <option value="ht">Hors taxes (HT)</option>
                <option value="ttc">Toutes taxes (TTC)</option>
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-gray-600">
              Taux de TVA
              <select value={vatRate} onChange={(e) => setVatRate(Number(e.target.value))}
                className="rounded-lg border border-gray-300 px-3 py-2 text-sm">
                {VAT_RATES.map((r) => <option key={r} value={r}>{r} %</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2 pb-2 text-xs text-gray-600">
              <input type="checkbox" checked={stamp} onChange={(e) => setStamp(e.target.checked)} />
              Timbre fiscal (1,000 DT)
            </label>
          </div>
          {vat && (
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Result label="HT" value={fmt(vat.ht)} />
              <Result label={`TVA ${vatRate} %`} value={fmt(vat.tva)} />
              <Result label="Timbre" value={fmt(vat.timbre)} />
              <Result label="TTC" value={fmt(vat.ttc)} strong />
            </div>
          )}
        </section>

        {/* Calculateur RS */}
        <section className="rounded-2xl bg-white p-6 shadow-sm border border-gray-200">
          <h2 className="flex items-center gap-2 text-lg font-semibold text-gray-900">
            <Percent className="h-5 w-5 text-brand-600" /> Calculateur de retenue à la source
          </h2>
          <p className="mt-1 text-xs text-gray-400">
            La retenue se calcule sur le montant TTC. Taux usuels à titre indicatif — vérifiez votre cas auprès de votre comptable.
          </p>
          <div className="mt-4 flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1 text-xs text-gray-600">
              Montant TTC de la facture
              <input value={rsInput} onChange={(e) => setRsInput(e.target.value)} placeholder="1190"
                className="w-36 rounded-lg border border-gray-300 px-3 py-2 text-sm" />
            </label>
            <label className="flex flex-col gap-1 text-xs text-gray-600">
              Taux de retenue
              <select value={rsRate} onChange={(e) => setRsRate(Number(e.target.value))}
                className="max-w-xs rounded-lg border border-gray-300 px-3 py-2 text-sm">
                {RS_RATES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
              </select>
            </label>
          </div>
          {rs && (
            <div className="mt-4 grid grid-cols-2 gap-3">
              <Result label={`Retenue (${rsRate} %)`} value={fmt(rs.retenue)} />
              <Result label="Net à payer au fournisseur" value={fmt(rs.net)} strong />
            </div>
          )}
        </section>

        {/* Vérificateur de matricule fiscal */}
        <section className="rounded-2xl bg-white p-6 shadow-sm border border-gray-200">
          <h2 className="flex items-center gap-2 text-lg font-semibold text-gray-900">
            <BadgeCheck className="h-5 w-5 text-brand-600" /> Vérificateur de matricule fiscal
          </h2>
          <p className="mt-1 text-xs text-gray-400">
            Contrôle le format (court « 1234567X » ou complet « 1234567X/A/M/000 ») et donne
            la forme attendue par la plateforme TEJ.
          </p>
          <input value={mf} onChange={(e) => setMf(e.target.value)} placeholder="1234567X/A/M/000"
            className="mt-4 w-full max-w-sm rounded-lg border border-gray-300 px-3 py-2 text-sm font-mono" />
          {mfCheck && (
            <div className={`mt-3 flex items-start gap-2 rounded-lg px-4 py-3 text-sm ${
              mfCheck.ok ? 'bg-green-50 text-green-800' : 'bg-red-50 text-red-700'}`}>
              {mfCheck.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0" />}
              <div>
                {mfCheck.ok ? (
                  <>
                    <p className="font-medium">Format valide ✓</p>
                    <p className="text-xs">{mfCheck.detail}</p>
                    <p className="mt-1 text-xs">Format TEJ : <strong className="font-mono">{mfCheck.tej}</strong></p>
                  </>
                ) : (
                  <p>{mfCheck.detail}</p>
                )}
              </div>
            </div>
          )}
        </section>

        <footer className="text-center text-xs text-gray-400">
          Outils fournis à titre indicatif, sans valeur d'avis fiscal. © Mizan — gestion, facturation
          conforme (TEJ, TEIF) et CRM pour les entreprises tunisiennes.
        </footer>
      </div>
    </div>
  )
}

const Result: React.FC<{ label: string; value: string; strong?: boolean }> = ({ label, value, strong }) => (
  <div className={`rounded-lg border px-3 py-2 ${strong ? 'border-brand-200 bg-brand-50' : 'border-gray-200 bg-gray-50'}`}>
    <div className="text-[11px] text-gray-500">{label}</div>
    <div className={`tabular-nums ${strong ? 'text-lg font-bold text-brand-700' : 'font-semibold text-gray-800'}`}>{value}</div>
  </div>
)

export default PublicToolsPage
