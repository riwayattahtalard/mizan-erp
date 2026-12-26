import React, { useEffect, useRef, useState } from 'react'
import { Combobox } from '@headlessui/react'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Check, ChevronsUpDown, Loader2, Search, X } from 'lucide-react'
import { clsx } from 'clsx'

import { apiService } from '../../services/api'

export interface ArticleOption {
  id: number
  name: string
  sale_price?: string | number
}

interface PaginatedArticles {
  count: number
  next: string | null
  previous: string | null
  results: ArticleOption[]
}

interface ArticleSelectProps {
  value: number | string | null
  onChange: (article: ArticleOption | null) => void
  label?: string
  required?: boolean
  disabled?: boolean
  placeholder?: string
  pageSize?: number
  // Texte libre : ce qui est tapé quand aucun article du catalogue n'est choisi.
  // Permet de saisir un produit hors catalogue directement dans le champ Article.
  freeText?: string
  onFreeTextChange?: (text: string) => void
}

const ArticleSelect: React.FC<ArticleSelectProps> = ({
  value,
  onChange,
  label,
  required,
  disabled,
  placeholder,
  pageSize = 25,
  freeText,
  onFreeTextChange,
}) => {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const listRef = useRef<HTMLUListElement>(null)

  // Debounce the search input so we don't hit the API on every keystroke.
  useEffect(() => {
    const handle = setTimeout(() => setDebouncedQuery(query.trim()), 300)
    return () => clearTimeout(handle)
  }, [query])

  const {
    data,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
    isLoading,
  } = useInfiniteQuery({
    queryKey: ['articles', 'select', debouncedQuery],
    queryFn: ({ pageParam = 1 }) =>
      apiService.get<PaginatedArticles>('/articles/articles/', {
        params: {
          page: pageParam,
          page_size: pageSize,
          ...(debouncedQuery ? { search: debouncedQuery } : {}),
        },
      }),
    initialPageParam: 1,
    getNextPageParam: (lastPage, allPages) =>
      lastPage.next ? allPages.length + 1 : undefined,
  })

  const articles: ArticleOption[] = data?.pages.flatMap((page) => page.results) ?? []

  // When editing, `value` may reference an article that isn't on the first page.
  const { data: selectedArticle } = useQuery({
    queryKey: ['article', 'select', value],
    queryFn: () => apiService.get<ArticleOption>(`/articles/articles/${value}/`),
    enabled: Boolean(value) && !articles.some((a) => a.id === Number(value)),
  })

  const resolvedSelected =
    articles.find((a) => a.id === Number(value)) ?? selectedArticle ?? null

  const handleScroll = (e: React.UIEvent<HTMLUListElement>) => {
    const el = e.currentTarget
    if (
      el.scrollHeight - el.scrollTop - el.clientHeight < 80 &&
      hasNextPage &&
      !isFetchingNextPage
    ) {
      fetchNextPage()
    }
  }

  const renderLabel = (article: ArticleOption) =>
    article.sale_price != null ? `${article.name} - ${article.sale_price}` : article.name

  return (
    <div className="space-y-1">
      {label && (
        <label className="block text-sm font-medium text-gray-700">
          {label}
          {required && <span className="text-red-500 ml-1">*</span>}
        </label>
      )}
      <Combobox
        value={resolvedSelected}
        onChange={(article: ArticleOption | null) => onChange(article)}
        disabled={disabled}
        nullable
      >
        <div className="relative">
          <div className="relative">
            <Combobox.Input
              className="input w-full pr-10"
              placeholder={placeholder ?? t('common.selectOption')}
              displayValue={(article: ArticleOption | null) =>
                article ? renderLabel(article) : (freeText ?? '')
              }
              onChange={(e) => {
                setQuery(e.target.value)
                // Aucun article sélectionné -> on conserve le texte tapé comme produit libre.
                onFreeTextChange?.(e.target.value)
              }}
            />
            {resolvedSelected && !disabled && (
              <button
                type="button"
                onClick={() => { onChange(null); setQuery('') }}
                title="Vider l'article (produit libre)"
                className="absolute inset-y-0 right-7 flex items-center text-gray-400 hover:text-gray-600"
              >
                <X className="h-4 w-4" />
              </button>
            )}
            <Combobox.Button className="absolute inset-y-0 right-0 flex items-center pr-2">
              <ChevronsUpDown className="h-4 w-4 text-gray-400" aria-hidden="true" />
            </Combobox.Button>
          </div>

          <Combobox.Options
            ref={listRef}
            onScroll={handleScroll}
            className="absolute z-20 mt-1 max-h-60 w-full overflow-auto rounded-md bg-white py-1 text-sm shadow-lg ring-1 ring-black ring-opacity-5 focus:outline-none"
          >
            {/* Produit libre : aucune référence du catalogue, on saisit juste la Description */}
            <Combobox.Option
              value={null}
              className={({ active }) =>
                clsx('cursor-pointer select-none py-2 px-3 italic', active ? 'bg-brand-600 text-white' : 'text-gray-500')
              }
            >
              — Aucun (produit libre, à saisir dans Description) —
            </Combobox.Option>
            {isLoading ? (
              <div className="flex items-center justify-center gap-2 px-3 py-4 text-gray-500">
                <Loader2 className="h-4 w-4 animate-spin" />
                {t('common.loading')}
              </div>
            ) : articles.length === 0 ? (
              <div className="flex items-center gap-2 px-3 py-4 text-gray-500">
                <Search className="h-4 w-4" />
                Aucun article du catalogue — saisissez le produit dans « Description ».
              </div>
            ) : (
              <>
                {articles.map((article) => (
                  <Combobox.Option
                    key={article.id}
                    value={article}
                    className={({ active }) =>
                      clsx(
                        'relative cursor-pointer select-none py-2 pl-8 pr-3',
                        active ? 'bg-brand-600 text-white' : 'text-gray-900'
                      )
                    }
                  >
                    {({ selected, active }) => (
                      <>
                        <span className={clsx('block truncate', selected && 'font-medium')}>
                          {renderLabel(article)}
                        </span>
                        {selected && (
                          <span
                            className={clsx(
                              'absolute inset-y-0 left-0 flex items-center pl-2',
                              active ? 'text-white' : 'text-brand-600'
                            )}
                          >
                            <Check className="h-4 w-4" />
                          </span>
                        )}
                      </>
                    )}
                  </Combobox.Option>
                ))}
                {isFetchingNextPage && (
                  <div className="flex items-center justify-center gap-2 px-3 py-2 text-gray-500">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    {t('common.loading')}
                  </div>
                )}
              </>
            )}
          </Combobox.Options>
        </div>
      </Combobox>
    </div>
  )
}

export default ArticleSelect
