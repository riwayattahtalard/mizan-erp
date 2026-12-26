import React from 'react'
import { NavLink } from 'react-router-dom'

/**
 * Onglets de navigation entre des pages qui traitent d'un même sujet.
 *
 * Le menu latéral comptait vingt-quatre entrées, dont plusieurs paires qu'un
 * utilisateur ne sait pas départager : « Facturation » et « Facturation
 * passages », « Sites » et « Carte », « Notifications » et « Activité ». Ces
 * pages ne fusionnent pas dans le code — elles restent des routes distinctes,
 * conservant les liens en favori — mais elles se présentent désormais comme
 * les onglets d'un même écran.
 *
 * On conserve donc des URL séparées : c'est la navigation qui change, pas
 * l'architecture, et une page absorbée reste atteignable directement.
 */
export interface PageTab {
  label: string
  href: string
  /** Masque l'onglet quand la fonctionnalité n'est pas souscrite. */
  hidden?: boolean
}

interface PageTabsProps {
  tabs: PageTab[]
  className?: string
}

const PageTabs: React.FC<PageTabsProps> = ({ tabs, className = '' }) => {
  const visibles = tabs.filter((t) => !t.hidden)
  // Un seul onglet n'est pas un choix : l'afficher ajoute du bruit et laisse
  // croire qu'il en manque un.
  if (visibles.length < 2) return null

  return (
    <nav
      aria-label="Sections de la page"
      className={`flex gap-1 border-b border-gray-200 mb-6 overflow-x-auto ${className}`}
    >
      {visibles.map((tab) => (
        <NavLink
          key={tab.href}
          to={tab.href}
          end
          className={({ isActive }) =>
            `whitespace-nowrap px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors ${
              isActive
                ? 'border-brand-600 text-brand-700'
                : 'border-transparent text-gray-500 hover:text-gray-800 hover:border-gray-300'
            }`
          }
        >
          {tab.label}
        </NavLink>
      ))}
    </nav>
  )
}

export default PageTabs
