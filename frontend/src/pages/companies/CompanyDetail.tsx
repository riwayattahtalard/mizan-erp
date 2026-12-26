import React, { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, Link, useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { ArrowLeft, Edit, Trash2, Phone, Mail, Globe, FileText, CreditCard, Building2 } from 'lucide-react'

import { Currency } from '../../types/company'
import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

const CompanyDetail: React.FC = () => {
  const { t } = useTranslation()
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [logoUrl, setLogoUrl] = useState<string | null>(null)

  const { data: company, isLoading, error } = useQuery({
    queryKey: ['company', id],
    queryFn: () => apiService.getCompany(Number(id)),
    enabled: Boolean(id),
  })

  const { data: currencies = [] } = useQuery<Currency[]>({
    queryKey: ['currencies'],
    queryFn: () => apiService.getCurrencies(),
    staleTime: 60 * 60 * 1000,
  })
  const currency = currencies.find((c) => c.id === company?.default_currency)

  // Logo is JWT-protected media — fetch it as an authenticated blob.
  useEffect(() => {
    let objectUrl: string | null = null
    let cancelled = false
    const raw = (company as any)?.logo
    if (raw && typeof raw === 'string') {
      let path: string
      try { path = new URL(raw).pathname } catch { path = raw.startsWith('/') ? raw : `/${raw}` }
      apiService.fetchProtectedMedia(`/api/v1${path}`)
        .then((url) => { if (cancelled) { URL.revokeObjectURL(url); return } objectUrl = url; setLogoUrl(url) })
        .catch(() => setLogoUrl(null))
    } else {
      setLogoUrl(null)
    }
    return () => { cancelled = true; if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [(company as any)?.logo])

  const deleteMutation = useMutation({
    mutationFn: () => apiService.deleteCompany(Number(id)),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['companies'] })
      toast.success(t('companies.messages.deleteSuccess'))
      navigate('/companies')
    },
    onError: (error: any) => {
      console.error('Error deleting company:', error)
      toast.error(error.response?.data?.message || t('companies.errors.deleteFailed'))
    }
  })

  const handleDelete = () => {
    if (company && window.confirm(t('companies.confirmDelete', { name: company.name }))) {
      deleteMutation.mutate()
    }
  }

  if (isLoading) {
    return <div className="flex justify-center items-center h-64"><LoadingSpinner size="lg" /></div>
  }

  if (error || !company) {
    return (
      <div className="text-center py-12">
        <p className="text-red-600">{t('companies.errors.notFound')}</p>
        <Link to="/companies"><Button variant="outline" className="mt-4">{t('common.back')}</Button></Link>
      </div>
    )
  }

  const Field: React.FC<{ label: string; value?: React.ReactNode }> = ({ label, value }) => (
    <div>
      <label className="block text-sm font-medium text-gray-500 mb-0.5">{label}</label>
      <p className="text-gray-900">{value || '—'}</p>
    </div>
  )

  const addressParts = [company.street, company.street2, company.zip_code, company.city, company.state]
    .filter(Boolean)

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-4">
          <Button variant="outline" onClick={() => navigate('/companies')} className="flex items-center">
            <ArrowLeft className="h-4 w-4 mr-2" />{t('common.back')}
          </Button>
          <div className="flex items-center space-x-3">
            <div className="h-12 w-12 rounded-md border border-gray-200 bg-white flex items-center justify-center overflow-hidden">
              {logoUrl ? (
                <img src={logoUrl} alt="" className="h-full w-full object-contain" />
              ) : (
                <Building2 className="h-6 w-6 text-gray-300" />
              )}
            </div>
            <div>
              <h1 className="text-2xl font-bold text-gray-900">{company.name}</h1>
              <p className="text-gray-600">{company.legal_name}</p>
            </div>
          </div>
        </div>

        <div className="flex items-center space-x-2">
          <Link to={`/companies/${company.id}/pdf`}>
            <Button variant="outline"><FileText className="h-4 w-4 mr-2" />{t('companies.pdf.customize')}</Button>
          </Link>
          <Link to={`/companies/${company.id}/edit`}>
            <Button variant="outline"><Edit className="h-4 w-4 mr-2" />{t('common.edit')}</Button>
          </Link>
          <Button variant="outline" onClick={handleDelete} disabled={deleteMutation.isPending}
            className="text-red-600 hover:text-red-700">
            <Trash2 className="h-4 w-4 mr-2" />{t('common.delete')}
          </Button>
        </div>
      </div>

      {/* Status badges */}
      <div className="flex items-center space-x-4">
        <span className={`inline-flex px-3 py-1 text-sm font-semibold rounded-full ${company.is_active ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'}`}>
          {company.is_active ? t('common.active') : t('common.inactive')}
        </span>
        {company.is_verified && (
          <span className="inline-flex px-3 py-1 text-sm font-semibold rounded-full bg-brand-100 text-brand-800">{t('companies.verified')}</span>
        )}
        <span className="inline-flex px-3 py-1 text-sm font-semibold rounded-full bg-gray-100 text-gray-800">{t(`companies.plans.${company.plan}`)}</span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Basic + registration */}
        <div className="card">
          <div className="card-header"><h3 className="text-lg font-medium">{t('companies.basicInformation')}</h3></div>
          <div className="card-content space-y-4">
            {company.description && <Field label={t('companies.fields.description')} value={company.description} />}
            <div className="grid grid-cols-2 gap-4">
              <Field label={t('companies.fields.registrationNumber')} value={company.registration_number} />
              <Field label={t('companies.fields.taxId')} value={company.tax_id} />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <Field label={t('companies.fields.currency')} value={currency ? `${currency.code} — ${currency.symbol}` : undefined} />
              <Field label={t('companies.fields.businessSector')} value={company.business_sector} />
            </div>
          </div>
        </div>

        {/* Contact */}
        <div className="card">
          <div className="card-header"><h3 className="text-lg font-medium">{t('companies.contactInformation')}</h3></div>
          <div className="card-content space-y-4">
            <div className="flex items-center space-x-3">
              <Mail className="h-5 w-5 text-gray-400" />
              <Field label={t('companies.fields.email')} value={company.email ? <a href={`mailto:${company.email}`} className="text-brand-600 hover:text-brand-700">{company.email}</a> : undefined} />
            </div>
            <div className="flex items-center space-x-3">
              <Phone className="h-5 w-5 text-gray-400" />
              <Field label={t('companies.fields.phone')} value={company.phone ? <a href={`tel:${company.phone}`} className="text-brand-600 hover:text-brand-700">{company.phone}</a> : undefined} />
            </div>
            {company.mobile && (
              <div className="flex items-center space-x-3">
                <Phone className="h-5 w-5 text-gray-400" />
                <Field label={t('companies.fields.mobile')} value={<a href={`tel:${company.mobile}`} className="text-brand-600 hover:text-brand-700">{company.mobile}</a>} />
              </div>
            )}
            {company.website && (
              <div className="flex items-center space-x-3">
                <Globe className="h-5 w-5 text-gray-400" />
                <Field label={t('companies.fields.website')} value={<a href={company.website} target="_blank" rel="noopener noreferrer" className="text-brand-600 hover:text-brand-700">{company.website}</a>} />
              </div>
            )}
          </div>
        </div>

        {/* Address */}
        <div className="card">
          <div className="card-header"><h3 className="text-lg font-medium">{t('companies.addressInformation')}</h3></div>
          <div className="card-content space-y-4">
            <Field label={t('companies.fields.street')} value={company.street} />
            {company.street2 && <Field label={t('companies.fields.street2')} value={company.street2} />}
            <div className="grid grid-cols-3 gap-4">
              <Field label={t('companies.fields.city')} value={company.city} />
              <Field label={t('companies.fields.zipCode')} value={company.zip_code} />
              <Field label={t('companies.fields.state')} value={company.state} />
            </div>
            {addressParts.length === 0 && <p className="text-sm text-gray-400">—</p>}
          </div>
        </div>

        {/* Bank details */}
        <div className="card">
          <div className="card-header flex items-center gap-2">
            <CreditCard className="h-5 w-5 text-gray-400" />
            <h3 className="text-lg font-medium">{t('companies.bankInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="grid grid-cols-2 gap-4">
              <Field label={t('companies.fields.bankName')} value={company.bank_name} />
              <Field label={t('companies.fields.bankAgency')} value={company.bank_agency} />
            </div>
            <Field label={t('companies.fields.bankRib')} value={company.bank_rib} />
          </div>
        </div>
      </div>
    </div>
  )
}

export default CompanyDetail
