import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, Search, Edit, Eye, Send, FileText, ClipboardList } from 'lucide-react'
import { toast } from 'react-hot-toast'
import { useServerSort, SortHead } from '../../../components/ui/SortHead'

import { apiService } from '../../../services/api'
import { formatDT } from '../../../utils/currency'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { PageHeader, FilterBar, StatusBadge, EmptyState, salesOrderTone } from './ui'
import { formatDate } from '../../../utils/date'

interface SalesOrder {
  id: number
  order_number: string
  contact_name: string
  contact_company: string
  order_date: string
  validity_date: string
  status: string
  status_display: string
  total_amount: number
  currency_symbol: string
  is_expired: boolean
  days_until_expiry: number
}

const SalesOrdersList: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchTerm, setSearchTerm] = useState('')
  const [currentPage, setCurrentPage] = useState(1)
  const { ordering, toggle } = useServerSort('-order_date')
  const onSort = (f: string) => { toggle(f); setCurrentPage(1) }

  const { data, isLoading, error } = useQuery({
    queryKey: ['sales-orders', { search: searchTerm, ordering, page: currentPage }],
    queryFn: () => apiService.get(`/billing/sales-orders/?search=${searchTerm}&ordering=${ordering}&page=${currentPage}`),
  })

  const salesOrders = data?.results || []
  const totalPages = Math.ceil((data?.count || 0) / 20)

  // Convert to invoice mutation
  const convertMutation = useMutation({
    mutationFn: (id: number) => apiService.post(`/billing/sales-orders/${id}/convert_to_invoice/`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sales-orders'] })
      toast.success(t('billing.salesOrders.convertToInvoice') + ' réussi')
    },
    onError: (error: any) => {
      console.error('Error converting to invoice:', error)
      toast.error(error.response?.data?.message || 'Erreur lors de la conversion')
    }
  })

  // Send by email mutation
  const sendEmailMutation = useMutation({
    mutationFn: (id: number) => apiService.post(`/billing/sales-orders/${id}/send_by_email/`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sales-orders'] })
      toast.success(t('billing.salesOrders.emailSent'))
    },
    onError: (error: any) => {
      console.error('Error sending email:', error)
      toast.error(error.response?.data?.message || t('billing.salesOrders.emailError'))
    }
  })

  const handleConvertToInvoice = (order: SalesOrder) => {
    if (window.confirm(t('billing.salesOrders.confirmConvert'))) {
      convertMutation.mutate(order.id)
    }
  }

  const handleSendByEmail = (order: SalesOrder) => {
    if (window.confirm(t('billing.salesOrders.confirmSend'))) {
      sendEmailMutation.mutate(order.id)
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
      <PageHeader
        icon={ClipboardList}
        title={t('billing.salesOrders.title')}
        subtitle={t('billing.salesOrders.subtitle', { count: data?.count || 0 })}
        accent="orange"
        actions={
          <Link to="/billing/sales-orders/new">
            <Button variant="primary">
              <Plus className="mr-2 h-4 w-4" />
              {t('billing.salesOrders.createOrder')}
            </Button>
          </Link>
        }
      />

      {/* Filters */}
      <FilterBar>
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <Input
            type="text"
            placeholder={t('common.search')}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="pl-10"
          />
        </div>
      </FilterBar>

      {/* Sales Orders Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="table-header">
              <tr>
                <SortHead field="order_number" ordering={ordering} onSort={onSort}>{t('billing.salesOrders.orderNumber')}</SortHead>
                <SortHead field="contact__name" ordering={ordering} onSort={onSort}>{t('billing.salesOrders.contact')}</SortHead>
                <SortHead field="order_date" ordering={ordering} onSort={onSort}>{t('billing.salesOrders.orderDate')}</SortHead>
                <SortHead field="validity_date" ordering={ordering} onSort={onSort}>{t('billing.salesOrders.validityDate')}</SortHead>
                <SortHead field="status" ordering={ordering} onSort={onSort}>{t('billing.salesOrders.statusLabel')}</SortHead>
                <SortHead field="total_amount" ordering={ordering} onSort={onSort}>{t('billing.salesOrders.amount')}</SortHead>
                <th className="table-head text-right">{t('common.actions')}</th>
              </tr>
            </thead>
            <tbody>
              {salesOrders.map((order: SalesOrder) => (
                <tr key={order.id} className="table-row">
                  <td className="table-cell">
                    <div>
                      <div className="font-medium text-gray-900">{order.order_number}</div>
                    </div>
                  </td>
                  <td className="table-cell">
                    <div>
                      <div className="font-medium text-gray-900">{order.contact_name}</div>
                      {order.contact_company && (
                        <div className="text-sm text-gray-500">{order.contact_company}</div>
                      )}
                    </div>
                  </td>
                  <td className="table-cell">
                    {formatDate(order.order_date)}
                  </td>
                  <td className="table-cell">
                    <div>
                      {formatDate(order.validity_date)}
                      {order.days_until_expiry !== null && (
                        <div className={`text-xs ${order.days_until_expiry < 0 ? 'text-red-600' : 'text-gray-500'}`}>
                          {order.days_until_expiry < 0 
                            ? `Expiré depuis ${Math.abs(order.days_until_expiry)} jour(s)`
                            : `Expire dans ${order.days_until_expiry} jour(s)`
                          }
                        </div>
                      )}
                    </div>
                  </td>
                  <td className="table-cell">
                    <StatusBadge
                      tone={salesOrderTone(order.status, order.is_expired)}
                      label={order.is_expired ? t('billing.salesOrders.expired') : order.status_display}
                    />
                  </td>
                  <td className="table-cell">
                    <div className="font-medium">
                      {formatDT(order.total_amount)}
                    </div>
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center justify-end space-x-2">
                      <Link to={`/billing/sales-orders/${order.id}`}>
                        <Button variant="outline" size="sm" title={t('common.view')}>
                          <Eye className="h-4 w-4" />
                        </Button>
                      </Link>
                      
                      {order.status === 'draft' && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => handleSendByEmail(order)}
                          disabled={sendEmailMutation.isPending}
                          title={t('billing.salesOrders.sendByEmail')}
                        >
                          <Send className="h-4 w-4" />
                        </Button>
                      )}
                      
                      {order.status !== 'converted' && order.status !== 'cancelled' && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => handleConvertToInvoice(order)}
                          disabled={convertMutation.isPending}
                          title={t('billing.salesOrders.convertToInvoice')}
                          className="text-green-600 hover:text-green-700"
                        >
                          <FileText className="h-4 w-4" />
                        </Button>
                      )}
                      
                      <Link to={`/billing/sales-orders/${order.id}/edit`}>
                        <Button variant="outline" size="sm" title={t('common.edit')}>
                          <Edit className="h-4 w-4" />
                        </Button>
                      </Link>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between border-t border-gray-200 px-6 py-4 dark:border-gray-700">
            <div className="text-sm text-gray-600 dark:text-gray-400">
              {t('common.pagination.showing', {
                start: ((currentPage - 1) * 20) + 1,
                end: Math.min(currentPage * 20, data?.count || 0),
                total: data?.count || 0,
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

        {salesOrders.length === 0 && (
          <EmptyState
            icon={ClipboardList}
            title={t('billing.salesOrders.title')}
            action={
              <Link to="/billing/sales-orders/new">
                <Button variant="primary">
                  <Plus className="mr-2 h-4 w-4" />
                  {t('billing.salesOrders.createOrder')}
                </Button>
              </Link>
            }
          />
        )}
      </div>
    </div>
  )
}

export default SalesOrdersList