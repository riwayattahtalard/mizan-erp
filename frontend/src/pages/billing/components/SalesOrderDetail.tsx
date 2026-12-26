import React from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Edit, Send, FileText, Download, ClipboardList, Receipt, Calculator } from 'lucide-react'
import { toast } from 'react-hot-toast'

import { apiService } from '../../../services/api'
import QuoteTracking from './QuoteTracking'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDT } from '../../../utils/currency'
import { StatusBadge, salesOrderTone, FormSection } from './ui'
import { formatDate } from '../../../utils/date'

const SalesOrderDetail: React.FC = () => {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams()
  const queryClient = useQueryClient()

  const { data: salesOrder, isLoading, error } = useQuery({
    queryKey: ['sales-order', id],
    queryFn: () => apiService.get(`/billing/sales-orders/${id}/`),
    enabled: Boolean(id)
  })

  const convertMutation = useMutation({
    mutationFn: () => apiService.post(`/billing/sales-orders/${id}/convert_to_invoice/`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sales-order', id] })
      toast.success(t('billing.salesOrders.convertToInvoice') + ' réussi')
    },
    onError: (error: any) => {
      console.error('Error converting to invoice:', error)
      toast.error(error.response?.data?.message || 'Erreur lors de la conversion')
    }
  })

  const sendEmailMutation = useMutation({
    mutationFn: () => apiService.post(`/billing/sales-orders/${id}/send_by_email/`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sales-order', id] })
      toast.success(t('billing.salesOrders.emailSent'))
    },
    onError: (error: any) => {
      console.error('Error sending email:', error)
      toast.error(error.response?.data?.message || t('billing.salesOrders.emailError'))
    }
  })

  const handleConvertToInvoice = () => {
    if (window.confirm(t('billing.salesOrders.confirmConvert'))) {
      convertMutation.mutate()
    }
  }

  const handleSendByEmail = () => {
    if (window.confirm(t('billing.salesOrders.confirmSend'))) {
      sendEmailMutation.mutate()
    }
  }

  const handleDownloadPdf = async () => {
    try {
      await apiService.downloadSalesOrderPdf(salesOrder)
    } catch (e) {
      toast.error(t('billing.salesOrders.pdfError'))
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

  if (!salesOrder) {
    return (
      <div className="text-center py-12">
        <p className="text-gray-600">{t('billing.salesOrders.notFound')}</p>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-4">
          <Button variant="outline" onClick={() => navigate('/billing/sales-orders')}>
            <ArrowLeft className="h-4 w-4 mr-2" />
            {t('common.back')}
          </Button>
          <div>
            <h1 className="text-2xl font-bold text-gray-900">
              {t('billing.salesOrders.orderNumber')}: {salesOrder.order_number}
            </h1>
            <div className="flex items-center space-x-3 mt-1">
              <StatusBadge
                tone={salesOrderTone(salesOrder.status, salesOrder.is_expired)}
                label={salesOrder.is_expired ? t('billing.salesOrders.expired') : salesOrder.status_display}
              />
              <span className="text-gray-500">•</span>
              <span className="text-gray-600">
                {formatDate(salesOrder.order_date)}
              </span>
            </div>
          </div>
        </div>
        
        <div className="flex items-center space-x-2">
          <Button variant="outline" onClick={handleDownloadPdf}>
            <Download className="h-4 w-4 mr-2" />
            PDF
          </Button>

          {salesOrder.status === 'draft' && (
            <Button
              variant="outline"
              onClick={handleSendByEmail}
              disabled={sendEmailMutation.isPending}
            >
              <Send className="h-4 w-4 mr-2" />
              {t('billing.salesOrders.sendByEmail')}
            </Button>
          )}
          
          {salesOrder.status !== 'converted' && salesOrder.status !== 'cancelled' && (
            <Button
              variant="primary"
              onClick={handleConvertToInvoice}
              disabled={convertMutation.isPending}
              className="text-green-600 hover:text-green-700"
            >
              <FileText className="h-4 w-4 mr-2" />
              {t('billing.salesOrders.convertToInvoice')}
            </Button>
          )}
          
          <Link to={`/billing/sales-orders/${salesOrder.id}/edit`}>
            <Button variant="outline">
              <Edit className="h-4 w-4 mr-2" />
              {t('common.edit')}
            </Button>
          </Link>
        </div>
      </div>

      <QuoteTracking quote={salesOrder} />

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Order Information */}
        <div className="lg:col-span-2 space-y-6">
          <FormSection icon={ClipboardList} title={t('billing.salesOrders.orderInfo')} accent="orange">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <dt className="text-sm font-medium text-gray-500">{t('billing.salesOrders.contact')}</dt>
                  <dd className="mt-1 text-sm text-gray-900">{salesOrder.contact_name}</dd>
                  {salesOrder.contact_company && (
                    <dd className="text-sm text-gray-500">{salesOrder.contact_company}</dd>
                  )}
                </div>
                <div>
                  <dt className="text-sm font-medium text-gray-500">{t('billing.salesOrders.orderDate')}</dt>
                  <dd className="mt-1 text-sm text-gray-900">
                    {formatDate(salesOrder.order_date)}
                  </dd>
                </div>
                <div>
                  <dt className="text-sm font-medium text-gray-500">{t('billing.salesOrders.validityDate')}</dt>
                  <dd className="mt-1 text-sm text-gray-900">
                    {formatDate(salesOrder.validity_date)}
                    {salesOrder.days_until_expiry !== null && (
                      <span className={`ml-2 text-xs ${salesOrder.days_until_expiry < 0 ? 'text-red-600' : 'text-gray-500'}`}>
                        ({salesOrder.days_until_expiry < 0 
                          ? `Expiré depuis ${Math.abs(salesOrder.days_until_expiry)} jour(s)`
                          : `Expire dans ${salesOrder.days_until_expiry} jour(s)`
                        })
                      </span>
                    )}
                  </dd>
                </div>
                <div>
                  <dt className="text-sm font-medium text-gray-500">{t('billing.salesOrders.taxRegime')}</dt>
                  <dd className="mt-1 text-sm text-gray-900">
                    {t(`billing.salesOrders.taxRegimes.${salesOrder.tax_regime || 'normal'}`)}
                  </dd>
                </div>
              </div>
              {salesOrder.notes && (
                <div className="mt-4">
                  <dt className="text-sm font-medium text-gray-500">{t('billing.salesOrders.notes')}</dt>
                  <dd className="mt-1 text-sm text-gray-900 whitespace-pre-wrap dark:text-gray-100">{salesOrder.notes}</dd>
                </div>
              )}
          </FormSection>

          {/* Items */}
          <FormSection icon={Receipt} title={t('billing.salesOrders.items')} accent="purple">
              <div className="overflow-x-auto">
                <table className="table">
                  <thead className="table-header">
                    <tr>
                      <th className="table-head">{t('billing.salesOrders.itemDescription')}</th>
                      <th className="table-head text-right">{t('billing.salesOrders.quantity')}</th>
                      <th className="table-head text-right">{t('billing.salesOrders.unitPrice')}</th>
                      <th className="table-head text-right">TVA</th>
                      <th className="table-head text-right">FODEC</th>
                      <th className="table-head text-right">{t('billing.salesOrders.totalTTC')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {salesOrder.items?.map((item: any, index: number) => (
                      <tr key={index} className="table-row">
                        <td className="table-cell">{item.description}</td>
                        <td className="table-cell text-right">{item.quantity}</td>
                        <td className="table-cell text-right">{formatDT(item.unit_price)}</td>
                        <td className="table-cell text-right">{formatDT(item.tva_amount)}</td>
                        <td className="table-cell text-right">{formatDT(item.fodec_amount)}</td>
                        <td className="table-cell text-right font-medium">{formatDT(item.total_ttc)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
          </FormSection>
        </div>

        {/* Summary */}
        <div className="space-y-6">
          <FormSection icon={Calculator} title={t('billing.salesOrders.summary')} accent="orange">
              <div className="space-y-3">
                <div className="flex justify-between text-sm">
                  <span className="text-gray-600 dark:text-gray-400">{t('billing.salesOrders.subtotal')}</span>
                  <span className="font-medium">{formatDT(salesOrder.subtotal)}</span>
                </div>
                <div className="flex justify-between text-sm">
                  <span className="text-gray-600 dark:text-gray-400">Total TVA</span>
                  <span className="font-medium">{formatDT(salesOrder.total_tva)}</span>
                </div>
                <div className="flex justify-between text-sm">
                  <span className="text-gray-600 dark:text-gray-400">Total FODEC</span>
                  <span className="font-medium">{formatDT(salesOrder.total_fodec)}</span>
                </div>
                <div className="flex justify-between border-t border-gray-200 pt-3 text-lg font-bold text-gray-900 dark:border-gray-600 dark:text-gray-100">
                  <span>{t('billing.salesOrders.total')}</span>
                  <span className="text-orange-600 dark:text-orange-400">{formatDT(salesOrder.total_amount)}</span>
                </div>
              </div>
          </FormSection>
        </div>
      </div>
    </div>
  )
}

export default SalesOrderDetail