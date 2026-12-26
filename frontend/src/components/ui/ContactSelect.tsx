import React, { useEffect, useRef, useState } from 'react'
import { Combobox } from '@headlessui/react'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Check, ChevronsUpDown, Loader2, Search } from 'lucide-react'
import { clsx } from 'clsx'

import { apiService } from '../../services/api'

interface ContactOption {
  id: number
  name: string
  email?: string
  company_name?: string
}

interface PaginatedContacts {
  count: number
  next: string | null
  previous: string | null
  results: ContactOption[]
}

interface ContactSelectProps {
  value: number | string | null
  onChange: (contactId: number | null) => void
  label?: string
  required?: boolean
  disabled?: boolean
  placeholder?: string
  pageSize?: number
  // Filtres serveur additionnels (ex: { is_supplier: true } pour ne lister que les fournisseurs).
  filters?: Record<string, any>
}

const ContactSelect: React.FC<ContactSelectProps> = ({
  value,
  onChange,
  label,
  required,
  disabled,
  placeholder,
  pageSize = 25,
  filters,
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
    queryKey: ['contacts', 'select', debouncedQuery, filters],
    queryFn: ({ pageParam = 1 }) =>
      apiService.get<PaginatedContacts>('/contacts/', {
        params: {
          page: pageParam,
          page_size: pageSize,
          ...(filters || {}),
          ...(debouncedQuery ? { search: debouncedQuery } : {}),
        },
      }),
    initialPageParam: 1,
    getNextPageParam: (lastPage, allPages) =>
      lastPage.next ? allPages.length + 1 : undefined,
  })

  const contacts: ContactOption[] = data?.pages.flatMap((page) => page.results) ?? []

  // When editing, `value` may reference a contact that isn't on the first page.
  // Fetch it on its own so we can render its label in the trigger.
  const { data: selectedContact } = useQuery({
    queryKey: ['contact', 'select', value],
    queryFn: () => apiService.get<ContactOption>(`/contacts/${value}/`),
    enabled: Boolean(value) && !contacts.some((c) => c.id === Number(value)),
  })

  const resolvedSelected =
    contacts.find((c) => c.id === Number(value)) ?? selectedContact ?? null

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

  const renderLabel = (contact: ContactOption) =>
    contact.email ? `${contact.name} - ${contact.email}` : contact.name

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
        onChange={(contact: ContactOption | null) => onChange(contact?.id ?? null)}
        disabled={disabled}
        nullable
      >
        <div className="relative">
          <div className="relative">
            <Combobox.Input
              className="input w-full pr-10"
              placeholder={placeholder ?? t('common.selectOption')}
              displayValue={(contact: ContactOption | null) =>
                contact ? renderLabel(contact) : ''
              }
              onChange={(e) => setQuery(e.target.value)}
            />
            <Combobox.Button className="absolute inset-y-0 right-0 flex items-center pr-2">
              <ChevronsUpDown className="h-4 w-4 text-gray-400" aria-hidden="true" />
            </Combobox.Button>
          </div>

          <Combobox.Options
            ref={listRef}
            onScroll={handleScroll}
            className="absolute z-20 mt-1 max-h-60 w-full overflow-auto rounded-md bg-white py-1 text-sm shadow-lg ring-1 ring-black ring-opacity-5 focus:outline-none"
          >
            {isLoading ? (
              <div className="flex items-center justify-center gap-2 px-3 py-4 text-gray-500">
                <Loader2 className="h-4 w-4 animate-spin" />
                {t('common.loading')}
              </div>
            ) : contacts.length === 0 ? (
              <div className="flex items-center gap-2 px-3 py-4 text-gray-500">
                <Search className="h-4 w-4" />
                {t('common.noResults')}
              </div>
            ) : (
              <>
                {contacts.map((contact) => (
                  <Combobox.Option
                    key={contact.id}
                    value={contact}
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
                          {renderLabel(contact)}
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

export default ContactSelect
