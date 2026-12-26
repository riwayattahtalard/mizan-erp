import React from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { ArrowLeft, FileSignature, KeyRound, PlugZap, Save, ShieldCheck, Trash, Upload } from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import FeatureGate from '../../../components/common/FeatureGate'
import { FEATURES } from '../../../config/features'
import { formatDate } from '../../../utils/date'
import { FormSection } from './ui'

const errorMessage = (error: any, fallback: string) =>
  error?.response?.data?.error || error?.response?.data?.detail || fallback

const LEVELS = [
  { value: 'B', label: 'XAdES-B — exigé par TTN' },
  { value: 'T', label: 'XAdES-T — + horodatage' },
  { value: 'LT', label: 'XAdES-LT — + preuves de révocation' },
  { value: 'LTA', label: 'XAdES-LTA — + horodatage d’archive (10 ans)' },
]

const selectClass = 'w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800'

/** Paramètres El Fatoora de la société courante (réservés aux administrateurs). */
const EInvoiceSettings: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { data: config, isLoading } = useQuery({
    queryKey: ['einvoice-config'],
    queryFn: () => apiService.getEInvoiceConfig(),
  })
  const [form, setForm] = React.useState<Record<string, any>>({})
  const [secrets, setSecrets] = React.useState({ ttn_password: '', tsa_password: '', digigo_client_secret: '', digigo_jwt_certificate: '' })
  const [p12, setP12] = React.useState<{ file: File | null; password: string }>({ file: null, password: '' })

  React.useEffect(() => {
    if (config) {
      setForm({
        is_enabled: config.is_enabled, environment: config.environment, ttn_login: config.ttn_login,
        ttn_endpoint: config.ttn_endpoint, signer_role: config.signer_role,
        signature_level: config.signature_level, archive_level: config.archive_level,
        tsa_url: config.tsa_url, tsa_username: config.tsa_username, tsa_provider: config.tsa_provider,
        signer_type: config.signer_type, digigo_base_url: config.digigo_base_url,
        digigo_client_id: config.digigo_client_id, digigo_credential_id: config.digigo_credential_id,
        digigo_redirect_uri: config.digigo_redirect_uri || `${window.location.origin}/billing/einvoice/digigo`,
      })
    }
  }, [config])

  const onSaved = (data: any) => {
    queryClient.setQueryData(['einvoice-config'], data)
    queryClient.invalidateQueries({ queryKey: ['einvoice'] })
  }

  const save = useMutation({
    mutationFn: () => apiService.updateEInvoiceConfig({
      ...form,
      ...Object.fromEntries(Object.entries(secrets).filter(([, value]) => value)),
    }),
    onSuccess: (data: any) => {
      onSaved(data)
      setSecrets({ ttn_password: '', tsa_password: '', digigo_client_secret: '', digigo_jwt_certificate: '' })
      toast.success(t('common.saved', 'Enregistré'))
    },
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  const upload = useMutation({
    mutationFn: () => apiService.uploadEInvoiceCertificate(p12.file as File, p12.password),
    onSuccess: (data: any) => {
      onSaved(data)
      setP12({ file: null, password: '' })
      toast.success(t('billing.einvoice.certificateInstalled', 'Certificat installé'))
      ;(data.warnings || []).forEach((w: string) => toast(w, { icon: '⚠️', duration: 8000 }))
    },
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  const demo = useMutation({
    mutationFn: () => apiService.generateEInvoiceDemoCertificate(),
    onSuccess: (data: any) => { onSaved(data); toast.success(t('billing.einvoice.demoGenerated', 'Certificat de démonstration généré')) },
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  const remove = useMutation({
    mutationFn: () => apiService.deleteEInvoiceCertificate(),
    onSuccess: (data: any) => { onSaved(data); toast.success(t('billing.einvoice.certificateRemoved', 'Certificat retiré')) },
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  const connection = useMutation({
    mutationFn: () => apiService.testEInvoiceConnection(),
    onSuccess: () => toast.success(t('billing.einvoice.connectionOk', 'Connexion à TTN réussie')),
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  if (isLoading || !config) {
    return <div className="flex h-64 items-center justify-center"><LoadingSpinner size="lg" /></div>
  }

  const set = (name: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [name]: e.target.type === 'checkbox' ? (e.target as HTMLInputElement).checked : e.target.value })
  const cert = config.certificate
  const expiresSoon = cert.not_after && new Date(cert.not_after).getTime() - Date.now() < 30 * 86400_000

  return (
    <FeatureGate feature={FEATURES.billing.teif}>
      <div className="space-y-6">
        <div className="flex items-center gap-3">
          <Link to="/billing/settings"><Button variant="outline"><ArrowLeft className="h-4 w-4" /></Button></Link>
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100">
              {t('billing.einvoice.settingsTitle', 'Facture électronique — El Fatoora')}
            </h1>
            <p className="text-sm text-gray-600 dark:text-gray-400">
              {t('billing.einvoice.settingsSubtitle', 'Signature XAdES des factures et dépôt sur la plateforme TTN')}
            </p>
          </div>
        </div>

        <FormSection icon={ShieldCheck} title={t('billing.einvoice.activation', 'Activation et plateforme')} accent="purple">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <label className="flex items-center gap-2 text-sm md:col-span-2">
              <input type="checkbox" checked={!!form.is_enabled} onChange={set('is_enabled')} />
              {t('billing.einvoice.enable', 'Activer la facture électronique pour cette société')}
            </label>
            <div>
              <label className="mb-1 block text-sm font-medium">{t('billing.einvoice.environment', 'Environnement')}</label>
              <select className={selectClass} value={form.environment || ''} onChange={set('environment')}>
                <option value="simulation">{t('billing.einvoice.envSimulation', 'Simulation (aucun envoi)')}</option>
                <option value="test">{t('billing.einvoice.envTest', 'Pré-production TTN')}</option>
                <option value="production">{t('billing.einvoice.envProduction', 'Production TTN')}</option>
              </select>
            </div>
            <Input label={t('billing.einvoice.endpoint', 'Adresse du service (optionnel)')} value={form.ttn_endpoint || ''}
              onChange={set('ttn_endpoint')} placeholder="https://…/ElfatouraServices/EfactService" />
            <Input label={t('billing.einvoice.ttnLogin', 'Identifiant TTN')} value={form.ttn_login || ''}
              onChange={set('ttn_login')} autoComplete="off" />
            <Input label={t('billing.einvoice.ttnPassword', 'Mot de passe TTN')} type="password" value={secrets.ttn_password}
              onChange={(e) => setSecrets({ ...secrets, ttn_password: e.target.value })} autoComplete="new-password"
              placeholder={config.ttn_password_set ? '••••••••' : ''} />
          </div>
        </FormSection>

        <FormSection icon={KeyRound} title={t('billing.einvoice.certificate', 'Certificat de signature')} accent="green"
          description={t('billing.einvoice.certificateHelp', 'Certificat TunTrust de la société (.p12 / .pfx). Stocké chiffré ; la clé ne quitte jamais le serveur.')}>
          <div className="mb-4 max-w-md">
            <label className="mb-1 block text-sm font-medium">{t('billing.einvoice.signerType', 'Mode de signature')}</label>
            <select className={selectClass} value={form.signer_type || 'pkcs12'} onChange={set('signer_type')}>
              <option value="pkcs12">{t('billing.einvoice.signerP12', 'Certificat .p12 sur le serveur (cachet, dépôt en lot)')}</option>
              <option value="pkcs11">{t('billing.einvoice.signerHsm', 'HSM / jeton PKCS#11 sur le serveur')}</option>
              <option value="digigo">{t('billing.einvoice.signerDigigo', 'DigiGo — signature à distance TunTrust (OTP)')}</option>
            </select>
          </div>
          {form.signer_type === 'digigo' && (
            <div className="mb-6 grid grid-cols-1 gap-4 rounded-lg border border-purple-200 p-4 md:grid-cols-2 dark:border-purple-500/30">
              <p className="text-xs text-gray-600 md:col-span-2 dark:text-gray-400">
                {t('billing.einvoice.digigoHelp', 'Identifiants d’intégrateur remis par TunTrust (convention DigiGo). L’URL de retour doit être enregistrée à l’identique chez TunTrust.')}
              </p>
              <Input label="clientId" value={form.digigo_client_id || ''} onChange={set('digigo_client_id')} autoComplete="off" />
              <Input label={t('billing.einvoice.digigoSecret', 'Secret intégrateur')} type="password"
                value={secrets.digigo_client_secret} autoComplete="new-password"
                placeholder={config.digigo_client_secret_set ? '••••••••' : ''}
                onChange={(e) => setSecrets({ ...secrets, digigo_client_secret: e.target.value })} />
              <Input label={t('billing.einvoice.digigoCredential', 'E-mail DigiGo du signataire')} type="email"
                value={form.digigo_credential_id || ''} onChange={set('digigo_credential_id')} />
              <Input label={t('billing.einvoice.digigoRedirectUri', 'URL de retour')} value={form.digigo_redirect_uri || ''}
                onChange={set('digigo_redirect_uri')} />
              <Input label={t('billing.einvoice.digigoBaseUrl', 'Adresse DigiGo (optionnel)')} value={form.digigo_base_url || ''}
                onChange={set('digigo_base_url')} placeholder="https://digigo.tuntrust.tn/tunsign-proxy-webapp" />
              <div className="md:col-span-2">
                <label className="mb-1 block text-sm font-medium">
                  {t('billing.einvoice.digigoJwtCert', 'Certificat de vérification des jetons (PEM)')}
                  {config.digigo_jwt_certificate_set && <span className="ml-2 text-xs text-green-600">✓</span>}
                </label>
                <textarea rows={3} className={`${selectClass} font-mono text-xs`} value={secrets.digigo_jwt_certificate}
                  placeholder="-----BEGIN CERTIFICATE-----"
                  onChange={(e) => setSecrets({ ...secrets, digigo_jwt_certificate: e.target.value })} />
              </div>
            </div>
          )}
          {form.signer_type !== 'digigo' && (cert.installed ? (
            <div className="space-y-2 text-sm">
              <p><span className="text-gray-500">{t('billing.einvoice.holder', 'Titulaire')} :</span> {cert.subject}</p>
              <p><span className="text-gray-500">{t('billing.einvoice.issuer', 'Émetteur')} :</span> {cert.issuer}</p>
              <p className={expiresSoon ? 'font-semibold text-red-600' : ''}>
                <span className="text-gray-500">{t('billing.einvoice.validity', 'Validité')} :</span>{' '}
                {formatDate(cert.not_before)} → {formatDate(cert.not_after)}
              </p>
              <p className="break-all font-mono text-xs text-gray-400">SHA-256 {cert.fingerprint_sha256}</p>
              {cert.is_demo && (
                <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800">
                  {t('billing.einvoice.demoWarning', 'Certificat de démonstration : valable uniquement en simulation.')}
                </p>
              )}
              <Button variant="outline" className="text-red-600" onClick={() => {
                if (window.confirm(t('billing.einvoice.confirmRemove', 'Retirer le certificat ? Les factures ne pourront plus être signées.'))) remove.mutate()
              }}>
                <Trash className="mr-2 h-4 w-4" />{t('billing.einvoice.removeCertificate', 'Retirer le certificat')}
              </Button>
            </div>
          ) : (
            <p className="mb-3 text-sm text-gray-600">{t('billing.einvoice.noCertificate', 'Aucun certificat installé.')}</p>
          ))}
          {form.signer_type === 'pkcs12' && (
          <div className="mt-4 grid grid-cols-1 items-end gap-3 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-sm font-medium">{t('billing.einvoice.p12File', 'Fichier .p12 / .pfx')}</label>
              <input type="file" accept=".p12,.pfx,application/x-pkcs12" className="text-sm"
                onChange={(e) => setP12({ ...p12, file: e.target.files?.[0] || null })} />
            </div>
            <Input label={t('billing.einvoice.p12Password', 'Mot de passe du certificat')} type="password" value={p12.password}
              onChange={(e) => setP12({ ...p12, password: e.target.value })} autoComplete="new-password" />
            <Button variant="primary" onClick={() => upload.mutate()} disabled={!p12.file || upload.isPending}>
              <Upload className="mr-2 h-4 w-4" />{t('billing.einvoice.install', 'Installer')}
            </Button>
          </div>
          )}
          {form.environment === 'simulation' && config.environment === 'simulation' && (
            <Button variant="outline" className="mt-3" onClick={() => demo.mutate()} disabled={demo.isPending}>
              {t('billing.einvoice.generateDemo', 'Générer un certificat de démonstration')}
            </Button>
          )}
          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            <Input label={t('billing.einvoice.signerRole', 'Qualité du signataire')} value={form.signer_role || ''}
              onChange={set('signer_role')} placeholder="Gérant" />
          </div>
        </FormSection>

        <FormSection icon={ShieldCheck} title={t('billing.einvoice.levels', 'Niveaux de signature et archivage')} accent="blue"
          description={t('billing.einvoice.levelsHelp', 'TTN exige XAdES-B au dépôt. Une copie d’archive LT/LTA reste vérifiable dix ans, après l’expiration des certificats.')}>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-sm font-medium">{t('billing.einvoice.depositLevel', 'Niveau déposé')}</label>
              <select className={selectClass} value={form.signature_level || 'B'} onChange={set('signature_level')}>
                {LEVELS.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">{t('billing.einvoice.archiveLevel', 'Copie d’archive')}</label>
              <select className={selectClass} value={form.archive_level || 'B'} onChange={set('archive_level')}>
                {LEVELS.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">{t('billing.einvoice.tsaProvider', 'Service d’horodatage')}</label>
              <select className={selectClass} value={form.tsa_provider || 'rfc3161'} onChange={set('tsa_provider')}>
                <option value="rfc3161">{t('billing.einvoice.tsaRfc', 'Autorité RFC 3161 (Tunstamp…)')}</option>
                <option value="digigo">{t('billing.einvoice.tsaDigigo', 'Horodatage DigiGo (identifiants ci-dessus)')}</option>
              </select>
            </div>
            <Input label={t('billing.einvoice.tsaUrl', 'Autorité d’horodatage (Tunstamp)')} value={form.tsa_url || ''}
              onChange={set('tsa_url')} placeholder="https://…" />
            <Input label={t('billing.einvoice.tsaUser', 'Identifiant TSA')} value={form.tsa_username || ''}
              onChange={set('tsa_username')} autoComplete="off" />
            <Input label={t('billing.einvoice.tsaPassword', 'Mot de passe TSA')} type="password" value={secrets.tsa_password}
              onChange={(e) => setSecrets({ ...secrets, tsa_password: e.target.value })} autoComplete="new-password"
              placeholder={config.tsa_password_set ? '••••••••' : ''} />
          </div>
        </FormSection>

        <DocumentSigningTool canSign={cert.installed && config.signer_type !== 'digigo'} />

        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => connection.mutate()}
            disabled={connection.isPending || !config.is_enabled || config.environment === 'simulation'}>
            <PlugZap className="mr-2 h-4 w-4" />{t('billing.einvoice.testConnection', 'Tester la connexion TTN')}
          </Button>
          <Button variant="primary" onClick={() => save.mutate()} disabled={save.isPending}>
            <Save className="mr-2 h-4 w-4" />{t('common.save')}
          </Button>
        </div>
      </div>
    </FeatureGate>
  )
}

/** Signature (CAdES / ASiC-S) et vérification (PAdES, ASiC, XAdES, CAdES) de documents quelconques. */
const DocumentSigningTool: React.FC<{ canSign: boolean }> = ({ canSign }) => {
  const { t } = useTranslation()
  const [toSign, setToSign] = React.useState<File | null>(null)
  const [format, setFormat] = React.useState<'asic' | 'cades'>('asic')
  const [toVerify, setToVerify] = React.useState<File | null>(null)
  const [detached, setDetached] = React.useState<File | null>(null)
  const [result, setResult] = React.useState<any>(null)

  const sign = useMutation({
    mutationFn: () => apiService.signDocument(toSign as File, format),
    onSuccess: () => toast.success(t('billing.einvoice.documentSigned', 'Document signé')),
    onError: async (error: any) => {
      const blob = error?.response?.data
      const text = blob instanceof Blob ? await blob.text() : ''
      let message = ''
      try { message = JSON.parse(text).error } catch { message = '' }
      toast.error(message || t('errors.generic'))
    },
  })
  const verify = useMutation({
    mutationFn: () => apiService.verifySignedDocument(toVerify as File, detached),
    onSuccess: (data: any) => setResult(data),
    onError: (error: any) => toast.error(errorMessage(error, t('errors.generic'))),
  })

  return (
    <FormSection icon={FileSignature} title={t('billing.einvoice.documentsTitle', 'Signer ou vérifier un document')} accent="gray"
      description={t('billing.einvoice.documentsHelp', 'Contrats, bons de commande… signés avec le certificat de la société (CAdES ou conteneur ASiC-S). Vérification de tout document signé : PDF (PAdES), ASiC, XML (XAdES) ou document + .p7s.')}>
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <div className="space-y-3">
          <p className="text-sm font-medium">{t('billing.einvoice.signADocument', 'Signer')}</p>
          <input type="file" className="text-sm" onChange={(e) => setToSign(e.target.files?.[0] || null)} />
          <select className={selectClass} value={format} onChange={(e) => setFormat(e.target.value as 'asic' | 'cades')}>
            <option value="asic">{t('billing.einvoice.formatAsic', 'Conteneur ASiC-S (.asics) — document + signature')}</option>
            <option value="cades">{t('billing.einvoice.formatCades', 'Signature CAdES détachée (.p7s)')}</option>
          </select>
          <Button variant="primary" onClick={() => sign.mutate()} disabled={!canSign || !toSign || sign.isPending}>
            <FileSignature className="mr-2 h-4 w-4" />{t('billing.einvoice.signAction', 'Signer et télécharger')}
          </Button>
          {!canSign && (
            <p className="text-xs text-gray-500">{t('billing.einvoice.signNeedsCert', 'Nécessite un certificat installé sur le serveur (.p12 ou HSM).')}</p>
          )}
        </div>
        <div className="space-y-3">
          <p className="text-sm font-medium">{t('billing.einvoice.verifyADocument', 'Vérifier')}</p>
          <input type="file" className="text-sm" onChange={(e) => { setToVerify(e.target.files?.[0] || null); setResult(null) }} />
          <label className="block text-xs text-gray-500">
            {t('billing.einvoice.detachedSignature', 'Signature .p7s séparée (optionnel)')}
            <input type="file" accept=".p7s,.p7m" className="mt-1 block text-sm" onChange={(e) => setDetached(e.target.files?.[0] || null)} />
          </label>
          <Button variant="outline" onClick={() => verify.mutate()} disabled={!toVerify || verify.isPending}>
            <ShieldCheck className="mr-2 h-4 w-4" />{t('billing.einvoice.verifyAction', 'Vérifier')}
          </Button>
          {result && (
            <div className={`rounded-md px-3 py-2 text-sm ${result.valid ? 'bg-green-50 text-green-800' : 'bg-red-50 text-red-800'}`}>
              <p className="font-semibold">
                {result.format}{result.level ? `-${result.level}` : ''} : {result.valid
                  ? t('billing.einvoice.valid', 'signature valide')
                  : t('billing.einvoice.invalid', 'signature invalide')}
              </p>
              {result.signer && <p className="text-xs">{result.signer}</p>}
              {result.signing_time && <p className="text-xs">{formatDate(result.signing_time)}</p>}
              {(result.errors || []).map((e: string) => <p key={e} className="text-xs">• {e}</p>)}
            </div>
          )}
        </div>
      </div>
    </FormSection>
  )
}

export default EInvoiceSettings
