import React, { useMemo, useState } from 'react'
import { ArrowUp, ArrowDown, ArrowUpDown } from 'lucide-react'

export type SortState = { key: string; dir: 'asc' | 'desc' } | null

function cmp(va: any, vb: any) {
  const anyNum = typeof va === 'number' || typeof vb === 'number'
  if (anyNum) return (Number(va) || 0) - (Number(vb) || 0)
  return String(va ?? '').localeCompare(String(vb ?? ''), 'fr', { numeric: true })
}

// Tri client-side générique d'un tableau déjà chargé.
export function useSort<T extends Record<string, any>>(
  rows: T[],
  initial: SortState = null,
  getVal?: (row: T, key: string) => any,
) {
  const [sort, setSort] = useState<SortState>(initial)
  const val = getVal || ((r: any, k: string) => r[k])
  const sorted = useMemo(() => {
    if (!sort) return rows
    const arr = [...rows]
    arr.sort((a, b) => {
      const c = cmp(val(a, sort.key), val(b, sort.key))
      return sort.dir === 'asc' ? c : -c
    })
    return arr
  }, [rows, sort]) // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (key: string) =>
    setSort((s) => (s && s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' }))
  return { sorted, sort, toggle }
}

// En-tête de colonne triable.
export const SortTh: React.FC<{
  k: string
  label: React.ReactNode
  sort: SortState
  onSort: (k: string) => void
  right?: boolean
}> = ({ k, label, sort, onSort, right }) => {
  const active = sort?.key === k
  return (
    <th
      onClick={() => onSort(k)}
      className={`px-3 py-2 text-xs font-semibold text-gray-600 uppercase cursor-pointer select-none hover:bg-gray-100 ${right ? 'text-right' : 'text-left'}`}
    >
      <span className={`inline-flex items-center gap-1 ${right ? 'flex-row-reverse' : ''}`}>
        {label}
        {active
          ? (sort?.dir === 'asc' ? <ArrowUp className="w-3 h-3" /> : <ArrowDown className="w-3 h-3" />)
          : <ArrowUpDown className="w-3 h-3 text-gray-300" />}
      </span>
    </th>
  )
}
