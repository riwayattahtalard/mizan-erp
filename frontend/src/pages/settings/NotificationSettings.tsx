import React from 'react'
import { useTranslation } from 'react-i18next'
import { useForm } from 'react-hook-form'
import { 
  Bell, 
  Users, 
  Building, 
  FileText, 
  Receipt, 
  Settings as SettingsIcon,
  Moon,
} from 'lucide-react'

import { 
  useNotificationSettings, 
  useUpdateNotificationSettings,
  NotificationSettings as NotificationSettingsType 
} from '../../hooks/useNotifications'
import { useAppSelector } from '../../store'

const NotificationSettings: React.FC = () => {
  const { t } = useTranslation()
  const { isAuthenticated } = useAppSelector(state => state.auth)
  const { currentCompany } = useAppSelector(state => state.company)

  const { data: settings, isLoading, error } = useNotificationSettings()
  const updateSettingsMutation = useUpdateNotificationSettings()

  const { 
    register, 
    handleSubmit, 
    watch, 
    setValue, 
    formState: { isDirty }
  } = useForm<NotificationSettingsType>({
    defaultValues: settings
  })

  // Update form when settings are loaded
  React.useEffect(() => {
    if (settings) {
      Object.entries(settings).forEach(([key, value]) => {
        setValue(key as keyof NotificationSettingsType, value)
      })
    }
  }, [settings, setValue])

  const watchAllFields = watch()
  const isEnabled = watchAllFields?.enabled

  const onSubmit = (data: NotificationSettingsType) => {
    updateSettingsMutation.mutate(data, {
      onSuccess: () => {
        // Success is handled by the mutation
      }
    })
  }

  if (!isAuthenticated || !currentCompany) {
    return (
      <div className="text-center py-12">
        <p className="text-gray-600 dark:text-gray-400">
          {t('auth.loginRequired')}
        </p>
      </div>
    )
  }

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-brand-600"></div>
        <p className="ml-3 text-gray-600 dark:text-gray-400">{t('common.loading')}...</p>
      </div>
    )
  }

  if (error) {
    return (
      <div className="text-center py-12">
        <p className="text-red-600 dark:text-red-400">
          {t('settings.loadError')}
        </p>
      </div>
    )
  }

  return (
    <div className="max-w-4xl mx-auto">
      {/* Header */}
      <div className="mb-6">
        <h2 className="text-lg font-medium text-gray-900 dark:text-white flex items-center">
          <Bell className="h-5 w-5 mr-2 text-brand-600" />
          Notifications de {currentCompany.name}
        </h2>
        <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
          Quels sujets vous suivez dans cette société, et quand vous ne voulez pas être dérangé.
          Les canaux (email, push) se règlent plus haut et valent pour toutes vos sociétés.
        </p>
      </div>

      <form onSubmit={handleSubmit(onSubmit)} className="space-y-8">
        {/* Global Settings */}
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700 p-6">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-lg font-medium text-gray-900 dark:text-white flex items-center">
                <SettingsIcon className="h-5 w-5 mr-2 text-brand-600" />
                {t('notifications.globalSettings')}
              </h3>
              <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
                {t('notifications.globalSettingsDescription', 'Master control for all notifications')}
              </p>
            </div>
            
            <div className="flex items-center">
              <input
                id="enabled"
                type="checkbox"
                {...register('enabled')}
                className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded"
              />
              <label htmlFor="enabled" className="ml-2 text-sm font-medium text-gray-900 dark:text-white">
                {t('notifications.enableNotifications')}
              </label>
            </div>
          </div>
        </div>

        {/* Notification Types */}
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700 p-6">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-6">
            {t('notifications.notificationTypes')}
          </h3>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Contact Notifications */}
            <div className="flex items-center justify-between p-4 border border-gray-200 dark:border-gray-700 rounded-lg">
              <div className="flex items-center">
                <Users className="h-5 w-5 text-green-600 mr-3" />
                <div>
                  <h4 className="text-sm font-medium text-gray-900 dark:text-white">
                    {t('notifications.types.contact')}
                  </h4>
                  <p className="text-xs text-gray-600 dark:text-gray-400">
                    {t('notifications.contactDescription', 'New contacts, updates, and assignments')}
                  </p>
                </div>
              </div>
              
              <input
                type="checkbox"
                {...register('contact_notifications')}
                disabled={!isEnabled}
                className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded disabled:opacity-50"
              />
            </div>

            {/* Site Notifications */}
            <div className="flex items-center justify-between p-4 border border-gray-200 dark:border-gray-700 rounded-lg">
              <div className="flex items-center">
                <Building className="h-5 w-5 text-purple-600 mr-3" />
                <div>
                  <h4 className="text-sm font-medium text-gray-900 dark:text-white">
                    {t('notifications.types.site')}
                  </h4>
                  <p className="text-xs text-gray-600 dark:text-gray-400">
                    {t('notifications.siteDescription', 'New sites and site updates')}
                  </p>
                </div>
              </div>
              
              <input
                type="checkbox"
                {...register('site_notifications')}
                disabled={!isEnabled}
                className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded disabled:opacity-50"
              />
            </div>

            {/* Contract Notifications */}
            <div className="flex items-center justify-between p-4 border border-gray-200 dark:border-gray-700 rounded-lg">
              <div className="flex items-center">
                <FileText className="h-5 w-5 text-indigo-600 mr-3" />
                <div>
                  <h4 className="text-sm font-medium text-gray-900 dark:text-white">
                    {t('notifications.types.contract')}
                  </h4>
                  <p className="text-xs text-gray-600 dark:text-gray-400">
                    {t('notifications.contractDescription', 'Contract updates and expiry alerts')}
                  </p>
                </div>
              </div>
              
              <input
                type="checkbox"
                {...register('contract_notifications')}
                disabled={!isEnabled}
                className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded disabled:opacity-50"
              />
            </div>

            {/* Invoice Notifications */}
            <div className="flex items-center justify-between p-4 border border-gray-200 dark:border-gray-700 rounded-lg">
              <div className="flex items-center">
                <Receipt className="h-5 w-5 text-yellow-600 mr-3" />
                <div>
                  <h4 className="text-sm font-medium text-gray-900 dark:text-white">
                    {t('notifications.types.invoice')}
                  </h4>
                  <p className="text-xs text-gray-600 dark:text-gray-400">
                    {t('notifications.invoiceDescription', 'Invoice creation and payment updates')}
                  </p>
                </div>
              </div>
              
              <input
                type="checkbox"
                {...register('invoice_notifications')}
                disabled={!isEnabled}
                className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded disabled:opacity-50"
              />
            </div>

            {/* User Notifications */}
            <div className="flex items-center justify-between p-4 border border-gray-200 dark:border-gray-700 rounded-lg">
              <div className="flex items-center">
                <Users className="h-5 w-5 text-pink-600 mr-3" />
                <div>
                  <h4 className="text-sm font-medium text-gray-900 dark:text-white">
                    {t('notifications.types.user')}
                  </h4>
                  <p className="text-xs text-gray-600 dark:text-gray-400">
                    {t('notifications.userDescription', 'Team member invitations and updates')}
                  </p>
                </div>
              </div>
              
              <input
                type="checkbox"
                {...register('user_notifications')}
                disabled={!isEnabled}
                className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded disabled:opacity-50"
              />
            </div>

            {/* System Notifications */}
            <div className="flex items-center justify-between p-4 border border-gray-200 dark:border-gray-700 rounded-lg">
              <div className="flex items-center">
                <SettingsIcon className="h-5 w-5 text-gray-600 mr-3" />
                <div>
                  <h4 className="text-sm font-medium text-gray-900 dark:text-white">
                    {t('notifications.types.system')}
                  </h4>
                  <p className="text-xs text-gray-600 dark:text-gray-400">
                    {t('notifications.systemDescription', 'System updates and maintenance alerts')}
                  </p>
                </div>
              </div>
              
              <input
                type="checkbox"
                {...register('system_notifications')}
                disabled={!isEnabled}
                className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded disabled:opacity-50"
              />
            </div>
          </div>
        </div>

        {/* Quiet Hours */}
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700 p-6">
          <div className="flex items-center justify-between mb-6">
            <div className="flex items-center">
              <Moon className="h-5 w-5 text-indigo-600 mr-3" />
              <div>
                <h3 className="text-lg font-medium text-gray-900 dark:text-white">
                  {t('notifications.quietHours')}
                </h3>
                <p className="text-sm text-gray-600 dark:text-gray-400">
                  {t('notifications.quietHoursDescription', 'Disable notifications during specific hours')}
                </p>
              </div>
            </div>
            
            <input
              type="checkbox"
              {...register('quiet_hours_enabled')}
              disabled={!isEnabled}
              className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded disabled:opacity-50"
            />
          </div>

          {watchAllFields?.quiet_hours_enabled && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <label htmlFor="quiet_hours_start" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {t('notifications.quietHoursStart')}
                </label>
                <input
                  id="quiet_hours_start"
                  type="time"
                  {...register('quiet_hours_start')}
                  disabled={!isEnabled || !watchAllFields?.quiet_hours_enabled}
                  className="w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-brand-500 focus:border-brand-500 dark:bg-gray-700 dark:text-white disabled:opacity-50"
                />
              </div>
              
              <div>
                <label htmlFor="quiet_hours_end" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  {t('notifications.quietHoursEnd')}
                </label>
                <input
                  id="quiet_hours_end"
                  type="time"
                  {...register('quiet_hours_end')}
                  disabled={!isEnabled || !watchAllFields?.quiet_hours_enabled}
                  className="w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-brand-500 focus:border-brand-500 dark:bg-gray-700 dark:text-white disabled:opacity-50"
                />
              </div>

              <div className="flex items-center">
                <input
                  id="weekend_notifications"
                  type="checkbox"
                  {...register('weekend_notifications')}
                  disabled={!isEnabled}
                  className="h-4 w-4 text-brand-600 focus:ring-brand-500 border-gray-300 rounded disabled:opacity-50"
                />
                <label htmlFor="weekend_notifications" className="ml-2 text-sm text-gray-700 dark:text-gray-300">
                  {t('notifications.weekendNotifications')}
                </label>
              </div>
            </div>
          )}
        </div>

        {/* Save Button */}
        <div className="flex items-center justify-between pt-6 border-t border-gray-200 dark:border-gray-700">
          <div className="text-sm text-gray-600 dark:text-gray-400">
            {updateSettingsMutation.isSuccess && (
              <span className="text-green-600 dark:text-green-400">
                ✓ {t('settings.updateSuccess')}
              </span>
            )}
            {updateSettingsMutation.error && (
              <span className="text-red-600 dark:text-red-400">
                ✗ {t('settings.updateError')}
              </span>
            )}
          </div>
          
          <div className="flex space-x-3">
            <button
              type="submit"
              disabled={!isDirty || updateSettingsMutation.isPending}
              className="px-4 py-2 text-sm font-medium text-white bg-brand-600 border border-transparent rounded-md hover:bg-brand-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-brand-500 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {updateSettingsMutation.isPending ? (
                <>
                  <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2 inline-block"></div>
                  {t('common.saving')}...
                </>
              ) : (
                t('common.save')
              )}
            </button>
          </div>
        </div>
      </form>
    </div>
  )
}

export default NotificationSettings