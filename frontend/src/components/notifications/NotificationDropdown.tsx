import React, { useState, useRef, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import {
  Bell,
  Check,
  CheckCheck,
  Trash2,
  Settings,
  Clock,
  AlertCircle,
  Info,
  Zap
} from 'lucide-react'

import {
  useNotifications,
  useNotificationStats,
  useMarkNotificationRead,
  useMarkAllNotificationsRead,
  useClearReadNotifications,
  Notification
} from '../../hooks/useNotifications'

interface NotificationDropdownProps {
  className?: string
}

const NotificationDropdown: React.FC<NotificationDropdownProps> = ({ className = '' }) => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [isOpen, setIsOpen] = useState(false)
  const [filter, setFilter] = useState<'all' | 'unread' | 'high_priority'>('all')
  const dropdownRef = useRef<HTMLDivElement>(null)

  const { data: stats, isLoading: statsLoading } = useNotificationStats()
  const { data: notifications, isLoading: notificationsLoading } = useNotifications({
    is_read: filter === 'unread' ? false : undefined,
    priority: filter === 'high_priority' ? 'high,urgent' : undefined
  })

  const markReadMutation = useMarkNotificationRead()
  const markAllReadMutation = useMarkAllNotificationsRead()
  const clearReadMutation = useClearReadNotifications()

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }

    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside)
    }

    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
    }
  }, [isOpen])

  const handleNotificationClick = async (notification: Notification) => {
    // Mark as read if not already read
    if (!notification.is_read) {
      await markReadMutation.mutateAsync(notification.id)
    }

    // Navigate based on action data
    if (notification.action_data.type === 'navigate' && notification.action_data.url) {
      navigate(notification.action_data.url)
    }

    setIsOpen(false)
  }

  const handleMarkAllRead = () => {
    markAllReadMutation.mutate()
  }

  const getPriorityIcon = (priority: string) => {
    switch (priority) {
      case 'urgent':
        return <AlertCircle className="h-4 w-4 text-red-500" />
      case 'high':
        return <Zap className="h-4 w-4 text-orange-500" />
      case 'medium':
        return <Info className="h-4 w-4 text-brand-500" />
      default:
        return <Clock className="h-4 w-4 text-gray-400" />
    }
  }

  const getPriorityColor = (priority: string) => {
    switch (priority) {
      case 'urgent':
        return 'border-l-red-500 bg-red-50'
      case 'high':
        return 'border-l-orange-500 bg-orange-50'
      case 'medium':
        return 'border-l-brand-500 bg-brand-50'
      default:
        return 'border-l-gray-300 bg-gray-50'
    }
  }

  const getFilteredNotifications = () => {
    if (!notifications?.results) return []

    switch (filter) {
      case 'unread':
        return notifications.results.filter(n => !n.is_read)
      case 'high_priority':
        return notifications.results.filter(n => ['high', 'urgent'].includes(n.priority))
      default:
        return notifications.results
    }
  }

  const filteredNotifications = getFilteredNotifications()
  const hasUnread = (stats?.unread_count || 0) > 0

  return (
    <div className={`relative ${className}`} ref={dropdownRef}>
      {/* Notification Bell Button */}
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="relative p-2 text-gray-400 hover:text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:text-gray-100 dark:hover:bg-gray-700 rounded-md transition-colors"
        title={t('notifications.title')}
      >
        <Bell className="h-5 w-5" />
        {hasUnread && (
          <span className="absolute -top-0.5 -right-0.5 inline-flex items-center justify-center px-2 py-1 text-xs font-bold leading-none text-white bg-red-600 rounded-full min-w-[18px]">
            {stats?.unread_count}
          </span>
        )}
      </button>

      {/* Dropdown Menu */}
      {isOpen && (
        <div className="absolute right-0 mt-2 w-96 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg shadow-lg z-50 max-h-96 overflow-hidden">
          {/* Header */}
          <div className="p-4 border-b border-gray-200 dark:border-gray-700">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white">
                {t('notifications.title')}
              </h3>
              <button
                onClick={() => navigate('/notifications')}
                className="text-sm text-brand-600 hover:text-brand-700 dark:text-brand-400"
              >
                {t('notifications.viewAll')}
              </button>
            </div>

            {/* Stats */}
            {!statsLoading && stats && (
              <div className="flex space-x-4 text-sm text-gray-600 dark:text-gray-400">
                <span>{t('notifications.total')}: {stats.total_count}</span>
                <span>{t('notifications.unread')}: {stats.unread_count}</span>
                <span>{t('notifications.today')}: {stats.today_count}</span>
              </div>
            )}

            {/* Filters */}
            <div className="flex space-x-2 mt-3">
              <button
                onClick={() => setFilter('all')}
                className={`px-3 py-1 text-xs rounded-full transition-colors ${
                  filter === 'all'
                    ? 'bg-brand-100 text-brand-800 dark:bg-brand-800 dark:text-brand-200'
                    : 'bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-gray-700 dark:text-gray-300'
                }`}
              >
                {t('notifications.filters.all')}
              </button>
              <button
                onClick={() => setFilter('unread')}
                className={`px-3 py-1 text-xs rounded-full transition-colors ${
                  filter === 'unread'
                    ? 'bg-brand-100 text-brand-800 dark:bg-brand-800 dark:text-brand-200'
                    : 'bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-gray-700 dark:text-gray-300'
                }`}
              >
                {t('notifications.filters.unread')}
              </button>
              <button
                onClick={() => setFilter('high_priority')}
                className={`px-3 py-1 text-xs rounded-full transition-colors ${
                  filter === 'high_priority'
                    ? 'bg-brand-100 text-brand-800 dark:bg-brand-800 dark:text-brand-200'
                    : 'bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-gray-700 dark:text-gray-300'
                }`}
              >
                {t('notifications.filters.highPriority')}
              </button>
            </div>

            {/* Actions */}
            <div className="flex items-center space-x-2 mt-3">
              {(stats?.unread_count ?? 0) > 0 && (
                <button
                  onClick={handleMarkAllRead}
                  disabled={markAllReadMutation.isPending}
                  className="flex items-center space-x-1 px-2 py-1 text-xs text-brand-600 hover:text-brand-700 dark:text-brand-400"
                >
                  <CheckCheck className="h-3 w-3" />
                  <span>{t('notifications.markAllRead')}</span>
                </button>
              )}
              
              <button
                onClick={() => navigate('/settings/notifications')}
                className="flex items-center space-x-1 px-2 py-1 text-xs text-gray-600 hover:text-gray-700 dark:text-gray-400"
              >
                <Settings className="h-3 w-3" />
                <span>{t('notifications.settings')}</span>
              </button>
            </div>
          </div>

          {/* Notifications List */}
          <div className="max-h-64 overflow-y-auto">
            {notificationsLoading ? (
              <div className="p-4 text-center text-gray-500 dark:text-gray-400">
                {t('common.loading')}...
              </div>
            ) : filteredNotifications.length === 0 ? (
              <div className="p-4 text-center text-gray-500 dark:text-gray-400">
                {t('notifications.noNotifications')}
              </div>
            ) : (
              filteredNotifications.map((notification) => (
                <div
                  key={notification.id}
                  onClick={() => handleNotificationClick(notification)}
                  className={`relative p-3 border-l-4 hover:bg-gray-50 dark:hover:bg-gray-700 cursor-pointer transition-colors ${
                    getPriorityColor(notification.priority)
                  } ${!notification.is_read ? 'bg-brand-50 dark:bg-brand-800/20' : ''}`}
                >
                  <div className="flex items-start space-x-3">
                    <div className="flex-shrink-0 mt-0.5">
                      {getPriorityIcon(notification.priority)}
                    </div>
                    
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center space-x-2">
                        <p className={`text-sm font-medium truncate ${
                          !notification.is_read 
                            ? 'text-gray-900 dark:text-white' 
                            : 'text-gray-600 dark:text-gray-300'
                        }`}>
                          {notification.title}
                        </p>
                        {!notification.is_read && (
                          <div className="w-2 h-2 bg-brand-600 rounded-full flex-shrink-0"></div>
                        )}
                      </div>
                      
                      <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 line-clamp-2">
                        {notification.message}
                      </p>
                      
                      <div className="mt-1 flex items-center space-x-2 text-xs text-gray-400 dark:text-gray-500">
                        <Clock className="h-3 w-3" />
                        <span>{notification.time_ago}</span>
                        {notification.is_read && (
                          <>
                            <span>•</span>
                            <Check className="h-3 w-3 text-green-500" />
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>

          {/* Footer */}
          {filteredNotifications.length > 0 && (
            <div className="p-3 border-t border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-750">
              <div className="flex items-center justify-between text-xs">
                <button
                  onClick={() => clearReadMutation.mutate()}
                  disabled={clearReadMutation.isPending}
                  className="text-red-600 hover:text-red-700 dark:text-red-400 flex items-center space-x-1"
                >
                  <Trash2 className="h-3 w-3" />
                  <span>{t('notifications.clearRead')}</span>
                </button>
                
                <button
                  onClick={() => navigate('/notifications')}
                  className="text-brand-600 hover:text-brand-700 dark:text-brand-400"
                >
                  {t('notifications.seeAll')} →
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default NotificationDropdown