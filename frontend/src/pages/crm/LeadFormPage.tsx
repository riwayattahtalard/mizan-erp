import React, { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import axios from 'axios'
import { Send, CheckCircle2, Building2 } from 'lucide-react'

// Page PUBLIQUE de capture de leads (sans authentification) : le prospect
// remplit le formulaire, une opportunité arrive dans le pipeline CRM.
const API_BASE = (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1'

const LeadFormPage: React.FC = () => {
  const { token } = useParams<{ token: string }>()
  const [meta, setMeta] = useState<{ title: string; company: string } | null>(null)
  const [notFound, setNotFound] = useState(false)
  const [form, setForm] = useState({ name: '', company_name: '', email: '', phone: '', message: '' })
  const [sending, setSending] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    // axios "nu" : pas d'intercepteur d'auth (page publique)
    axios.get(`${API_BASE}/crm/lead-form/${token}/`)
      .then((r) => setMeta(r.data))
      .catch(() => setNotFound(true))
  }, [token])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSending(true)
    setError('')
    try {
      await axios.post(`${API_BASE}/crm/lead-form/${token}/submit/`, form)
      setDone(true)
    } catch (err: any) {
      setError(err?.response?.data?.error || 'Une erreur est survenue. Réessayez.')
    } finally {
      setSending(false)
    }
  }

  if (notFound) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gray-50 p-4">
        <p className="text-gray-500">Ce formulaire n'existe pas ou n'est plus actif.</p>
      </div>
    )
  }
  if (!meta) {
    return <div className="min-h-screen flex items-center justify-center bg-gray-50"><p className="text-gray-400">Chargement…</p></div>
  }

  return (
    <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
      <div className="w-full max-w-lg rounded-2xl bg-white shadow-lg p-8">
        <div className="flex items-center gap-2 text-brand-600 mb-1">
          <Building2 className="w-5 h-5" />
          <span className="text-sm font-medium">{meta.company}</span>
        </div>
        <h1 className="text-2xl font-bold text-gray-900 mb-6">{meta.title}</h1>

        {done ? (
          <div className="text-center py-10">
            <CheckCircle2 className="w-14 h-14 text-green-500 mx-auto mb-3" />
            <p className="text-lg font-semibold text-gray-900">Merci !</p>
            <p className="text-gray-500">Votre demande a bien été transmise. Nous vous recontactons rapidement.</p>
          </div>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <Field label="Votre nom *">
              <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })}
                className="w-full rounded-lg border border-gray-300 px-3 py-2.5 focus:border-brand-500 focus:outline-none" />
            </Field>
            <Field label="Société (facultatif)">
              <input value={form.company_name} onChange={(e) => setForm({ ...form, company_name: e.target.value })}
                className="w-full rounded-lg border border-gray-300 px-3 py-2.5 focus:border-brand-500 focus:outline-none" />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Email">
                <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2.5 focus:border-brand-500 focus:outline-none" />
              </Field>
              <Field label="Téléphone">
                <input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2.5 focus:border-brand-500 focus:outline-none" />
              </Field>
            </div>
            <Field label="Votre besoin">
              <textarea rows={4} value={form.message} onChange={(e) => setForm({ ...form, message: e.target.value })}
                placeholder="Décrivez votre demande…"
                className="w-full rounded-lg border border-gray-300 px-3 py-2.5 focus:border-brand-500 focus:outline-none" />
            </Field>
            <p className="text-xs text-gray-400">* requis — indiquez au moins un email ou un téléphone pour qu'on puisse vous répondre.</p>
            {error && <p className="text-sm text-red-600">{error}</p>}
            <button type="submit" disabled={sending || !form.name.trim() || (!form.email.trim() && !form.phone.trim())}
              className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 py-3 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
              <Send className="w-4 h-4" /> {sending ? 'Envoi…' : 'Envoyer ma demande'}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}

const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <label className="block">
    <span className="block text-sm font-medium text-gray-700 mb-1">{label}</span>
    {children}
  </label>
)

export default LeadFormPage
