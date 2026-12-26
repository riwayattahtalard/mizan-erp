// Sections (modules) de l'application pour les permissions par section.
// Doit rester aligné avec apps/users/modules.py (backend).

export interface AppModule {
  key: string
  label: string
  href: string // route principale de la section
}

// Sections gérées par les permissions. Le Tableau de bord et les Analyses en
// font partie : ils contiennent des données sensibles qui ne doivent pas être
// visibles par tous les utilisateurs.
export const MODULES: AppModule[] = [
  { key: 'dashboard', label: 'Tableau de bord', href: '/dashboard' },
  { key: 'analytics', label: 'Analyses', href: '/analytics' },
  { key: 'my_companies', label: 'Mes sociétés', href: '/companies' },
  { key: 'companies', label: 'Entreprises', href: '/entreprises' },
  { key: 'contacts', label: 'Contacts', href: '/contacts' },
  { key: 'articles', label: 'Articles', href: '/articles' },
  { key: 'sites', label: 'Sites', href: '/sites' },
  { key: 'projects', label: 'Projets', href: '/projects' },
  { key: 'planning', label: 'Planning', href: '/planning' },
  { key: 'passages', label: 'Passages', href: '/passages' },
  { key: 'scan', label: 'Pointage', href: '/scan' },
  { key: 'users', label: 'Utilisateurs', href: '/users' },
  { key: 'accounting', label: 'Comptabilité', href: '/accounting' },
  { key: 'stock', label: 'Stock', href: '/stock' },
  { key: 'crm', label: 'CRM', href: '/crm' },
  { key: 'billing', label: 'Facturation', href: '/billing' },
  { key: 'purchasing', label: 'Achats', href: '/purchasing' },
  { key: 'messaging', label: 'Messagerie', href: '/messaging' },
  { key: 'hr', label: 'RH & Paie', href: '/rh' },
  { key: 'documents', label: 'Documents', href: '/documents' },
  { key: 'helpdesk', label: 'Assistance', href: '/assistance' },
  { key: 'fleet', label: 'Parc automobile', href: '/parc' },
  { key: 'pos', label: 'Point de vente', href: '/caisse' },
]

// Sections toujours visibles, hors système de permissions (pages personnelles).
const ALWAYS_ALLOWED = new Set([
  '/settings', '/profile', '/guide', '/whats-new',
  // Libre-service du salarié : personnel par nature, comme le profil.
  '/mon-espace',
])

// Paramétrage réservé aux administrateurs de la société : l'API exige
// IsCompanyAdmin. Ce ne sont pas des sections (personne ne les cocherait) ;
// sans cette liste, l'entrée de menu s'affichait à tout utilisateur restreint
// et ouvrait une page en erreur.
const ADMIN_ONLY = new Set(['/tarifs', '/champs-personnalises', '/automatisations'])

// Chemins supplémentaires rattachés à un module existant. Une liste signifie
// « l'un de ces modules suffit », comme les ensembles de _PREFIX_MODULES côté
// API (apps/core/permissions.py).
const EXTRA_HREF_MODULE: Record<string, string | string[]> = {
  // Clés d'API et webhooks : un accès permanent à la société, donc la même
  // section que la gestion des comptes.
  '/api': 'users',
  // Le recrutement est une section des RH, pas une section à part : c'est la
  // même personne qui recrute et qui gère les dossiers du personnel.
  '/recrutement': 'hr',
  // Comme côté API (préfixe « reporting ») : chaque jeu de données vérifie
  // ensuite sa propre section.
  '/rapports': ['analytics', 'dashboard'],
  // Le fil d'activité est servi par /dashboard/activities/.
  '/activities': 'dashboard',
  '/inventaires': 'stock',
  '/cabinet': 'accounting',
  '/notes-de-frais': 'projects',
  '/facturation': 'billing',
  '/carte': 'planning',
  // Les contrats n'ont pas de section propre : comme côté API
  // (apps/core/permissions.py), ils suivent la fiche client ou la facturation.
  '/contrats': ['contacts', 'companies', 'billing'],
  // Les particuliers sont des contacts (is_company=false) : même droit.
  '/particuliers': 'contacts',
  // « Entreprises » est une section à part, limitée aux personnes morales ;
  // « Contacts » couvre tout le portefeuille, entreprises comprises.
  '/entreprises': ['companies', 'contacts'],
}

// Associe un chemin (href) à ses clés de module (l'une suffit).
export const modulesForHref = (href: string): string[] | null => {
  for (const [prefix, key] of Object.entries(EXTRA_HREF_MODULE)) {
    if (href === prefix || href.startsWith(prefix + '/')) return Array.isArray(key) ? key : [key]
  }
  const m = MODULES.find((mod) => href === mod.href || href.startsWith(mod.href + '/'))
  return m ? [m.key] : null
}

type UserLike = {
  is_module_admin?: boolean
  isModuleAdmin?: boolean
  is_company_admin?: boolean
  isCompanyAdmin?: boolean
  allowed_modules?: string[] | null
  allowedModules?: string[] | null
  is_superuser?: boolean
  isSuperuser?: boolean
} | null | undefined

// Tant que le profil n'est pas chargé (utilisateur issu de la connexion), on
// retombe sur « accès complet » plutôt que de rediriger un administrateur.
const isCompanyAdmin = (user: UserLike): boolean =>
  !!(user?.is_company_admin ?? user?.isCompanyAdmin
    ?? user?.is_module_admin ?? user?.isModuleAdmin ?? user?.is_superuser ?? user?.isSuperuser)

// L'utilisateur a-t-il l'une de ces sections ? Sert à masquer, dans une page,
// le bloc qui dépend d'une autre section (la carte « Balance âgée » du tableau
// de bord, le relevé de compte d'une fiche client) : l'API le refuserait.
export const hasModule = (user: UserLike, ...keys: string[]): boolean => {
  const admin = user?.is_module_admin ?? user?.isModuleAdmin ?? user?.is_superuser ?? user?.isSuperuser
  if (admin) return true
  const allowed = user?.allowed_modules ?? user?.allowedModules
  if (allowed == null) return true // non restreint
  return keys.some((k) => allowed.includes(k))
}

// L'utilisateur a-t-il accès à une route donnée ?
export const canAccessHref = (user: UserLike, href: string): boolean => {
  if (ALWAYS_ALLOWED.has(href)) return true
  if (ADMIN_ONLY.has(href)) return isCompanyAdmin(user)
  const mods = modulesForHref(href)
  if (!mods) return true // route non gérée par les modules
  return hasModule(user, ...mods)
}

// Première section accessible à l'utilisateur : sert de page d'atterrissage
// après connexion et de cible de repli lorsqu'une route est interdite. On
// parcourt les modules dans leur ordre d'affichage (Tableau de bord d'abord).
// Repli sur le profil, toujours accessible, pour garantir une page valide.
export const landingHref = (user: UserLike): string => {
  for (const mod of MODULES) {
    if (canAccessHref(user, mod.href)) return mod.href
  }
  return '/profile'
}
