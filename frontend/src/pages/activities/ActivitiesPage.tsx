import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { 
  Activity, 
  Calendar, 
  User, 
  Search,
  RefreshCw
} from 'lucide-react'

import { useAppSelector } from '../../store'
import apiService from '../../services/api'
import LoadingSpinner from '../../components/ui/LoadingSpinner'
import Button from '../../components/ui/Button'
import { formatDateTime } from '../../utils/date'
import PageTabs from '../../components/navigation/PageTabs'

const ONGLETS = [{ label: 'Notifications', href: '/notifications' }, { label: "Journal d'activité", href: '/activities' }]

const ActivitiesPage: React.FC = () => {
  const { t } = useTranslation()
  const { user, isAuthenticated } = useAppSelector((state) => state.auth)
  const { currentCompany } = useAppSelector((state) => state.company)
  const [searchTerm, setSearchTerm] = useState('')
  const [activityTypeFilter, setActivityTypeFilter] = useState('')

  // Only enable queries when we have proper authentication and company context
  const shouldEnableQueries = isAuthenticated && !!currentCompany && !!user

  // Fetch all activities
  const { 
    data: activities, 
    isLoading: activitiesLoading, 
    error: activitiesError,
    refetch: refetchActivities
  } = useQuery({
    queryKey: ['all-activities', currentCompany?.id, searchTerm, activityTypeFilter],
    queryFn: () => apiService.get('/dashboard/activities/', {
      params: {
        search: searchTerm,
        activity_type: activityTypeFilter,
        limit: 50 // Get more activities for the dedicated page
      }
    }),
    enabled: shouldEnableQueries,
    retry: 1,
    staleTime: 1 * 60 * 1000, // 1 minute
  })

  const activityTypes = [
    { value: '', label: 'All Activities' },
    { value: 'contact_created', label: 'Contact Created' },
    { value: 'contact_updated', label: 'Contact Updated' },
    { value: 'site_created', label: 'Site Created' },
    { value: 'site_updated', label: 'Site Updated' },
    { value: 'contract_created', label: 'Contract Created' },
    { value: 'contract_updated', label: 'Contract Updated' },
    { value: 'company_created', label: 'Company Created' },
    { value: 'company_updated', label: 'Company Updated' },
  ]

  const getActivityIcon = (activityType: string) => {
    if (activityType.includes('contact')) return User
    if (activityType.includes('site')) return Activity
    if (activityType.includes('contract')) return Calendar
    return Activity
  }

  const getActivityColor = (activityType: string) => {
    if (activityType.includes('created')) return 'bg-green-100 text-green-600'
    if (activityType.includes('updated')) return 'bg-brand-100 text-brand-600'
    if (activityType.includes('deleted')) return 'bg-red-100 text-red-600'
    return 'bg-gray-100 text-gray-600'
  }

  if (!isAuthenticated) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-center">
          <LoadingSpinner />
          <p className="mt-4 text-gray-500">Loading authentication...</p>
        </div>
      </div>
    )
  }

  if (!currentCompany) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-center">
          <Activity className="h-12 w-12 text-gray-400 mx-auto mb-4" />
          <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-2">
            No Company Selected
          </h3>
          <p className="text-gray-500 dark:text-gray-400">
            Please select a company to view activities.
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageTabs tabs={ONGLETS} />
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
            {t('activities.title', 'Recent Activities')}
          </h1>
          <p className="text-gray-600 dark:text-gray-400">
            {t('activities.subtitle', 'Track all activities in your company')}
          </p>
        </div>
        <Button
          onClick={() => refetchActivities()}
          variant="outline"
          size="sm"
          className="flex items-center space-x-2"
        >
          <RefreshCw className="h-4 w-4" />
          <span>Refresh</span>
        </Button>
      </div>

      {/* Filters */}
      <div className="bg-white dark:bg-gray-800 rounded-lg border border-gray-200 dark:border-gray-700 p-6">
        <div className="flex flex-col sm:flex-row gap-4">
          {/* Search */}
          <div className="flex-1">
            <div className="relative">
              <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                <Search className="h-5 w-5 text-gray-400" />
              </div>
              <input
                type="text"
                placeholder={t('activities.search', 'Search activities...')}
                className="block w-full pl-10 pr-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md leading-5 bg-white dark:bg-gray-750 placeholder-gray-500 focus:outline-none focus:placeholder-gray-400 focus:ring-1 focus:ring-brand-500 focus:border-brand-500 dark:text-white sm:text-sm"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
              />
            </div>
          </div>

          {/* Activity Type Filter */}
          <div className="sm:w-64">
            <select
              className="block w-full px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-750 focus:outline-none focus:ring-1 focus:ring-brand-500 focus:border-brand-500 dark:text-white sm:text-sm"
              value={activityTypeFilter}
              onChange={(e) => setActivityTypeFilter(e.target.value)}
            >
              {activityTypes.map((type) => (
                <option key={type.value} value={type.value}>
                  {type.label}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* Activities List */}
      <div className="bg-white dark:bg-gray-800 rounded-lg border border-gray-200 dark:border-gray-700">
        <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-700">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white flex items-center">
            <Activity className="h-5 w-5 mr-2" />
            {t('activities.list', 'Activity Log')}
          </h3>
        </div>

        <div className="p-6">
          {activitiesLoading ? (
            <div className="flex justify-center py-8">
              <LoadingSpinner />
            </div>
          ) : activitiesError ? (
            <div className="text-center py-8">
              <Activity className="h-12 w-12 text-gray-400 mx-auto mb-4" />
              <p className="text-gray-500">Error loading activities</p>
              <Button
                onClick={() => refetchActivities()}
                variant="outline"
                size="sm"
                className="mt-4"
              >
                Try Again
              </Button>
            </div>
          ) : activities?.length ? (
            <div className="space-y-4">
              {activities.map((activity: any, index: number) => {
                const IconComponent = getActivityIcon(activity.activity_type)
                const colorClasses = getActivityColor(activity.activity_type)
                
                return (
                  <div key={activity.id || index} className="flex items-start space-x-4 p-4 rounded-lg border border-gray-100 dark:border-gray-750 hover:border-gray-200 dark:hover:border-gray-600 transition-colors">
                    <div className={`flex-shrink-0 w-10 h-10 rounded-full flex items-center justify-center ${colorClasses}`}>
                      <IconComponent className="h-5 w-5" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium text-gray-900 dark:text-white">
                        {activity.description}
                      </p>
                      <div className="flex items-center space-x-2 mt-1">
                        <p className="text-xs text-gray-500 dark:text-gray-400">
                          {activity.user?.first_name} {activity.user?.last_name}
                        </p>
                        <span className="text-xs text-gray-400">•</span>
                        <p className="text-xs text-gray-500 dark:text-gray-400">
                          {formatDateTime(activity.timestamp)}
                        </p>
                        {activity.activity_type && (
                          <>
                            <span className="text-xs text-gray-400">•</span>
                            <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-gray-100 dark:bg-gray-700 text-gray-800 dark:text-gray-300">
                              {activity.activity_type.replace('_', ' ')}
                            </span>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          ) : (
            <div className="text-center py-8">
              <Activity className="h-12 w-12 text-gray-400 mx-auto mb-4" />
              <p className="text-gray-500">No activities found</p>
              <p className="text-gray-400 text-sm mt-2">
                Activities will appear here as you use the system
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default ActivitiesPage