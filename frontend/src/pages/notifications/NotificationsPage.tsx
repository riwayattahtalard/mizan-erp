import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Bell,
  Search,
  Filter,
  Check,
  CheckCheck,
  Trash2,
  X,
  Settings,
  Clock,
  AlertCircle,
  Info,
  Zap,
  Calendar,
} from 'lucide-react'

import {
  useNotifications,
  useNotificationStats,
  useMarkNotificationRead,
  useMarkAllNotificationsRead,
  useBulkNotificationAction,
  useClearReadNotifications,
  Notification
} from '../../hooks/useNotifications'
import PageTabs from '../../components/navigation/PageTabs'

interface NotificationFilters {
  search: string
  is_read?: boolean
  type?: string
  priority?: string
}

const ONGLETS = [{ label: 'Notifications', href: '/notifications' }, { label: "Journal d'activité", href: '/activities' }]

const NotificationsPage: React.FC = () => {
  const { t } = useTranslation()
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [filters, setFilters] = useState<NotificationFilters>({
    search: ''
  })
  const [showFilters, setShowFilters] = useState(false)

  const { data: stats, isLoading: statsLoading } = useNotificationStats()
  const { data: notifications, isLoading: notificationsLoading } = useNotifications(filters)

  const markReadMutation = useMarkNotificationRead()
  const markAllReadMutation = useMarkAllNotificationsRead()
  const bulkActionMutation = useBulkNotificationAction()
  const clearReadMutation = useClearReadNotifications()

  const handleNotificationClick = async (notification: Notification) => {
    if (!notification.is_read) {
      await markReadMutation.mutateAsync(notification.id)
    }

    if (notification.action_data.type === 'navigate' && notification.action_data.url) {
      window.open(notification.action_data.url, '_blank')
    }
  }

  const handleSelectNotification = (id: number, checked: boolean) => {
    if (checked) {
      setSelectedIds(prev => [...prev, id])
    } else {
      setSelectedIds(prev => prev.filter(selectedId => selectedId !== id))
    }
  }

  const handleSelectAll = () => {
    if (!notifications?.results) return

    if (selectedIds.length === notifications.results.length) {
      setSelectedIds([])
    } else {
      setSelectedIds(notifications.results.map(n => n.id))
    }
  }

  const handleBulkAction = (action: 'mark_read' | 'mark_unread' | 'delete') => {
    if (selectedIds.length === 0) return

    bulkActionMutation.mutate({
      notification_ids: selectedIds,
      action
    }, {
      onSuccess: () => {
        setSelectedIds([])
      }
    })
  }

  const handleFilterChange = (key: keyof NotificationFilters, value: any) => {
    setFilters(prev => ({
      ...prev,
      [key]: value === '' ? undefined : value
    }))
  }

  const getPriorityIcon = (priority: string) => {
    switch (priority) {
      case 'urgent':
        return <AlertCircle className="h-5 w-5 text-red-500" />
      case 'high':
        return <Zap className="h-5 w-5 text-orange-500" />
      case 'medium':
        return <Info className="h-5 w-5 text-brand-500" />
      default:
        return <Clock className="h-5 w-5 text-gray-400" />
    }
  }

  const getPriorityBadge = (priority: string) => {
    const colors = {
      urgent: 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200',
      high: 'bg-orange-100 text-orange-800 dark:bg-orange-900 dark:text-orange-200',
      medium: 'bg-brand-100 text-brand-800 dark:bg-brand-800 dark:text-brand-200',
      low: 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300'
    }

    return (
      <span className={`inline-flex items-center px-2 py-1 rounded-full text-xs font-medium ${colors[priority as keyof typeof colors] || colors.low}`}>
        {t(`notifications.priority.${priority}`)}
      </span>
    )
  }

  const getTypeBadge = (type: string) => {
    const colors = {
      contact: 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200',
      site: 'bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200',
      contract: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-900 dark:text-indigo-200',
      invoice: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200',
      user: 'bg-pink-100 text-pink-800 dark:bg-pink-900 dark:text-pink-200',
      system: 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300'
    }

    const baseType = type.split('_')[0]
    return (
      <span className={`inline-flex items-center px-2 py-1 rounded-full text-xs font-medium ${colors[baseType as keyof typeof colors] || colors.system}`}>
        {t(`notifications.types.${baseType}`)}
      </span>
    )
  }

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-900">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <PageTabs tabs={ONGLETS} />
        {/* Header */}
        <div className="mb-8">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-3xl font-bold text-gray-900 dark:text-white flex items-center">
                <Bell className="h-8 w-8 mr-3 text-brand-600" />
                {t('notifications.title')}
              </h1>
              <p className="mt-2 text-gray-600 dark:text-gray-400">
                {t('notifications.description')}
              </p>
            </div>
            
            <div className="flex items-center space-x-3">
              <button
                onClick={() => window.open('/settings/notifications', '_blank')}
                className="flex items-center px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-md hover:bg-gray-50 dark:bg-gray-800 dark:text-gray-300 dark:border-gray-600 dark:hover:bg-gray-700"
              >
                <Settings className="h-4 w-4 mr-2" />
                {t('notifications.settings')}
              </button>
            </div>
          </div>

          {/* Stats Cards */}
          {!statsLoading && stats && (
            <div className="mt-6 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="bg-white dark:bg-gray-800 p-4 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700">
                <div className="flex items-center">
                  <Bell className="h-6 w-6 text-brand-600" />
                  <div className="ml-3">
                    <p className="text-sm font-medium text-gray-900 dark:text-white">{t('notifications.total')}</p>
                    <p className="text-2xl font-bold text-gray-900 dark:text-white">{stats.total_count}</p>
                  </div>
                </div>
              </div>
              
              <div className="bg-white dark:bg-gray-800 p-4 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700">
                <div className="flex items-center">
                  <div className="h-6 w-6 bg-red-100 rounded-full flex items-center justify-center">
                    <div className="h-3 w-3 bg-red-600 rounded-full"></div>
                  </div>
                  <div className="ml-3">
                    <p className="text-sm font-medium text-gray-900 dark:text-white">{t('notifications.unread')}</p>
                    <p className="text-2xl font-bold text-red-600">{stats.unread_count}</p>
                  </div>
                </div>
              </div>
              
              <div className="bg-white dark:bg-gray-800 p-4 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700">
                <div className="flex items-center">
                  <Calendar className="h-6 w-6 text-green-600" />
                  <div className="ml-3">
                    <p className="text-sm font-medium text-gray-900 dark:text-white">{t('notifications.today')}</p>
                    <p className="text-2xl font-bold text-green-600">{stats.today_count}</p>
                  </div>
                </div>
              </div>
              
              <div className="bg-white dark:bg-gray-800 p-4 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700">
                <div className="flex items-center">
                  <AlertCircle className="h-6 w-6 text-orange-600" />
                  <div className="ml-3">
                    <p className="text-sm font-medium text-gray-900 dark:text-white">{t('notifications.highPriority')}</p>
                    <p className="text-2xl font-bold text-orange-600">{stats.high_priority_count}</p>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Filters and Actions */}
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700 mb-6">
          <div className="p-4 border-b border-gray-200 dark:border-gray-700">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between space-y-3 sm:space-y-0">
              {/* Search */}
              <div className="flex-1 max-w-md">
                <div className="relative">
                  <Search className="h-4 w-4 absolute left-3 top-1/2 transform -translate-y-1/2 text-gray-400" />
                  <input
                    type="text"
                    placeholder={t('notifications.searchPlaceholder')}
                    value={filters.search}
                    onChange={(e) => handleFilterChange('search', e.target.value)}
                    className="pl-10 pr-4 py-2 w-full border border-gray-300 dark:border-gray-600 rounded-md focus:ring-brand-500 focus:border-brand-500 dark:bg-gray-700 dark:text-white"
                  />
                </div>
              </div>

              {/* Filter Toggle */}
              <button
                onClick={() => setShowFilters(!showFilters)}
                className="flex items-center px-3 py-2 text-sm font-medium text-gray-700 bg-gray-100 rounded-md hover:bg-gray-200 dark:bg-gray-700 dark:text-gray-300 dark:hover:bg-gray-600"
              >
                <Filter className="h-4 w-4 mr-2" />
                {t('common.filters')}
              </button>
            </div>

            {/* Extended Filters */}
            {showFilters && (
              <div className="mt-4 grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    {t('notifications.status')}
                  </label>
                  <select
                    value={filters.is_read === undefined ? '' : filters.is_read.toString()}
                    onChange={(e) => handleFilterChange('is_read', e.target.value === '' ? undefined : e.target.value === 'true')}
                    className="w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-brand-500 focus:border-brand-500 dark:bg-gray-700 dark:text-white"
                  >
                    <option value="">{t('common.all')}</option>
                    <option value="false">{t('notifications.unread')}</option>
                    <option value="true">{t('notifications.read')}</option>
                  </select>
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    {t('notifications.priority.label')}
                  </label>
                  <select
                    value={filters.priority || ''}
                    onChange={(e) => handleFilterChange('priority', e.target.value)}
                    className="w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-brand-500 focus:border-brand-500 dark:bg-gray-700 dark:text-white"
                  >
                    <option value="">{t('common.all')}</option>
                    <option value="urgent">{t('notifications.priority.urgent')}</option>
                    <option value="high">{t('notifications.priority.high')}</option>
                    <option value="medium">{t('notifications.priority.medium')}</option>
                    <option value="low">{t('notifications.priority.low')}</option>
                  </select>
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    {t('notifications.type')}
                  </label>
                  <select
                    value={filters.type || ''}
                    onChange={(e) => handleFilterChange('type', e.target.value)}
                    className="w-full border border-gray-300 dark:border-gray-600 rounded-md px-3 py-2 focus:ring-brand-500 focus:border-brand-500 dark:bg-gray-700 dark:text-white"
                  >
                    <option value="">{t('common.all')}</option>
                    <option value="contact_created">{t('notifications.types.contact')}</option>
                    <option value="site_created">{t('notifications.types.site')}</option>
                    <option value="contract_created">{t('notifications.types.contract')}</option>
                    <option value="invoice_created">{t('notifications.types.invoice')}</option>
                    <option value="user_invited">{t('notifications.types.user')}</option>
                    <option value="system_alert">{t('notifications.types.system')}</option>
                  </select>
                </div>
              </div>
            )}
          </div>

          {/* Bulk Actions */}
          {selectedIds.length > 0 && (
            <div className="p-4 bg-brand-50 dark:bg-brand-800/20 border-b border-brand-200 dark:border-brand-800">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium text-brand-800 dark:text-brand-200">
                  {selectedIds.length} {t('notifications.selected')}
                </span>
                
                <div className="flex items-center space-x-2">
                  <button
                    onClick={() => handleBulkAction('mark_read')}
                    disabled={bulkActionMutation.isPending}
                    className="flex items-center px-3 py-1 text-sm text-brand-700 hover:text-brand-800 dark:text-brand-300"
                  >
                    <Check className="h-4 w-4 mr-1" />
                    {t('notifications.markRead')}
                  </button>
                  
                  <button
                    onClick={() => handleBulkAction('delete')}
                    disabled={bulkActionMutation.isPending}
                    className="flex items-center px-3 py-1 text-sm text-red-700 hover:text-red-800 dark:text-red-300"
                  >
                    <Trash2 className="h-4 w-4 mr-1" />
                    {t('common.delete')}
                  </button>
                  
                  <button
                    onClick={() => setSelectedIds([])}
                    className="flex items-center px-3 py-1 text-sm text-gray-600 hover:text-gray-700 dark:text-gray-400"
                  >
                    <X className="h-4 w-4 mr-1" />
                    {t('common.cancel')}
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Quick Actions */}
          {!selectedIds.length && stats && stats.unread_count > 0 && (
            <div className="p-4 bg-gray-50 dark:bg-gray-750">
              <div className="flex items-center justify-between">
                <span className="text-sm text-gray-600 dark:text-gray-400">
                  {t('notifications.quickActions')}
                </span>
                
                <div className="flex items-center space-x-3">
                  <button
                    onClick={() => markAllReadMutation.mutate()}
                    disabled={markAllReadMutation.isPending}
                    className="flex items-center px-3 py-1 text-sm text-brand-600 hover:text-brand-700 dark:text-brand-400"
                  >
                    <CheckCheck className="h-4 w-4 mr-1" />
                    {t('notifications.markAllRead')}
                  </button>
                  
                  <button
                    onClick={() => clearReadMutation.mutate()}
                    disabled={clearReadMutation.isPending}
                    className="flex items-center px-3 py-1 text-sm text-red-600 hover:text-red-700 dark:text-red-400"
                  >
                    <Trash2 className="h-4 w-4 mr-1" />
                    {t('notifications.clearRead')}
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Notifications List */}
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700">
          {notificationsLoading ? (
            <div className="p-8 text-center">
              <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-brand-600 mx-auto"></div>
              <p className="mt-2 text-gray-600 dark:text-gray-400">{t('common.loading')}...</p>
            </div>
          ) : notifications?.results && notifications.results.length > 0 ? (
            <>
              {/* Select All Header */}
              <div className="p-4 border-b border-gray-200 dark:border-gray-700">
                <label className="flex items-center">
                  <input
                    type="checkbox"
                    checked={selectedIds.length === notifications.results.length}
                    onChange={handleSelectAll}
                    className="rounded border-gray-300 text-brand-600 focus:ring-brand-500"
                  />
                  <span className="ml-2 text-sm text-gray-600 dark:text-gray-400">
                    {t('notifications.selectAll')}
                  </span>
                </label>
              </div>

              {/* Notifications */}
              <div className="divide-y divide-gray-200 dark:divide-gray-700">
                {notifications.results.map((notification) => (
                  <div
                    key={notification.id}
                    className={`p-4 hover:bg-gray-50 dark:hover:bg-gray-700 transition-colors ${
                      !notification.is_read ? 'bg-brand-50 dark:bg-brand-800/20' : ''
                    }`}
                  >
                    <div className="flex items-start space-x-4">
                      <input
                        type="checkbox"
                        checked={selectedIds.includes(notification.id)}
                        onChange={(e) => handleSelectNotification(notification.id, e.target.checked)}
                        className="mt-1 rounded border-gray-300 text-brand-600 focus:ring-brand-500"
                      />

                      <div className="flex-shrink-0 mt-1">
                        {getPriorityIcon(notification.priority)}
                      </div>

                      <div
                        className="flex-1 cursor-pointer"
                        onClick={() => handleNotificationClick(notification)}
                      >
                        <div className="flex items-center space-x-2 mb-1">
                          <h3 className={`text-sm font-medium ${
                            !notification.is_read 
                              ? 'text-gray-900 dark:text-white' 
                              : 'text-gray-600 dark:text-gray-300'
                          }`}>
                            {notification.title}
                          </h3>
                          {!notification.is_read && (
                            <div className="w-2 h-2 bg-brand-600 rounded-full"></div>
                          )}
                        </div>

                        <p className="text-sm text-gray-600 dark:text-gray-400 mb-2">
                          {notification.message}
                        </p>

                        <div className="flex items-center space-x-3 text-xs">
                          {getPriorityBadge(notification.priority)}
                          {getTypeBadge(notification.notification_type)}
                          
                          <div className="flex items-center text-gray-500 dark:text-gray-400">
                            <Clock className="h-3 w-3 mr-1" />
                            {notification.time_ago}
                          </div>
                          
                          {notification.is_read && (
                            <div className="flex items-center text-green-600">
                              <Check className="h-3 w-3 mr-1" />
                              {t('notifications.read')}
                            </div>
                          )}
                        </div>
                      </div>

                      <div className="flex-shrink-0">
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            if (!notification.is_read) {
                              markReadMutation.mutate(notification.id)
                            }
                          }}
                          className="p-1 text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
                          title={notification.is_read ? t('notifications.read') : t('notifications.markRead')}
                        >
                          <Check className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>

              {/* Pagination */}
              {notifications.count > notifications.results.length && (
                <div className="p-4 border-t border-gray-200 dark:border-gray-700 flex items-center justify-between">
                  <p className="text-sm text-gray-600 dark:text-gray-400">
                    {t('common.showing')} {notifications.results.length} {t('common.of')} {notifications.count}
                  </p>
                  <div className="flex space-x-2">
                    {notifications.previous && (
                      <button
                        onClick={() => {/* Handle previous page */}}
                        className="px-3 py-1 text-sm border border-gray-300 rounded hover:bg-gray-50 dark:border-gray-600 dark:hover:bg-gray-700"
                      >
                        {t('common.previous')}
                      </button>
                    )}
                    {notifications.next && (
                      <button
                        onClick={() => {/* Handle next page */}}
                        className="px-3 py-1 text-sm border border-gray-300 rounded hover:bg-gray-50 dark:border-gray-600 dark:hover:bg-gray-700"
                      >
                        {t('common.next')}
                      </button>
                    )}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="p-8 text-center">
              <Bell className="h-12 w-12 text-gray-400 mx-auto mb-4" />
              <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-2">
                {t('notifications.noNotifications')}
              </h3>
              <p className="text-gray-600 dark:text-gray-400">
                {t('notifications.noNotificationsDescription')}
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default NotificationsPage