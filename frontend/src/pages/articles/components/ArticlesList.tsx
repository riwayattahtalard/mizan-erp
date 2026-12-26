import React, { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { 
  Plus, 
  Search, 
  Edit, 
  Trash2, 
  Eye, 
  Package, 
  Copy,
  BarChart3,
  ShoppingCart,
  Package2
} from 'lucide-react'
import { toast } from 'react-hot-toast'

import { Article } from '../../../types/article'
import { formatDT } from '../../../utils/currency'
import { apiService } from '../../../services/api'
import { useServerSort, SortHead } from '../../../components/ui/SortHead'
import Button from '../../../components/ui/Button'
import Input from '../../../components/ui/Input'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'

/** Réponse de GET /articles/articles/stats/. */
interface ArticleStats {
  total_articles: number
  can_be_sold: number
  can_be_purchased: number
  with_barcode: number
  by_type: Record<string, { name: string; count: number }>
}

const ArticlesList: React.FC = () => {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchTerm, setSearchTerm] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [currentPage, setCurrentPage] = useState(1)
  const [articleTypeFilter, setArticleTypeFilter] = useState('')
  const [canBeSoldFilter, setCanBeSoldFilter] = useState('')
  const [showStats, setShowStats] = useState(false)

  // Débounce : on ne relance la requête que 300ms après la dernière frappe (et on
  // revient à la page 1). Évite de recharger la liste — et de perdre le focus de
  // l'input — à chaque lettre tapée.
  useEffect(() => {
    const h = setTimeout(() => { setDebouncedSearch(searchTerm.trim()); setCurrentPage(1) }, 300)
    return () => clearTimeout(h)
  }, [searchTerm])

  const pageSize = 20
  const { ordering, toggle } = useServerSort('name')
  const onSort = (f: string) => { toggle(f); setCurrentPage(1) }
  const { data, isLoading, error } = useQuery({
    queryKey: ['articles', {
      search: debouncedSearch,
      page: currentPage,
      page_size: pageSize,
      article_type: articleTypeFilter,
      can_be_sold: canBeSoldFilter,
      ordering
    }],
    queryFn: () => apiService.getArticles({
      search: debouncedSearch || undefined,
      page: currentPage,
      page_size: pageSize,
      article_type: articleTypeFilter || undefined,
      can_be_sold: canBeSoldFilter || undefined,
      ordering
    }),
    placeholderData: keepPreviousData,
  })

  const { data: statsData } = useQuery<ArticleStats>({
    queryKey: ['articleStats'],
    queryFn: () => apiService.getArticleStats(),
    enabled: showStats,
  })

  const articles = data?.results || []
  const totalPages = Math.ceil((data?.count || 0) / pageSize)

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.deleteArticle(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['articles'] })
      queryClient.invalidateQueries({ queryKey: ['articleStats'] })
      toast.success(t('articles.messages.deleteSuccess'))
    },
    onError: (error: any) => {
      console.error('Error deleting article:', error)
      toast.error(error.response?.data?.message || t('articles.errors.deleteFailed'))
    },
  })

  // Duplicate mutation
  const duplicateMutation = useMutation({
    mutationFn: (id: number) => apiService.duplicateArticle(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['articles'] })
      queryClient.invalidateQueries({ queryKey: ['articleStats'] })
      toast.success(t('articles.messages.duplicateSuccess'))
    },
    onError: (error: any) => {
      console.error('Error duplicating article:', error)
      toast.error(error.response?.data?.message || t('articles.errors.duplicateFailed'))
    },
  })

  const handleDelete = (id: number) => {
    if (confirm(t('articles.confirmDelete', { name: 'cet article' }))) {
      deleteMutation.mutate(id)
    }
  }

  const handleDuplicate = (id: number) => {
    duplicateMutation.mutate(id)
  }

  const handlePageChange = (page: number) => {
    if (page >= 1 && page <= totalPages) {
      setCurrentPage(page)
    }
  }

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault()
    setCurrentPage(1)
  }

  const getTypeColor = (type: string) => {
    switch (type) {
      case 'stockable_product':
        return 'bg-brand-100 text-brand-800'
      case 'service':
        return 'bg-green-100 text-green-800'
      case 'consumable':
        return 'bg-yellow-100 text-yellow-800'
      default:
        return 'bg-gray-100 text-gray-800'
    }
  }

  const formatPrice = (price: string) => formatDT(price)

  if (isLoading) {
    return (
      <div className="p-6">
        <LoadingSpinner />
      </div>
    )
  }

  if (error) {
    return (
      <div className="p-6">
        <div className="bg-red-50 border border-red-200 rounded-md p-4">
          <p className="text-red-800">{t('articles.errors.loadFailed')}</p>
        </div>
      </div>
    )
  }

  return (
    <div className="p-6">
      {/* Header */}
      <div className="mb-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-gray-900 dark:text-white">{t('articles.title')}</h1>
            <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
              {t('articles.createArticleDescription')}
            </p>
          </div>
          <div className="flex items-center space-x-3">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setShowStats(!showStats)}
              className="flex items-center space-x-2"
            >
              <BarChart3 className="h-4 w-4" />
              <span>{t('articles.showStats')}</span>
            </Button>
            <Link to="/articles/new">
              <Button className="flex items-center space-x-2">
                <Plus className="h-4 w-4" />
                <span>{t('articles.actions.create')}</span>
              </Button>
            </Link>
          </div>
        </div>
      </div>

      {/* Stats Panel */}
      {showStats && statsData && (
        <div className="mb-6 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">Statistiques des Articles</h3>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="text-center">
              <div className="text-2xl font-bold text-brand-600">{statsData.total_articles}</div>
              <div className="text-sm text-gray-500">Total Articles</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-green-600">{statsData.can_be_sold}</div>
              <div className="text-sm text-gray-500">Vendables</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-orange-600">{statsData.can_be_purchased}</div>
              <div className="text-sm text-gray-500">Achetables</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-purple-600">{statsData.with_barcode}</div>
              <div className="text-sm text-gray-500">Avec Code-barres</div>
            </div>
          </div>
          <div className="mt-4 pt-4 border-t border-gray-200">
            <h4 className="font-medium text-gray-900 mb-2">Par Type:</h4>
            <div className="grid grid-cols-3 gap-4 text-sm">
              {Object.entries(statsData.by_type).map(([key, value]) => (
                <div key={key} className="text-center">
                  <div className="font-semibold text-gray-900">{value.count}</div>
                  <div className="text-gray-500">{value.name}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Filters */}
      <div className="mb-6 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4">
        <form onSubmit={handleSearch} className="flex flex-wrap items-center gap-4">
          <div className="flex-1 min-w-64">
            <Input
              type="text"
              placeholder={t('articles.search.placeholder')}
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full"
            />
          </div>
          <div className="flex items-center space-x-3">
            <select
              value={articleTypeFilter}
              onChange={(e) => {
                setArticleTypeFilter(e.target.value)
                setCurrentPage(1)
              }}
              className="rounded-md border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
            >
              <option value="">{t('articles.filters.allTypes')}</option>
              <option value="stockable_product">{t('articles.types.stockable_product')}</option>
              <option value="service">{t('articles.types.service')}</option>
              <option value="consumable">{t('articles.types.consumable')}</option>
            </select>
            <select
              value={canBeSoldFilter}
              onChange={(e) => {
                setCanBeSoldFilter(e.target.value)
                setCurrentPage(1)
              }}
              className="rounded-md border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 focus:border-brand-500 bg-white dark:bg-gray-700 dark:text-white"
            >
              <option value="">{t('articles.filters.allStatuses')}</option>
              <option value="true">{t('articles.filters.sellable')}</option>
              <option value="false">{t('articles.filters.nonSellable')}</option>
            </select>
            <Button type="submit" size="sm" className="flex items-center space-x-2">
              <Search className="h-4 w-4" />
              <span>{t('common.search')}</span>
            </Button>
          </div>
        </form>
      </div>

      {/* Articles Table */}
      <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                <SortHead field="name" ordering={ordering} onSort={onSort} className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Article
                </SortHead>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Type
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Catégorie
                </th>
                <SortHead field="sale_price" ordering={ordering} onSort={onSort} className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Prix de vente
                </SortHead>
                <SortHead field="cost" ordering={ordering} onSort={onSort} className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Coût
                </SortHead>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Marge
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Statut
                </th>
                <th className="px-6 py-3 text-right text-xs font-medium text-gray-500 uppercase tracking-wider">
                  {t('common.actions')}
                </th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {articles.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-6 py-12 text-center">
                    <Package className="h-12 w-12 text-gray-300 mx-auto mb-4" />
                    <p className="text-gray-500">{t('articles.noArticles')}</p>
                  </td>
                </tr>
              ) : (
                articles.map((article: Article) => (
                  <tr key={article.id} className="hover:bg-gray-50 dark:hover:bg-gray-750">
                    <td className="px-6 py-4">
                      <div className="flex items-center">
                        <div className="flex-shrink-0">
                          <div className="h-10 w-10 rounded-lg bg-brand-100 flex items-center justify-center">
                            {article.article_type === 'service' ? (
                              <Package2 className="h-5 w-5 text-brand-600" />
                            ) : (
                              <Package className="h-5 w-5 text-brand-600" />
                            )}
                          </div>
                        </div>
                        <div className="ml-4">
                          <div className="text-sm font-medium text-gray-900 dark:text-white">{article.name}</div>
                          {article.barcode && (
                            <div className="text-sm text-gray-500">Code: {article.barcode}</div>
                          )}
                          {article.unit_of_measure_name && (
                            <div className="text-xs text-gray-400">Unité: {article.unit_of_measure_name}</div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-6 py-4">
                      <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${getTypeColor(article.article_type)}`}>
                        {article.article_type_display}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-sm text-gray-900 dark:text-gray-100">
                      {article.category_name || 'Non catégorisé'}
                    </td>
                    <td className="px-6 py-4 text-sm text-gray-900 dark:text-gray-100">
                      {formatPrice(article.sale_price)}
                    </td>
                    <td className="px-6 py-4 text-sm text-gray-900 dark:text-gray-100">
                      {formatPrice(article.cost)}
                    </td>
                    <td className="px-6 py-4 text-sm">
                      <span className={`font-medium ${
                        article.profit_margin > 0 
                          ? 'text-green-600' 
                          : article.profit_margin < 0 
                          ? 'text-red-600' 
                          : 'text-gray-900'
                      }`}>
                        {article.profit_margin.toFixed(1)}%
                      </span>
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex flex-col space-y-1">
                        {article.can_be_sold && (
                          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs bg-green-100 text-green-800">
                            <ShoppingCart className="h-3 w-3 mr-1" />
                            Vendable
                          </span>
                        )}
                        {article.can_be_purchased && (
                          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs bg-brand-100 text-brand-800">
                            <Package className="h-3 w-3 mr-1" />
                            Achetable
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap text-right text-sm font-medium">
                      <div className="flex items-center justify-end space-x-2">
                        <Link to={`/articles/${article.id}`}>
                          <Button variant="ghost" size="sm">
                            <Eye className="h-4 w-4" />
                          </Button>
                        </Link>
                        <Link to={`/articles/${article.id}/edit`}>
                          <Button variant="ghost" size="sm">
                            <Edit className="h-4 w-4" />
                          </Button>
                        </Link>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => handleDuplicate(article.id)}
                          disabled={duplicateMutation.isPending}
                        >
                          <Copy className="h-4 w-4" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => handleDelete(article.id)}
                          disabled={deleteMutation.isPending}
                        >
                          <Trash2 className="h-4 w-4 text-red-600" />
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="bg-white dark:bg-gray-800 px-4 py-3 flex items-center justify-between border-t border-gray-200 dark:border-gray-700 sm:px-6">
            <div className="flex-1 flex justify-between sm:hidden">
              <Button
                variant="outline"
                onClick={() => handlePageChange(currentPage - 1)}
                disabled={currentPage <= 1}
              >
                Précédent
              </Button>
              <Button
                variant="outline"
                onClick={() => handlePageChange(currentPage + 1)}
                disabled={currentPage >= totalPages}
              >
                Suivant
              </Button>
            </div>
            <div className="hidden sm:flex-1 sm:flex sm:items-center sm:justify-between">
              <div>
                <p className="text-sm text-gray-700">
                  Page <span className="font-medium">{currentPage}</span> sur{' '}
                  <span className="font-medium">{totalPages}</span>
                </p>
              </div>
              <div>
                <nav className="relative z-0 inline-flex rounded-md shadow-sm -space-x-px">
                  {Array.from({ length: Math.min(5, totalPages) }, (_, i) => {
                    const page = i + 1
                    return (
                      <button
                        key={page}
                        onClick={() => handlePageChange(page)}
                        className={`relative inline-flex items-center px-4 py-2 border text-sm font-medium ${
                          page === currentPage
                            ? 'z-10 bg-brand-50 border-brand-500 text-brand-600 dark:bg-brand-800/50 dark:border-brand-500 dark:text-brand-200'
                            : 'bg-white border-gray-300 text-gray-500 hover:bg-gray-50 dark:bg-gray-800 dark:border-gray-700 dark:text-gray-400 dark:hover:bg-gray-700'
                        } ${page === 1 ? 'rounded-l-md' : ''} ${
                          page === Math.min(5, totalPages) ? 'rounded-r-md' : ''
                        }`}
                      >
                        {page}
                      </button>
                    )
                  })}
                </nav>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default ArticlesList