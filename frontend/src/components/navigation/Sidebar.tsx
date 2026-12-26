import React from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import {
  LayoutDashboard,
  Users,
  MapPin,
  Target,
  UserCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CreditCard,
  Package,
  Boxes,
  Building2,
  BookOpenCheck,
  CalendarDays,
  CalendarRange,
  ShoppingCart,
  Receipt,
  MessageCircle,
  FolderKanban,
  UserCog,
  FileSpreadsheet,
  FileText,
  Fingerprint,
  Palmtree,
  Wallet,
  Banknote,
  TrendingUp,
  ClipboardCheck,
  SlidersHorizontal,
  Workflow,
  Tags,
  FolderOpen,
  LifeBuoy,
  ClipboardList,
  Briefcase,
  Car,
  UserPlus,
  BarChart3,
  Lock,
  Settings,
  KeyRound,
  FileSignature,
  User as UserRound,
} from 'lucide-react'

import { useAppSelector, useAppDispatch } from '../../store'
import { toggleSidebar } from '../../store/slices/uiSlice'
import mizanMark from '../../assets/mizan-mark.svg'
import { useCompanyLogo } from '../../hooks/useCompanyLogo'
import { canAccessHref } from '../../config/modules'
import { useEntitlements } from '../../hooks/useFeature'

/**
 * Navigation principale, organisée en ensembles et sous-ensembles.
 *
 * Une liste plate de vingt sections oblige à lire tout le menu pour trouver une
 * page. Le regroupement suit le métier — vendre, acheter, produire, payer — et
 * non l'architecture technique : un dirigeant cherche « mes impayés », pas
 * « le module billing ».
 *
 * Les sous-entrées des pages à onglets (RH, Comptabilité) pointent vers
 * ``?tab=`` : elles évitent d'atterrir sur un premier onglet pour en changer
 * aussitôt. Ce sont les mêmes destinations, atteintes en un clic au lieu de deux.
 */

type NavItem = {
  name: string
  href: string
  icon: React.ElementType
  feature?: string
  children?: { name: string; href: string; icon: React.ElementType }[]
}

type NavGroup = {
  label: string | null       // null = entrée seule, affichée hors groupe
  items: NavItem[]
}

const Sidebar: React.FC = () => {
  const { t } = useTranslation()
  const dispatch = useAppDispatch()
  const location = useLocation()
  const { sidebarOpen } = useAppSelector((state) => state.ui)
  const currentCompany = useAppSelector((state) => state.company.currentCompany)
  const companyLogo = useCompanyLogo()
  const user = useAppSelector((state) => state.auth.user)
  const unreadMessages = useAppSelector((state) => state.messaging.unreadCount)
  // Une section non souscrite reste visible et se vend, sauf quand l'offre
  // courante ne la propose pas du tout (mode « hidden » côté serveur).
  const { modeOf } = useEntitlements()

  const groups: NavGroup[] = [
    {
      label: null,
      items: [
        // « Analyses » est devenu un onglet du tableau de bord : deux entrées
        // de menu pour deux vues des mêmes chiffres obligeaient l'utilisateur
        // à deviner laquelle contient ce qu'il cherche.
        { name: t('navigation.dashboard'), href: '/dashboard', icon: LayoutDashboard },
      ],
    },
    {
      // Le portefeuille client d'abord, la vente ensuite : « Entreprises » et
      // « Contacts » sont la même donnée (is_company), les séparer forçait à
      // chercher un client dans la section Administration.
      label: 'Clients & ventes',
      items: [
        // Le client type est une entreprise : le menu ouvre donc sur elles, et
        // l'onglet « Contacts » de la même page donne le reste du portefeuille.
        // Une seule entrée : « Entreprises » et « Contacts » sont deux vues de
        // la même donnée (is_company), pas deux sections.
        { name: 'Entreprises', href: '/entreprises', icon: Building2 },
        // Clients personnes physiques : liste séparée pour ne pas noyer les
        // entreprises, même donnée (is_company=false).
        { name: 'Particuliers', href: '/particuliers', icon: UserRound },
        // Engagements datés (reconduction, préavis) ; distincts des conventions
        // de passages, qui restent sur la fiche client.
        { name: 'Contrats', href: '/contrats', icon: FileSignature },
        { name: t('navigation.crm', 'CRM'), href: '/crm', icon: Target, feature: 'crm.pipeline' },
        // Les rapports traversent toutes les sections : chaque jeu de données
        // vérifie la sienne, l'écran ne montre que ce à quoi on a droit.
        { name: 'Rapports', href: '/rapports', icon: BarChart3, feature: 'platform.reports' },
        // « Facturation passages » est un onglet de la facturation : deux
        // entrées portant le même mot ne se départagent pas.
        { name: t('navigation.billing'), href: '/billing', icon: CreditCard, feature: 'billing.core' },
        // Le tarif est une décision commerciale, pas un réglage technique :
        // sa place est auprès de la facturation, là où on le constate.
        { name: 'Grilles tarifaires', href: '/tarifs', icon: Tags, feature: 'billing.pricelists' },
      ],
    },
    {
      // Terrain et projets partagent la même matière : un passage scanné
      // alimente les heures d'un projet. Deux groupes séparés obligeaient à
      // faire l'aller-retour pour suivre une même intervention.
      label: 'Terrain & projets',
      items: [
        // « Planning » et « Passages » sont synonymes pour qui découvre : on
        // nomme donc ce qui les distingue, le temps — ce qui est prévu, ce qui
        // a eu lieu.
        { name: 'À planifier', href: '/planning', icon: CalendarDays, feature: 'field.planning' },
        { name: 'Passages réalisés', href: '/passages', icon: CalendarRange, feature: 'field.passages' },
        // L'assistance est la porte d'entrée non planifiée : sa place est avec
        // le terrain, entre ce qui est prévu et ce qui a eu lieu.
        { name: 'Assistance', href: '/assistance', icon: LifeBuoy, feature: 'helpdesk.core' },
        {
          name: 'Point de vente',
          href: '/caisse',
          icon: ShoppingCart,
          feature: 'pos.core',
          children: [
            { name: 'Vente', href: '/caisse', icon: ShoppingCart },
            { name: 'Sessions et Z', href: '/caisse/sessions', icon: Lock },
            { name: 'Réglages', href: '/caisse/reglages', icon: Settings },
          ],
        },
        { name: 'Parc automobile', href: '/parc', icon: Car, feature: 'fleet.core' },
        // La carte est une vue des sites, devenue un onglet de leur liste.
        { name: t('navigation.sites'), href: '/sites', icon: MapPin, feature: 'crm.sites' },
        { name: 'Projets', href: '/projects', icon: FolderKanban, feature: 'projects.core' },
        { name: 'Notes de frais', href: '/notes-de-frais', icon: Receipt, feature: 'projects.expenses' },
      ],
    },
    {
      label: 'Achats & stock',
      items: [
        { name: 'Achats', href: '/purchasing', icon: ShoppingCart, feature: 'purchasing.core' },
        { name: t('navigation.articles'), href: '/articles', icon: Package },
        { name: 'Stock', href: '/stock', icon: Boxes, feature: 'stock.core' },
        { name: 'Inventaires', href: '/inventaires', icon: ClipboardList, feature: 'stock.core' },
      ],
    },
    {
      // Comptabilité et paie sont tenues par la même personne — souvent le
      // comptable, qui valide aussi le barème IRPP. Un seul groupe évite de
      // basculer entre deux sections pour une même clôture de mois.
      label: 'Finance & paie',
      items: [
        {
          name: 'Comptabilité',
          href: '/accounting',
          icon: BookOpenCheck,
          feature: 'accounting.books',
          children: [
            { name: 'Déclaration mensuelle', href: '/accounting?tab=monthly', icon: FileText },
            { name: 'Trésorerie', href: '/accounting?tab=cashflow', icon: Banknote },
            { name: 'Impayés', href: '/accounting?tab=unpaid', icon: TrendingUp },
            { name: 'Rapports', href: '/accounting?tab=balance', icon: FileSpreadsheet },
          ],
        },
        {
          name: 'RH & Paie',
          href: '/rh',
          icon: UserCog,
          feature: 'hr.employees',
          children: [
            { name: 'Recrutement', href: '/recrutement', icon: UserPlus },
            { name: 'Employés', href: '/rh?tab=employees', icon: Users },
            { name: 'Pointage', href: '/rh?tab=attendance', icon: Fingerprint },
            { name: 'Congés', href: '/rh?tab=leave', icon: Palmtree },
            { name: 'Bulletins de paie', href: '/rh?tab=payroll', icon: Wallet },
          ],
        },
      ],
    },
    {
      label: null,
      items: [
        { name: 'Messagerie', href: '/messaging', icon: MessageCircle, feature: 'messaging.chat' },
        // La GED traverse toutes les sections : sa place est hors groupe, avec
        // les autres outils transverses.
        { name: 'Documents', href: '/documents', icon: FolderOpen, feature: 'platform.ged' },
        // Hors groupe, comme la messagerie : ce n'est pas une section métier
        // mais une file de travail personnelle, consultée plusieurs fois par
        // jour par ceux qui valident.
        { name: 'Validations', href: '/validations', icon: ClipboardCheck, feature: 'platform.approvals' },
      ],
    },
    {
      // Ne restent ici que les réglages de la structure elle-même : ses
      // sociétés et ses utilisateurs. Rien qui serve au quotidien.
      label: 'Administration',
      items: [
        // Espace cabinet : traverse les sociétés, donc hors de toute section
        // métier. Visible seulement pour qui a accès à la comptabilité.
        { name: 'Espace cabinet', href: '/cabinet', icon: Briefcase, feature: 'accounting.books' },
        // « Mes sociétés » a rejoint le menu du profil : c'est un réglage de
        // structure, consulté à l'installation puis presque jamais, et son
        // libellé était le synonyme de l'entrée « Entreprises » supprimée.
        {
          name: t('navigation.users'),
          href: '/users',
          icon: UserCheck,
          children: [
            // « Rôles utilisateurs » a été retiré : il menait à un écran qui
            // n'existait pas, et le rôle comme les sections autorisées se
            // règlent dans la fiche de l'utilisateur — un seul endroit où
            // regarder quand on se demande qui a accès à quoi.
            { name: 'API et webhooks', href: '/api', icon: KeyRound },
          ],
        },
        // Paramétrage de structure, visité à l'installation puis à chaque
        // nouveau besoin métier — sa place est ici, pas dans les réglages
        // personnels qui traitent de langue et de thème.
        {
          name: 'Champs personnalisés',
          href: '/champs-personnalises',
          icon: SlidersHorizontal,
          feature: 'platform.custom_fields',
        },
        {
          name: 'Automatisations',
          href: '/automatisations',
          icon: Workflow,
          feature: 'platform.automations',
        },
      ],
    },
  ]

  const visible = (item: NavItem) =>
    canAccessHref(user as any, item.href.split('?')[0]) &&
    (!item.feature || modeOf(item.feature) !== 'hidden')

  const groupesVisibles = groups
    .map((g) => ({ ...g, items: g.items.filter(visible) }))
    .filter((g) => g.items.length > 0)

  // Sert à signaler un groupe replié qui contient la page courante : sans ce
  // repère, replier « Personnel » depuis /rh effacerait toute trace de
  // l'endroit où l'on se trouve.
  const groupeActif = (g: NavGroup) =>
    g.items.some((i) => location.pathname.startsWith(i.href.split('?')[0]))

  // Le pli des groupes survit au rechargement : un menu qu'on replie et qui se
  // rouvre à chaque visite ne sert à rien.
  const [replies, setReplies] = React.useState<Record<string, boolean>>(() => {
    try {
      return JSON.parse(localStorage.getItem('sidebar.replies') || '{}')
    } catch {
      return {}
    }
  })

  React.useEffect(() => {
    try {
      localStorage.setItem('sidebar.replies', JSON.stringify(replies))
    } catch {
      /* stockage indisponible (navigation privée) : sans conséquence */
    }
  }, [replies])

  /**
   * Le choix de l'utilisateur prime TOUJOURS.
   *
   * L'ouverture automatique du groupe courant n'est qu'une valeur par défaut,
   * appliquée tant qu'aucun choix n'a été exprimé. En faire une condition
   * supplémentaire — `choix || estActif` — rendait le repli impossible dès
   * qu'on se trouvait dans une page du groupe : on cliquait, rien ne se
   * fermait.
   */
  const estOuvert = (g: NavGroup) => {
    if (g.label === null) return true
    const choix = replies[g.label]
    return choix === undefined ? true : !choix
  }

  const basculer = (label: string) =>
    setReplies((r) => ({ ...r, [label]: !(r[label] ?? false) }))

  // Sur une page à onglets, l'onglet courant vient de l'URL : c'est lui qui
  // décide quelle sous-entrée est active, pas le seul chemin.
  const sousEntreeActive = (href: string) => {
    const [chemin, requete] = href.split('?')
    if (location.pathname !== chemin) return false
    if (!requete) return true
    const attendu = new URLSearchParams(requete).get('tab')
    return new URLSearchParams(location.search).get('tab') === attendu
  }

  const lienClasses = (actif: boolean) =>
    `group relative flex items-center px-3 py-2 text-sm font-medium rounded-md transition-colors ${
      actif
        ? 'bg-brand-50 text-brand-700 border-r-2 border-brand-600 dark:bg-brand-500/15 dark:text-brand-300 dark:border-brand-400'
        : 'text-mist-700 hover:text-ink-850 hover:bg-mist-50 dark:text-mist-300 dark:hover:text-white dark:hover:bg-ink-800'
    } ${!sidebarOpen ? 'justify-center' : ''}`

  return (
    <div
      className={`fixed inset-y-0 left-0 z-50 flex flex-col bg-white dark:bg-ink-900 border-r border-mist-200 dark:border-ink-800 transition-all duration-300 ${
        sidebarOpen ? 'w-64' : 'w-16'
      }`}
    >
      {/* En-tête */}
      <div className="flex items-center justify-between h-16 px-4 border-b border-mist-200 dark:border-ink-800">
        <div className="flex items-center gap-2 min-w-0">
          {/* Logo de la société courante quand elle en a un (marque du
              client) ; sinon la marque Mizan. Le produit reste nommé dessous. */}
          <div className="flex-shrink-0">
            {companyLogo ? (
              <img src={companyLogo} alt={currentCompany?.name || ''} className="w-9 h-9 rounded object-contain bg-white" />
            ) : (
              <img src={mizanMark} alt="Mizangestion" className="w-9 h-9" />
            )}
          </div>
          {sidebarOpen && (
            <div className="leading-tight min-w-0">
              <h1 className="text-lg font-extrabold text-gray-900 dark:text-white tracking-tight truncate">
                {companyLogo ? currentCompany?.name : 'Mizangestion'}
              </h1>
              <p className="text-[10px] text-gray-500 dark:text-gray-400 uppercase tracking-wide">
                {companyLogo ? 'Mizangestion' : 'ERP de gestion'}
              </p>
            </div>
          )}
        </div>

        <button
          onClick={() => dispatch(toggleSidebar())}
          className="p-1 rounded-md text-gray-400 hover:text-gray-600 hover:bg-gray-100 dark:text-gray-300 dark:hover:text-gray-100 dark:hover:bg-gray-700"
          aria-label={sidebarOpen ? 'Réduire le menu' : 'Déployer le menu'}
        >
          {sidebarOpen ? <ChevronLeft className="h-5 w-5" /> : <ChevronRight className="h-5 w-5" />}
        </button>
      </div>

      <nav className="flex-1 min-h-0 overflow-y-auto py-4 px-3 sidebar-scroll">
        {groupesVisibles.map((groupe, index) => {
          const ouvert = estOuvert(groupe)
          return (
            <div key={groupe.label ?? `libre-${index}`} className={index > 0 ? 'mt-3' : ''}>
              {/* En-tête de groupe : masqué quand la barre est réduite, où il
                  ne resterait qu'un libellé tronqué sans valeur. */}
              {groupe.label && sidebarOpen && (
                <button
                  onClick={() => basculer(groupe.label!)}
                  className="flex w-full items-center justify-between px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-mist-400 hover:text-mist-600 dark:text-mist-500 dark:hover:text-mist-300"
                >
                  <span className="flex items-center gap-1.5">
                    {groupe.label}
                    {!ouvert && groupeActif(groupe) && (
                      <span
                        className="h-1.5 w-1.5 rounded-full bg-brand-500"
                        title="Vous êtes dans cette section"
                      />
                    )}
                  </span>
                  <ChevronDown
                    className={`h-3 w-3 transition-transform ${ouvert ? '' : '-rotate-90'}`}
                  />
                </button>
              )}

              {(ouvert || !sidebarOpen) && (
                <ul className="space-y-1 mt-1">
                  {groupe.items.map((item) => {
                    const sousEntrees = (item.children || []).filter((c) =>
                      canAccessHref(user as any, c.href.split('?')[0]))
                    const dansLaSection = location.pathname.startsWith(item.href.split('?')[0])

                    return (
                      <li key={item.href}>
                        <NavLink to={item.href} end={false} className={({ isActive }) => lienClasses(isActive)}>
                          <item.icon className={`flex-shrink-0 h-5 w-5 ${sidebarOpen ? 'mr-3' : ''}`} />
                          {sidebarOpen && <span className="truncate">{item.name}</span>}
                          {item.href === '/messaging' && unreadMessages > 0 && (
                            <span
                              className={`inline-flex items-center justify-center min-w-[1.15rem] h-[1.15rem] px-1 text-[10px] font-bold text-white bg-red-500 rounded-full ${
                                sidebarOpen ? 'ml-auto' : 'absolute top-1 right-1'
                              }`}
                            >
                              {unreadMessages > 99 ? '99+' : unreadMessages}
                            </span>
                          )}
                          {!sidebarOpen && (
                            <div className="absolute left-16 bg-gray-900 text-white px-2 py-1 rounded text-xs opacity-0 group-hover:opacity-100 transition-opacity z-50 whitespace-nowrap">
                              {item.name}
                            </div>
                          )}
                        </NavLink>

                        {/* Sous-entrées : uniquement dans la section courante,
                            sinon le menu se déplierait de partout à la fois. */}
                        {sidebarOpen && dansLaSection && sousEntrees.length > 0 && (
                          <ul className="mt-1 ml-4 space-y-0.5 border-l border-mist-200 pl-2 dark:border-ink-800">
                            {sousEntrees.map((enfant) => (
                              <li key={enfant.href}>
                                <NavLink
                                  to={enfant.href}
                                  className={`flex items-center gap-2 rounded px-2 py-1.5 text-xs transition-colors ${
                                    sousEntreeActive(enfant.href)
                                      ? 'bg-brand-50 font-medium text-brand-700 dark:bg-brand-500/15 dark:text-brand-300'
                                      : 'text-mist-600 hover:bg-mist-50 hover:text-ink-850 dark:text-mist-400 dark:hover:bg-ink-800 dark:hover:text-white'
                                  }`}
                                >
                                  <enfant.icon className="h-3.5 w-3.5 flex-shrink-0" />
                                  <span className="truncate">{enfant.name}</span>
                                </NavLink>
                              </li>
                            ))}
                          </ul>
                        )}
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>
          )
        })}
      </nav>
    </div>
  )
}

export default Sidebar
