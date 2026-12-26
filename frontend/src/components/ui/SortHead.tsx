import React, { useState } from 'react'
import { ArrowUp, ArrowDown, ArrowUpDown } from 'lucide-react'

// Tri côté serveur (param DRF `ordering`). 1er clic = croissant, 2e = décroissant.
export function useServerSort(initial: string) {
  const [ordering, setOrdering] = useState(initial)
  const toggle = (field: string) => setOrdering((o) => (o === field ? `-${field}` : field))
  return { ordering, setOrdering, toggle }
}

// En-tête de colonne triable, à utiliser dans les tableaux paginés côté serveur.
export const SortHead: React.FC<{
  field: string
  ordering: string
  onSort: (field: string) => void
  children: React.ReactNode
  right?: boolean
  className?: string
}> = ({ field, ordering, onSort, children, right, className }) => {
  const active = ordering === field || ordering === `-${field}`
  const desc = ordering === `-${field}`
  return (
    <th
      onClick={() => onSort(field)}
      className={`${className || 'table-head'} cursor-pointer select-none hover:bg-gray-100`}
    >
      <span className={`inline-flex items-center gap-1 ${right ? 'justify-end w-full' : ''}`}>
        {children}
        {active
          ? (desc ? <ArrowDown className="w-3.5 h-3.5" /> : <ArrowUp className="w-3.5 h-3.5" />)
          : <ArrowUpDown className="w-3.5 h-3.5 text-gray-300" />}
      </span>
    </th>
  )
}
