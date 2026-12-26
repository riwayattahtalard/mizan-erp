import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, Filter, Edit, Trash2, Eye } from 'lucide-react'
import { toast } from 'react-hot-toast'

import { Company } from '../../types/company'
import { apiService } from '../../services/api'
import Button from '../../components/ui/Button'
import Input from '../../components/ui/Input'
import LoadingSpinner from '../../components/ui/LoadingSpinner'

const CompaniesList: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchTerm, setSearchTerm] = useState('')
  const [currentPage, setCurrentPage] = useState(1)

  const pageSize = 20
  const { data, isLoading, error } = useQuery({
    queryKey: ['companies', { search: searchTerm, page: currentPage, page_size: pageSize }],
    queryFn: () => apiService.getCompanies({ search: searchTerm, page: currentPage, page_size: pageSize }),
  })

  const companies = data?.results || []
  const totalPages = Math.ceil((data?.count || 0) / pageSize)

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.deleteCompany(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['companies'] })
      toast.success(t('companies.messages.deleteSuccess'))
    },
    onError: (error: any) => {
      console.error('Error deleting company:', error)
      toast.error(error.response?.data?.message || t('companies.errors.deleteFailed'))
    }
  })

  const handleDelete = (company: Company) => {
    if (window.confirm(t('companies.confirmDelete', { name: company.name }))) {
      deleteMutation.mutate(company.id)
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
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t('companies.title')}</h1>
          <p className="text-gray-600 dark:text-gray-400">Manage your companies and their settings</p>
        </div>
        <Link to="/companies/new">
          <Button variant="primary">
            <Plus className="h-4 w-4 mr-2" />
            {t('companies.createCompany')}
          </Button>
        </Link>
      </div>

      {/* Filters */}
      <div className="flex items-center space-x-4">
        <div className="flex-1 max-w-md">
          <Input
            type="text"
            placeholder={t('common.search')}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
          />
        </div>
        <Button variant="outline">
          <Filter className="h-4 w-4 mr-2" />
          {t('common.filter')}
        </Button>
      </div>

      {/* Companies Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="table-header">
              <tr>
                <th className="table-head">{t('companies.fields.name')}</th>
                <th className="table-head">{t('companies.fields.registrationNumber')}</th>
                <th className="table-head">{t('companies.fields.email')}</th>
                <th className="table-head">{t('companies.fields.phone')}</th>
                <th className="table-head">{t('common.status')}</th>
                <th className="table-head">{t('common.actions')}</th>
              </tr>
            </thead>
            <tbody>
              {companies.map((company: any) => (
                <tr key={company.id} className="table-row">
                  <td className="table-cell">
                    <div>
                      <div className="font-medium text-gray-900 dark:text-white">{company.name}</div>
                      {company.description && (
                        <div className="text-sm text-gray-500 dark:text-gray-400">{company.description}</div>
                      )}
                    </div>
                  </td>
                  <td className="table-cell dark:text-gray-150">{company.registration_number}</td>
                  <td className="table-cell dark:text-gray-150">{company.email}</td>
                  <td className="table-cell dark:text-gray-150">{company.phone}</td>
                  <td className="table-cell">
                    <span className={`inline-flex px-2 py-1 text-xs font-semibold rounded-full ${
                      company.is_active 
                        ? 'bg-green-100 text-green-800 dark:bg-green-900/35 dark:text-green-300' 
                        : 'bg-red-100 text-red-800 dark:bg-red-900/35 dark:text-red-300'
                    }`}>
                      {company.is_active ? t('common.active') : t('common.inactive')}
                    </span>
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center space-x-2">
                      <Link to={`/companies/${company.id}`}>
                        <Button variant="outline" size="sm" title={t('common.view')}>
                          <Eye className="h-4 w-4" />
                        </Button>
                      </Link>
                      <Link to={`/companies/${company.id}/edit`}>
                        <Button variant="outline" size="sm" title={t('common.edit')}>
                          <Edit className="h-4 w-4" />
                        </Button>
                      </Link>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handleDelete(company)}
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
              Showing {((currentPage - 1) * pageSize) + 1} to {Math.min(currentPage * pageSize, data?.count || 0)} of {data?.count || 0} results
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

export default CompaniesList
