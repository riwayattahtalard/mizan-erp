import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from 'react-hot-toast'
// Temporary icon replacements - will fix Heroicons later
const CogIcon = ({ className }: { className?: string }) => <span className={className}>⚙️</span>
const GlobeAltIcon = ({ className }: { className?: string }) => <span className={className}>🌍</span>
const SunIcon = ({ className }: { className?: string }) => <span className={className}>☀️</span>
const MoonIcon = ({ className }: { className?: string }) => <span className={className}>🌙</span>
const ComputerDesktopIcon = ({ className }: { className?: string }) => <span className={className}>💻</span>
const BellIcon = ({ className }: { className?: string }) => <span className={className}>🔔</span>
const EnvelopeIcon = ({ className }: { className?: string }) => <span className={className}>✉️</span>
const DevicePhoneMobileIcon = ({ className }: { className?: string }) => <span className={className}>📱</span>
import { 
  UserSettings, 
  SettingsFormData, 
  LANGUAGE_OPTIONS, 
  THEME_OPTIONS, 
  TIMEZONE_OPTIONS
} from '../../types/user'
import { apiService } from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import { useAppDispatch } from '../../store'
import { setTheme } from '../../store/slices/uiSlice'
import NotificationSettings from './NotificationSettings'

const SettingsPage: React.FC = () => {
  const { t, i18n } = useTranslation()
  const dispatch = useAppDispatch()
  
  const [settings, setSettings] = useState<UserSettings | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [formData, setFormData] = useState<SettingsFormData>({
    language: 'fr_FR',
    timezone: 'Africa/Tunis',
    theme: 'light',
    email_notifications: true,
    push_notifications: true,
    profile_visibility: 'company'
  })

  useEffect(() => {
    loadSettings()
  }, [])

  const loadSettings = async () => {
    try {
      setLoading(true)
      const data = await apiService.getUserSettings()
      setSettings(data)
      setFormData(data)
    } catch (error) {
      console.error('Error loading settings:', error)
      toast.error(t('settings.loadError'))
    } finally {
      setLoading(false)
    }
  }

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const { name, value, type } = e.target
    const newValue = type === 'checkbox' ? (e.target as HTMLInputElement).checked : value
    
    setFormData(prev => ({ ...prev, [name]: newValue }))
    
    // If theme changed, update UI state immediately
    if (name === 'theme' && (value === 'light' || value === 'dark')) {
      dispatch(setTheme(value))
    }
  }

  const handleSave = async () => {
    try {
      setSaving(true)
      const updatedSettings = await apiService.updateUserSettings(formData)
      setSettings(updatedSettings)
      
      // Update language if changed
      if (formData.language !== settings?.language) {
        const langCode = formData.language.split('_')[0]
        i18n.changeLanguage(langCode)
      }
      
      toast.success(t('settings.updateSuccess'))
    } catch (error) {
      console.error('Error updating settings:', error)
      toast.error(t('settings.updateError'))
    } finally {
      setSaving(false)
    }
  }

  const getThemeIcon = (theme: string) => {
    switch (theme) {
      case 'light':
        return <SunIcon className="h-5 w-5" />
      case 'dark':
        return <MoonIcon className="h-5 w-5" />
      case 'auto':
        return <ComputerDesktopIcon className="h-5 w-5" />
      default:
        return <SunIcon className="h-5 w-5" />
    }
  }

  if (loading) {
    return (
      <div className="flex justify-center items-center min-h-screen">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  return (
    <div className="max-w-4xl mx-auto p-6">
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700">
        {/* Header */}
        <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-700">
          <div className="flex items-center justify-between">
            <div className="flex items-center">
              <CogIcon className="h-6 w-6 text-gray-400 mr-3" />
              <div>
                <h1 className="text-2xl font-semibold text-gray-900 dark:text-white">
                  {t('settings.title')}
                </h1>
                <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
                  {t('settings.subtitle')}
                </p>
              </div>
            </div>
            <button
              onClick={handleSave}
              disabled={saving}
              className="btn btn-primary"
            >
              {saving ? (
                <LoadingSpinner size="sm" className="mr-2" />
              ) : null}
              {t('common.save')}
            </button>
          </div>
        </div>

        {/* Content */}
        <div className="p-6 space-y-8">
          {/* Language & Region */}
          <div>
            <div className="flex items-center mb-4">
              <GlobeAltIcon className="h-5 w-5 text-gray-400 mr-2" />
              <h2 className="text-lg font-medium text-gray-900 dark:text-white">
                {t('settings.languageRegion')}
              </h2>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                  {t('settings.language')}
                </label>
                <select
                  name="language"
                  value={formData.language}
                  onChange={handleInputChange}
                  className="input"
                >
                  {LANGUAGE_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                  {t('settings.timezone')}
                </label>
                <select
                  name="timezone"
                  value={formData.timezone}
                  onChange={handleInputChange}
                  className="input"
                >
                  {TIMEZONE_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          {/* Appearance */}
          <div>
            <div className="flex items-center mb-4">
              {getThemeIcon(formData.theme)}
              <h2 className="text-lg font-medium text-gray-900 dark:text-white ml-2">
                {t('settings.appearance')}
              </h2>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
                {t('settings.theme')}
              </label>
              <div className="grid grid-cols-3 gap-3">
                {THEME_OPTIONS.map(option => (
                  <label
                    key={option.value}
                    className={`relative flex items-center justify-center p-4 border rounded-lg cursor-pointer transition-colors ${
                      formData.theme === option.value
                        ? 'border-brand-500 bg-brand-50 dark:border-brand-500 dark:bg-brand-800/30 dark:text-brand-200'
                        : 'border-gray-200 hover:border-gray-300 dark:border-gray-700 dark:hover:border-gray-650 dark:text-gray-300'
                    }`}
                  >
                    <input
                      type="radio"
                      name="theme"
                      value={option.value}
                      checked={formData.theme === option.value}
                      onChange={handleInputChange}
                      className="sr-only"
                    />
                    <div className="flex flex-col items-center">
                      {getThemeIcon(option.value)}
                      <span className="text-sm font-medium mt-2">
                        {t(`settings.themeOptions.${option.value}`)}
                      </span>
                    </div>
                  </label>
                ))}
              </div>
            </div>
          </div>

          {/* Notifications */}
          <div>
            <div className="flex items-center mb-4">
              <BellIcon className="h-5 w-5 text-gray-400 mr-2" />
              <h2 className="text-lg font-medium text-gray-900 dark:text-white">
                {t('settings.notifications')}
              </h2>
            </div>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-3">
                  {t('settings.notificationTypes')}
                </label>
                <div className="space-y-3">
                  <label className="flex items-center">
                    <input
                      type="checkbox"
                      name="email_notifications"
                      checked={formData.email_notifications}
                      onChange={handleInputChange}
                      className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded"
                    />
                    <EnvelopeIcon className="h-4 w-4 text-gray-400 ml-3 mr-2" />
                    <span className="text-sm text-gray-700 dark:text-gray-300">
                      {t('settings.emailNotifications')}
                    </span>
                  </label>
                  <label className="flex items-center">
                    <input
                      type="checkbox"
                      name="push_notifications"
                      checked={formData.push_notifications}
                      onChange={handleInputChange}
                      className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded"
                    />
                    <DevicePhoneMobileIcon className="h-4 w-4 text-gray-400 ml-3 mr-2" />
                    <span className="text-sm text-gray-700 dark:text-gray-300">
                      {t('settings.pushNotifications')}
                    </span>
                  </label>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Filtres propres à la société courante (catégories, heures calmes). */}
      <div className="mt-8">
        <NotificationSettings />
      </div>
    </div>
  )
}

export default SettingsPage
