import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useAppSelector } from '../store'
import { apiService } from '../services/api'
import { PaginatedResponse } from '../types/common'

export interface Notification {
  id: number
  title: string
  message: string
  notification_type: string
  priority: 'low' | 'medium' | 'high' | 'urgent'
  is_read: boolean
  read_at?: string
  created_at: string
  time_ago: string
  action_data: {
    type: string
    url?: string
    model?: string
    id?: number
  }
  recipient_name: string
  company_name: string
}

export interface NotificationStats {
  total_count: number
  unread_count: number
  today_count: number
  high_priority_count: number
  type_breakdown: Record<string, number>
  recent_notifications: Notification[]
}

export interface NotificationSettings {
  id?: number
  enabled: boolean
  contact_notifications: boolean
  site_notifications: boolean
  contract_notifications: boolean
  invoice_notifications: boolean
  user_notifications: boolean
  system_notifications: boolean
  quiet_hours_enabled: boolean
  quiet_hours_start?: string
  quiet_hours_end?: string
  weekend_notifications: boolean
}

export const useNotifications = (filters?: {
  is_read?: boolean
  type?: string
  priority?: string
  search?: string
}) => {
  const { isAuthenticated } = useAppSelector(state => state.auth)
  const { currentCompany } = useAppSelector(state => state.company)

  const shouldEnableQuery = isAuthenticated && !!currentCompany

  return useQuery<PaginatedResponse<Notification>>({
    queryKey: ['notifications', currentCompany?.id, filters],
    queryFn: () => apiService.get('/notifications/', { params: filters }),
    enabled: shouldEnableQuery,
    refetchInterval: 30000, // Refetch every 30 seconds
  })
}

export const useNotificationStats = () => {
  const { isAuthenticated } = useAppSelector(state => state.auth)
  const { currentCompany } = useAppSelector(state => state.company)

  const shouldEnableQuery = isAuthenticated && !!currentCompany

  return useQuery<NotificationStats>({
    queryKey: ['notification-stats', currentCompany?.id],
    queryFn: () => apiService.get('/notifications/stats/'),
    enabled: shouldEnableQuery,
    refetchInterval: 15000, // Refetch every 15 seconds for stats
  })
}

export const useNotificationSettings = () => {
  const { isAuthenticated } = useAppSelector(state => state.auth)
  const { currentCompany } = useAppSelector(state => state.company)

  const shouldEnableQuery = isAuthenticated && !!currentCompany

  return useQuery<NotificationSettings>({
    queryKey: ['notification-settings', currentCompany?.id],
    queryFn: () => apiService.get('/notification-settings/my_settings/'),
    enabled: shouldEnableQuery,
  })
}

export const useMarkNotificationRead = () => {
  const queryClient = useQueryClient()
  const { currentCompany } = useAppSelector(state => state.company)

  return useMutation({
    mutationFn: (notificationId: number) =>
      apiService.post(`/notifications/${notificationId}/mark_read/`),
    onSuccess: () => {
      // Invalidate and refetch notification queries
      queryClient.invalidateQueries({ queryKey: ['notifications', currentCompany?.id] })
      queryClient.invalidateQueries({ queryKey: ['notification-stats', currentCompany?.id] })
    }
  })
}

export const useMarkAllNotificationsRead = () => {
  const queryClient = useQueryClient()
  const { currentCompany } = useAppSelector(state => state.company)

  return useMutation({
    mutationFn: () => apiService.post('/notifications/mark_all_read/'),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notifications', currentCompany?.id] })
      queryClient.invalidateQueries({ queryKey: ['notification-stats', currentCompany?.id] })
    }
  })
}

export const useBulkNotificationAction = () => {
  const queryClient = useQueryClient()
  const { currentCompany } = useAppSelector(state => state.company)

  return useMutation({
    mutationFn: ({ notification_ids, action }: { 
      notification_ids: number[]
      action: 'mark_read' | 'mark_unread' | 'delete'
    }) => apiService.post('/notifications/bulk_action/', { notification_ids, action }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notifications', currentCompany?.id] })
      queryClient.invalidateQueries({ queryKey: ['notification-stats', currentCompany?.id] })
    }
  })
}

export const useUpdateNotificationSettings = () => {
  const queryClient = useQueryClient()
  const { currentCompany } = useAppSelector(state => state.company)

  return useMutation({
    mutationFn: (settings: Partial<NotificationSettings>) =>
      apiService.patch('/notification-settings/my_settings/', settings),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notification-settings', currentCompany?.id] })
    }
  })
}

export const useClearReadNotifications = () => {
  const queryClient = useQueryClient()
  const { currentCompany } = useAppSelector(state => state.company)

  return useMutation({
    mutationFn: () => apiService.delete('/notifications/clear_read/'),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notifications', currentCompany?.id] })
      queryClient.invalidateQueries({ queryKey: ['notification-stats', currentCompany?.id] })
    }
  })
}