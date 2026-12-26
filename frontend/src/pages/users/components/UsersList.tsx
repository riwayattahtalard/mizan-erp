import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, Edit, Trash2, Eye, Users, Shield, User } from 'lucide-react'
import { toast } from 'react-hot-toast'
import { clsx } from 'clsx'
import { useServerSort, SortHead } from '../../../components/ui/SortHead'

import { User as UserType, CompanyRole } from '../../../types/user'
import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDate } from '../../../utils/date'

// Le rôle affiché vient de UserCompanyRole (le modèle de permissions de
// l'application), pas des drapeaux Django is_staff/is_superuser : l'API des
// utilisateurs est ouverte à tout compte authentifié et ne les expose pas.
type RoleKey = CompanyRole['role']

const ROLE_BADGE: Record<string, string> = {
  super_admin: 'bg-red-100 text-red-800 dark:bg-red-900/35 dark:text-red-300',
  company_admin: 'bg-brand-100 text-brand-800 dark:bg-brand-800/35 dark:text-brand-300',
  manager: 'bg-amber-100 text-amber-800 dark:bg-amber-900/35 dark:text-amber-300',
  user: 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300',
  viewer: 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300',
}

/** Rôle le plus élevé détenu par l'utilisateur, `user` par défaut. */
const roleOf = (user: UserType): RoleKey => {
  const ranked: RoleKey[] = ['super_admin', 'company_admin', 'manager', 'user', 'viewer']
  const held = new Set((user.company_roles ?? []).map((r) => r.role))
  return ranked.find((role) => held.has(role)) ?? 'user'
}

const isAdminRole = (role: RoleKey) => role === 'super_admin' || role === 'company_admin'

const UsersList: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchTerm, setSearchTerm] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [currentPage, setCurrentPage] = useState(1)
  const [statusFilter, setStatusFilter] = useState('')
  const [roleFilter, setRoleFilter] = useState('')

  // Débounce de la recherche (évite le rechargement/perte de focus à chaque frappe).
  useEffect(() => {
    const h = setTimeout(() => { setDebouncedSearch(searchTerm.trim()); setCurrentPage(1) }, 300)
    return () => clearTimeout(h)
  }, [searchTerm])

  const { ordering, toggle } = useServerSort('first_name')
  const onSort = (f: string) => { toggle(f); setCurrentPage(1) }
  const { data, isLoading, error } = useQuery({
    queryKey: ['users', {
      search: debouncedSearch,
      page: currentPage,
      is_active: statusFilter,
      is_staff: roleFilter,
      ordering
    }],
    queryFn: () => apiService.getUsers({
      search: debouncedSearch || undefined,
      page: currentPage,
      is_active: statusFilter || undefined,
      is_staff: roleFilter || undefined,
      ordering
    }),
    placeholderData: keepPreviousData,
  })

  const users = data?.results || []
  const totalPages = Math.ceil((data?.count || 0) / 20)

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.deleteUser(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['users'] })
      toast.success(t('users.messages.deleteSuccess'))
    },
    onError: (error: any) => {
      console.error('Error deleting user:', error)
      toast.error(error.response?.data?.message || t('users.errors.deleteFailed'))
    }
  })

  const handleDelete = (user: UserType) => {
    if (window.confirm(t('users.confirmDelete', { name: user.full_name }))) {
      deleteMutation.mutate(user.id)
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-64">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (error) {
    return (
      <div className="text-center py-12">
        <p className="text-red-600">{t('errors.generic')}</p>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-3">
          <Users className="h-8 w-8 text-brand-600" />
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t('users.title')}</h1>
            <p className="text-gray-600 dark:text-gray-400">
              {t('users.subtitle', { count: data?.count || 0 })}
            </p>
          </div>
        </div>
        <Link to="/users/new">
          <Button variant="primary">
            <Plus className="h-4 w-4 mr-2" />
            {t('users.actions.create')}
          </Button>
        </Link>
      </div>

      {/* Filters */}
      <div className="flex items-center space-x-4">
        <div className="flex-1 max-w-md">
          <Input
            type="text"
            placeholder={t('users.search.placeholder')}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
          />
        </div>
        
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
        >
          <option value="">{t('users.filters.allStatuses')}</option>
          <option value="true">{t('users.status.active')}</option>
          <option value="false">{t('users.status.inactive')}</option>
        </select>
        
        <select
          value={roleFilter}
          onChange={(e) => setRoleFilter(e.target.value)}
          className="px-3 py-2 border border-gray-300 dark:border-gray-600 rounded-md shadow-sm focus:outline-none focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
        >
          <option value="">{t('users.filters.allRoles')}</option>
          <option value="false">{t('users.roles.user')}</option>
          <option value="true">{t('users.roles.staff')}</option>
        </select>
      </div>

      {/* Users Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="table-header">
              <tr>
                <SortHead field="first_name" ordering={ordering} onSort={onSort}>{t('users.fields.name')}</SortHead>
                <SortHead field="email" ordering={ordering} onSort={onSort}>{t('users.fields.email')}</SortHead>
                <th className="table-head">{t('users.fields.role')}</th>
                <SortHead field="last_login" ordering={ordering} onSort={onSort}>{t('users.fields.lastLogin')}</SortHead>
                <SortHead field="is_active" ordering={ordering} onSort={onSort}>{t('users.fields.status')}</SortHead>
                <th className="table-head">{t('common.actions')}</th>
              </tr>
            </thead>
            <tbody>
              {users.map((user: UserType) => (
                <tr key={user.id} className="table-row">
                  <td className="table-cell">
                    <div className="flex items-center space-x-3">
                      {user.avatar ? (
                        <img 
                          src={user.avatar} 
                          alt={user.full_name}
                          className="h-8 w-8 rounded-full"
                        />
                      ) : (
                        <User className="h-8 w-8 text-gray-400 bg-gray-100 dark:bg-gray-700 rounded-full p-1" />
                      )}
                      <div>
                        <div className="font-medium text-gray-900 dark:text-white">{user.full_name}</div>
                        <div className="text-sm text-gray-500 dark:text-gray-400">@{user.username}</div>
                      </div>
                    </div>
                  </td>
                  <td className="table-cell">
                    <a href={`mailto:${user.email}`} className="text-brand-600 dark:text-brand-400 hover:text-blue-755">
                      {user.email}
                    </a>
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center space-x-1">
                      {isAdminRole(roleOf(user)) && (
                        <Shield className={clsx(
                          'h-4 w-4',
                          roleOf(user) === 'super_admin' ? 'text-red-500' : 'text-brand-500',
                        )} />
                      )}
                      <span className={clsx(
                        'inline-flex px-2 py-1 text-xs font-semibold rounded-full',
                        ROLE_BADGE[roleOf(user)] ?? ROLE_BADGE.user,
                      )}>
                        {t(`userRoles.roles.${roleOf(user)}`)}
                      </span>
                    </div>
                  </td>
                  <td className="table-cell">
                    {user.last_login ? (
                      <div className="text-sm text-gray-900 dark:text-gray-100">
                        {formatDate(user.last_login)}
                      </div>
                    ) : (
                      <span className="text-gray-500 dark:text-gray-400">{t('users.neverLoggedIn')}</span>
                    )}
                  </td>
                  <td className="table-cell">
                    <span className={`inline-flex px-2 py-1 text-xs font-semibold rounded-full ${
                      user.is_active ? 'bg-green-100 text-green-800 dark:bg-green-900/35 dark:text-green-300' : 'bg-red-100 text-red-800 dark:bg-red-900/35 dark:text-red-300'
                    }`}>
                      {user.is_active ? t('users.status.active') : t('users.status.inactive')}
                    </span>
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center space-x-2">
                      <Link to={`/users/${user.id}`}>
                        <Button variant="outline" size="sm" title={t('common.view')}>
                          <Eye className="h-4 w-4" />
                        </Button>
                      </Link>
                      <Link to={`/users/${user.id}/edit`}>
                        <Button variant="outline" size="sm" title={t('common.edit')}>
                          <Edit className="h-4 w-4" />
                        </Button>
                      </Link>
                      <Button 
                        variant="outline" 
                        size="sm" 
                        onClick={() => handleDelete(user)}
                        disabled={deleteMutation.isPending}
                        title={t('common.delete')}
                        className="text-red-600 hover:text-red-700"
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between px-6 py-4 border-t border-gray-200 dark:border-gray-750">
            <div className="text-sm text-gray-700 dark:text-gray-300">
              {t('common.pagination.showing', {
                start: ((currentPage - 1) * 20) + 1,
                end: Math.min(currentPage * 20, data?.count || 0),
                total: data?.count || 0
              })}
            </div>
            <div className="flex items-center space-x-2">
              <Button
                variant="outline"
                size="sm"
                disabled={currentPage === 1}
                onClick={() => setCurrentPage(currentPage - 1)}
              >
                {t('common.previous')}
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={currentPage === totalPages}
                onClick={() => setCurrentPage(currentPage + 1)}
              >
                {t('common.next')}
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default UsersList
