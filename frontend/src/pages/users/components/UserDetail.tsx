import React from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, Link, useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { 
  ArrowLeft, Edit, Trash2, User, Mail, Phone, Calendar, 
  CheckCircle, XCircle 
} from 'lucide-react'

import { apiService } from '../../../services/api'
import { useAppSelector } from '../../../store'
import { MODULES } from '../../../config/modules'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDate } from '../../../utils/date'

const UserDetail: React.FC = () => {
  const { t } = useTranslation()
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const { currentCompany } = useAppSelector((state) => state.company)

  const { data: user, isLoading, error } = useQuery({
    queryKey: ['user', id],
    queryFn: () => apiService.getUser(Number(id)),
    enabled: Boolean(id),
  })

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: () => apiService.deleteUser(Number(id)),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['users'] })
      toast.success(t('users.messages.deleteSuccess'))
      navigate('/users')
    },
    onError: (error: any) => {
      console.error('Error deleting user:', error)
      toast.error(error.response?.data?.message || t('users.errors.deleteFailed'))
    }
  })

  const handleDelete = () => {
    if (user && window.confirm(t('users.confirmDelete', { name: user.full_name }))) {
      deleteMutation.mutate()
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (error || !user) {
    return (
      <div className="text-center py-12">
        <p className="text-red-600">{t('users.errors.notFound')}</p>
        <Link to="/users">
          <Button variant="outline" className="mt-4">
            {t('common.back')}
          </Button>
        </Link>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-4">
          <Button
            variant="outline"
            onClick={() => navigate('/users')}
            className="flex items-center"
          >
            <ArrowLeft className="h-4 w-4 mr-2" />
            {t('common.back')}
          </Button>
          <div className="flex items-center space-x-3">
            {user.avatar ? (
              <img 
                src={user.avatar} 
                alt={user.full_name}
                className="h-12 w-12 rounded-full"
              />
            ) : (
              <User className="h-12 w-12 text-gray-400 bg-gray-100 rounded-full p-2" />
            )}
            <div>
              <h1 className="text-2xl font-bold text-gray-900">{user.full_name}</h1>
              <p className="text-gray-600">@{user.username}</p>
            </div>
          </div>
        </div>
        
        <div className="flex items-center space-x-2">
          <Link to={`/users/${user.id}/edit`}>
            <Button variant="outline">
              <Edit className="h-4 w-4 mr-2" />
              {t('common.edit')}
            </Button>
          </Link>
          <Button 
            variant="outline" 
            onClick={handleDelete}
            disabled={deleteMutation.isPending}
            className="text-red-600 hover:text-red-700"
          >
            <Trash2 className="h-4 w-4 mr-2" />
            {t('common.delete')}
          </Button>
        </div>
      </div>

      {/* Status Badges */}
      <div className="flex items-center space-x-4">
        <span className={`inline-flex px-3 py-1 text-sm font-semibold rounded-full ${
          user.is_active ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'
        }`}>
          {user.is_active ? t('users.status.active') : t('users.status.inactive')}
        </span>
        
        <span className={`inline-flex px-3 py-1 text-sm font-semibold rounded-full ${
          user.is_superuser ? 'bg-red-100 text-red-800' :
          user.is_staff ? 'bg-brand-100 text-brand-800' :
          'bg-gray-100 text-gray-800'
        }`}>
          {user.is_superuser ? t('users.roles.superuser') :
           user.is_staff ? t('users.roles.staff') :
           t('users.roles.user')}
        </span>
      </div>

      {/* User Information Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Contact Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('users.contactInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="flex items-center space-x-3">
              <Mail className="h-5 w-5 text-gray-400" />
              <div>
                <label className="block text-sm font-medium text-gray-700">
                  {t('users.fields.email')}
                </label>
                <a href={`mailto:${user.email}`} className="text-brand-600 hover:text-brand-700">
                  {user.email}
                </a>
              </div>
            </div>
            
            {user.phone && (
              <div className="flex items-center space-x-3">
                <Phone className="h-5 w-5 text-gray-400" />
                <div>
                  <label className="block text-sm font-medium text-gray-700">
                    {t('users.fields.phone')}
                  </label>
                  <a href={`tel:${user.phone}`} className="text-brand-600 hover:text-brand-700">
                    {user.phone}
                  </a>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Account Information */}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium">{t('users.accountInformation')}</h3>
          </div>
          <div className="card-content space-y-4">
            <div className="flex items-center space-x-3">
              <Calendar className="h-5 w-5 text-gray-400" />
              <div>
                <label className="block text-sm font-medium text-gray-700">
                  {t('users.fields.dateJoined')}
                </label>
                <p className="text-gray-900">
                  {formatDate(user.date_joined)}
                </p>
              </div>
            </div>
            
            {user.last_login && (
              <div className="flex items-center space-x-3">
                <Calendar className="h-5 w-5 text-gray-400" />
                <div>
                  <label className="block text-sm font-medium text-gray-700">
                    {t('users.fields.lastLogin')}
                  </label>
                  <p className="text-gray-900">
                    {formatDate(user.last_login)}
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Statut du compte */}
      <div className="card">
        <div className="card-header">
          <h3 className="text-lg font-medium">Statut du compte</h3>
        </div>
        <div className="card-content">
          <div className="flex items-center space-x-3">
            {user.is_active ? (
              <CheckCircle className="h-5 w-5 text-green-500" />
            ) : (
              <XCircle className="h-5 w-5 text-red-500" />
            )}
            <div>
              <label className="block text-sm font-medium text-gray-700">
                {t('users.fields.isActive')}
              </label>
              <p className="text-gray-900">
                {user.is_active ? t('common.yes') : t('common.no')}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Sections accessibles (permissions par section, société courante) */}
      {(() => {
        const role = (user.company_roles || []).find((r: any) => r.company === currentCompany?.id)
        const isAdmin = user.is_superuser || ['super_admin', 'company_admin'].includes(role?.role)
        const full = isAdmin || !role || role.allowed_modules == null
        const allowed: string[] = role?.allowed_modules || []
        return (
          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-medium">{t('users.form.accessibleSections')}</h3>
            </div>
            <div className="card-content">
              {full ? (
                <p className="text-sm text-gray-600">{t('users.form.allSections')}</p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {MODULES.map((m) => {
                    const on = allowed.includes(m.key)
                    return (
                      <span key={m.key} className={`px-2.5 py-1 rounded-full text-xs font-medium ${on ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-400 line-through'}`}>
                        {m.label}
                      </span>
                    )
                  })}
                </div>
              )}
            </div>
          </div>
        )
      })()}
    </div>
  )
}

export default UserDetail
