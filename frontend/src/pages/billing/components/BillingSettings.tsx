import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { 
  Settings, 
  CreditCard, 
  FileText, 
  Mail, 
  Globe, 
  Save, 
  ShieldCheck,
} from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'

interface BillingSettingsData {
  company_name: string
  company_address: string
  company_phone: string
  company_email: string
  company_website: string
  tax_number: string
  currency: string
  default_tax_rate: number
  invoice_prefix: string
  invoice_numbering: string
  payment_terms: number
  late_fee_rate: number
  auto_send_invoices: boolean
  auto_send_reminders: boolean
  reminder_days_before: number
  reminder_days_after: number
  email_templates: {
    invoice_subject: string
    invoice_body: string
    reminder_subject: string
    reminder_body: string
    payment_received_subject: string
    payment_received_body: string
  }
}

const BillingSettings: React.FC = () => {
  const { t } = useTranslation()
  const [activeTab, setActiveTab] = useState('general')
  const { data: settings, isLoading } = useQuery({
    queryKey: ['billing-settings'],
    queryFn: () => apiService.get('/billing/settings/')
  })

  const [formData, setFormData] = useState<BillingSettingsData>({
    company_name: '',
    company_address: '',
    company_phone: '',
    company_email: '',
    company_website: '',
    tax_number: '',
    currency: 'TND',
    default_tax_rate: 0,
    invoice_prefix: 'INV',
    invoice_numbering: 'sequential',
    payment_terms: 30,
    late_fee_rate: 0,
    auto_send_invoices: false,
    auto_send_reminders: false,
    reminder_days_before: 3,
    reminder_days_after: 7,
    email_templates: {
      invoice_subject: '',
      invoice_body: '',
      reminder_subject: '',
      reminder_body: '',
      payment_received_subject: '',
      payment_received_body: ''
    }
  })

  const updateMutation = useMutation({
    mutationFn: (data: BillingSettingsData) => apiService.put('/billing/settings/', data),
    onSuccess: () => {
      // Show success message
    }
  })

  React.useEffect(() => {
    if (settings) {
      setFormData({
        company_name: settings.company_name || '',
        company_address: settings.company_address || '',
        company_phone: settings.company_phone || '',
        company_email: settings.company_email || '',
        company_website: settings.company_website || '',
        tax_number: settings.tax_number || '',
        currency: settings.currency || 'TND',
        default_tax_rate: settings.default_tax_rate || 0,
        invoice_prefix: settings.invoice_prefix || 'INV',
        invoice_numbering: settings.invoice_numbering || 'sequential',
        payment_terms: settings.payment_terms || 30,
        late_fee_rate: settings.late_fee_rate || 0,
        auto_send_invoices: settings.auto_send_invoices || false,
        auto_send_reminders: settings.auto_send_reminders || false,
        reminder_days_before: settings.reminder_days_before || 3,
        reminder_days_after: settings.reminder_days_after || 7,
        email_templates: {
          invoice_subject: settings.email_templates?.invoice_subject || '',
          invoice_body: settings.email_templates?.invoice_body || '',
          reminder_subject: settings.email_templates?.reminder_subject || '',
          reminder_body: settings.email_templates?.reminder_body || '',
          payment_received_subject: settings.email_templates?.payment_received_subject || '',
          payment_received_body: settings.email_templates?.payment_received_body || ''
        }
      })
    }
  }, [settings])

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    updateMutation.mutate(formData)
  }

  const tabs = [
    { id: 'general', label: t('billing.settings.general'), icon: Settings },
    { id: 'invoices', label: t('billing.settings.invoices'), icon: FileText },
    { id: 'payments', label: t('billing.settings.payments'), icon: CreditCard },
    { id: 'notifications', label: t('billing.settings.notifications'), icon: Mail },
    { id: 'templates', label: t('billing.settings.templates'), icon: Globe }
  ]

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center space-x-3">
        <Settings className="h-8 w-8 text-purple-600" />
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{t('billing.settings.title')}</h1>
          <p className="text-gray-600">{t('billing.settings.subtitle')}</p>
        </div>
      </div>

      <Link to="/billing/settings/einvoice"
        className="flex items-center justify-between rounded-lg border border-purple-200 bg-purple-50 px-4 py-3 text-sm text-purple-900 hover:bg-purple-100 dark:border-purple-500/30 dark:bg-purple-500/10 dark:text-purple-200">
        <span className="flex items-center gap-2 font-medium">
          <ShieldCheck className="h-5 w-5" />
          {t('billing.einvoice.settingsTitle', 'Facture électronique — El Fatoora')}
        </span>
        <span>→</span>
      </Link>

      {/* Tabs */}
      <div className="border-b border-gray-200">
        <nav className="-mb-px flex space-x-8">
          {tabs.map((tab) => {
            const IconComponent = tab.icon
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center space-x-2 py-2 px-1 border-b-2 font-medium text-sm ${
                  activeTab === tab.id
                    ? 'border-purple-500 text-purple-600'
                    : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
                }`}
              >
                <IconComponent className="h-4 w-4" />
                <span>{tab.label}</span>
              </button>
            )
          })}
        </nav>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        {/* General Settings */}
        {activeTab === 'general' && (
          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-semibold">{t('billing.settings.companyInfo')}</h3>
            </div>
            <div className="card-content">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <Input
                  label={t('billing.settings.companyName')}
                  value={formData.company_name}
                  onChange={(e) => setFormData(prev => ({ ...prev, company_name: e.target.value }))}
                  required
                />
                <Input
                  label={t('billing.settings.companyEmail')}
                  type="email"
                  value={formData.company_email}
                  onChange={(e) => setFormData(prev => ({ ...prev, company_email: e.target.value }))}
                />
                <Input
                  label={t('billing.settings.companyPhone')}
                  value={formData.company_phone}
                  onChange={(e) => setFormData(prev => ({ ...prev, company_phone: e.target.value }))}
                />
                <Input
                  label={t('billing.settings.companyWebsite')}
                  value={formData.company_website}
                  onChange={(e) => setFormData(prev => ({ ...prev, company_website: e.target.value }))}
                />
                <div className="md:col-span-2">
                  <label className="label">{t('billing.settings.companyAddress')}</label>
                  <textarea
                    value={formData.company_address}
                    onChange={(e) => setFormData(prev => ({ ...prev, company_address: e.target.value }))}
                    className="input"
                    rows={3}
                  />
                </div>
                <Input
                  label={t('billing.settings.taxNumber')}
                  value={formData.tax_number}
                  onChange={(e) => setFormData(prev => ({ ...prev, tax_number: e.target.value }))}
                />
                <div>
                  <label className="label">{t('billing.settings.currency')}</label>
                  <select
                    value={formData.currency}
                    onChange={(e) => setFormData(prev => ({ ...prev, currency: e.target.value }))}
                    className="input"
                  >
                    <option value="TND">TND - Dinar Tunisien (DT)</option>
                    <option value="USD">USD - US Dollar</option>
                    <option value="EUR">EUR - Euro</option>
                    <option value="GBP">GBP - British Pound</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Invoice Settings */}
        {activeTab === 'invoices' && (
          <div className="space-y-6">
            <div className="card">
              <div className="card-header">
                <h3 className="text-lg font-semibold">{t('billing.settings.invoiceSettings')}</h3>
              </div>
              <div className="card-content">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  <Input
                    label={t('billing.settings.invoicePrefix')}
                    value={formData.invoice_prefix}
                    onChange={(e) => setFormData(prev => ({ ...prev, invoice_prefix: e.target.value }))}
                  />
                  <div>
                    <label className="label">{t('billing.settings.invoiceNumbering')}</label>
                    <select
                      value={formData.invoice_numbering}
                      onChange={(e) => setFormData(prev => ({ ...prev, invoice_numbering: e.target.value }))}
                      className="input"
                    >
                      <option value="sequential">{t('billing.settings.sequential')}</option>
                      <option value="yearly">{t('billing.settings.yearlyReset')}</option>
                      <option value="monthly">{t('billing.settings.monthlyReset')}</option>
                    </select>
                  </div>
                  <Input
                    label={`${t('billing.settings.defaultTaxRate')} (%)`}
                    type="number"
                    step="0.01"
                    value={formData.default_tax_rate}
                    onChange={(e) => setFormData(prev => ({ ...prev, default_tax_rate: parseFloat(e.target.value) || 0 }))}
                  />
                  <Input
                    label={`${t('billing.settings.paymentTerms')} (${t('billing.settings.days')})`}
                    type="number"
                    value={formData.payment_terms}
                    onChange={(e) => setFormData(prev => ({ ...prev, payment_terms: parseInt(e.target.value) || 0 }))}
                  />
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Payment Settings */}
        {activeTab === 'payments' && (
          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-semibold">{t('billing.settings.paymentSettings')}</h3>
            </div>
            <div className="card-content">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <Input
                  label={`${t('billing.settings.lateFeeRate')} (%)`}
                  type="number"
                  step="0.01"
                  value={formData.late_fee_rate}
                  onChange={(e) => setFormData(prev => ({ ...prev, late_fee_rate: parseFloat(e.target.value) || 0 }))}
                />
                <div className="flex items-center space-x-2 pt-6">
                  <input
                    type="checkbox"
                    id="auto_send_invoices"
                    checked={formData.auto_send_invoices}
                    onChange={(e) => setFormData(prev => ({ ...prev, auto_send_invoices: e.target.checked }))}
                    className="h-4 w-4 text-purple-600 focus:ring-purple-500 border-gray-300 rounded"
                  />
                  <label htmlFor="auto_send_invoices" className="text-sm text-gray-700">
                    {t('billing.settings.autoSendInvoices')}
                  </label>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Notification Settings */}
        {activeTab === 'notifications' && (
          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-semibold">{t('billing.settings.notificationSettings')}</h3>
            </div>
            <div className="card-content">
              <div className="space-y-6">
                <div className="flex items-center space-x-2">
                  <input
                    type="checkbox"
                    id="auto_send_reminders"
                    checked={formData.auto_send_reminders}
                    onChange={(e) => setFormData(prev => ({ ...prev, auto_send_reminders: e.target.checked }))}
                    className="h-4 w-4 text-purple-600 focus:ring-purple-500 border-gray-300 rounded"
                  />
                  <label htmlFor="auto_send_reminders" className="text-sm text-gray-700">
                    {t('billing.settings.autoSendReminders')}
                  </label>
                </div>
                
                {formData.auto_send_reminders && (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-6 pl-6">
                    <Input
                      label={`${t('billing.settings.reminderDaysBefore')} (${t('billing.settings.days')})`}
                      type="number"
                      value={formData.reminder_days_before}
                      onChange={(e) => setFormData(prev => ({ ...prev, reminder_days_before: parseInt(e.target.value) || 0 }))}
                    />
                    <Input
                      label={`${t('billing.settings.reminderDaysAfter')} (${t('billing.settings.days')})`}
                      type="number"
                      value={formData.reminder_days_after}
                      onChange={(e) => setFormData(prev => ({ ...prev, reminder_days_after: parseInt(e.target.value) || 0 }))}
                    />
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Email Templates */}
        {activeTab === 'templates' && (
          <div className="space-y-6">
            <div className="card">
              <div className="card-header">
                <h3 className="text-lg font-semibold">{t('billing.settings.invoiceEmailTemplate')}</h3>
              </div>
              <div className="card-content">
                <div className="space-y-4">
                  <Input
                    label={t('billing.settings.emailSubject')}
                    value={formData.email_templates.invoice_subject}
                    onChange={(e) => setFormData(prev => ({ 
                      ...prev, 
                      email_templates: { 
                        ...prev.email_templates, 
                        invoice_subject: e.target.value 
                      }
                    }))}
                    placeholder={t('billing.settings.invoiceSubjectPlaceholder')}
                  />
                  <div>
                    <label className="label">{t('billing.settings.emailBody')}</label>
                    <textarea
                      value={formData.email_templates.invoice_body}
                      onChange={(e) => setFormData(prev => ({ 
                        ...prev, 
                        email_templates: { 
                          ...prev.email_templates, 
                          invoice_body: e.target.value 
                        }
                      }))}
                      className="input"
                      rows={6}
                      placeholder={t('billing.settings.invoiceBodyPlaceholder')}
                    />
                  </div>
                </div>
              </div>
            </div>

            <div className="card">
              <div className="card-header">
                <h3 className="text-lg font-semibold">{t('billing.settings.reminderEmailTemplate')}</h3>
              </div>
              <div className="card-content">
                <div className="space-y-4">
                  <Input
                    label={t('billing.settings.emailSubject')}
                    value={formData.email_templates.reminder_subject}
                    onChange={(e) => setFormData(prev => ({ 
                      ...prev, 
                      email_templates: { 
                        ...prev.email_templates, 
                        reminder_subject: e.target.value 
                      }
                    }))}
                    placeholder={t('billing.settings.reminderSubjectPlaceholder')}
                  />
                  <div>
                    <label className="label">{t('billing.settings.emailBody')}</label>
                    <textarea
                      value={formData.email_templates.reminder_body}
                      onChange={(e) => setFormData(prev => ({ 
                        ...prev, 
                        email_templates: { 
                          ...prev.email_templates, 
                          reminder_body: e.target.value 
                        }
                      }))}
                      className="input"
                      rows={6}
                      placeholder={t('billing.settings.reminderBodyPlaceholder')}
                    />
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Save Button */}
        <div className="flex justify-end">
          <Button 
            type="submit" 
            variant="primary"
            disabled={updateMutation.isPending}
          >
            <Save className="h-4 w-4 mr-2" />
            {t('billing.settings.saveSettings')}
          </Button>
        </div>
      </form>
    </div>
  )
}

export default BillingSettings