import { useEffect } from 'react'
import { Routes, Route, Navigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'

import { useAppSelector, useAppDispatch } from './store'
import { setLanguage } from './store/slices/uiSlice'
import {
  loginStart, loginSuccess, logout, sessionCheckUnavailable,
} from './store/slices/authSlice'
import { setCurrentCompany, setCompanies } from './store/slices/companySlice'
import { apiService } from './services/api'
import { useEntitlementsSync } from './hooks/useFeature'
import { landingHref } from './config/modules'
import i18nInstance, { apiLangToUi } from './i18n'

// Layout components
import AuthLayout from './components/layouts/AuthLayout'
import DashboardLayout from './components/layouts/DashboardLayout'

// Auth components
import LoginPage from './pages/auth/LoginPage'

// Dashboard components
import Dashboard from './pages/Dashboard'
import AnalyticsPage from './pages/analytics/AnalyticsPage'
import CompaniesPage from './pages/companies/CompaniesPage'
import EntreprisesPage from './pages/entreprises/EntreprisesPage'
import ParticuliersPage from './pages/particuliers/ParticuliersPage'
import ContactsPage from './pages/contacts/ContactsPage'
import ProjectsPage from './pages/projects/ProjectsPage'
import HrPage from './pages/hr/HrPage'
import ProjectDetailPage from './pages/projects/ProjectDetailPage'
import ExpensesPage from './pages/projects/ExpensesPage'
import PlanningPage from './pages/planning/PlanningPage'
import PassagesPage from './pages/planning/PassagesPage'
import AgentDetailPage from './pages/planning/AgentDetailPage'
import ScanPage from './pages/scan/ScanPage'
import SitesPage from './pages/sites/SitesPage'
import SitesMap from './pages/sites/components/SitesMap'
import CrmPage from './pages/crm/CrmPage'
import LeadFormPage from './pages/crm/LeadFormPage'
import PublicToolsPage from './pages/tools/PublicToolsPage'
import UsersPage from './pages/users/UsersPage'
import ProfilePage from './pages/profile/ProfilePage'
import SettingsPage from './pages/settings/SettingsPage'
import AccountingPage from './pages/accounting/AccountingPage'
import StockPage from './pages/inventory/StockPage'
import WhatsNewPage from './pages/help/WhatsNewPage'
import GuidePage from './pages/help/GuidePage'
import PortalPage from './pages/portal/PortalPage'
import SignaturePage from './pages/portal/SignaturePage'
import BillingPage from './pages/billing/BillingPage'
import PassageBillingPage from './pages/billing/PassageBillingPage'
import PurchasingPage from './pages/purchasing/PurchasingPage'
import ArticlesPage from './pages/articles/ArticlesPage'
import ActivitiesPage from './pages/activities/ActivitiesPage'
import NotificationsPage from './pages/notifications/NotificationsPage'
import MessagingPage from './pages/messaging/MessagingPage'
import ApprovalsPage from './pages/approvals/ApprovalsPage'
import CustomFieldsPage from './pages/customfields/CustomFieldsPage'
import AutomationsPage from './pages/automations/AutomationsPage'
import PriceListsPage from './pages/pricing/PriceListsPage'
import DocumentsPage from './pages/documents/DocumentsPage'
import HelpdeskPage from './pages/helpdesk/HelpdeskPage'
import FleetPage from './pages/fleet/FleetPage'
import RecruitmentPage from './pages/recruitment/RecruitmentPage'
import ReportsPage from './pages/reporting/ReportsPage'
import PosPage from './pages/pos/PosPage'
import PosSessionsPage from './pages/pos/PosSessionsPage'
import PosSettingsPage from './pages/pos/PosSettingsPage'
import ApiPage from './pages/platform/ApiPage'
import StockCountsPage from './pages/inventory/StockCountsPage'
import FirmPage from './pages/firm/FirmPage'
import MySpacePage from './pages/me/MySpacePage'
import ContractsPage from './pages/contracts/ContractsPage'

// Route guards
import ProtectedRoute from './components/auth/ProtectedRoute'
import PublicRoute from './components/auth/PublicRoute'

// Validation de la session au démarrage : on retente quelques fois avant de
// conclure que le serveur est injoignable, une coupure passagère ne devant pas
// coûter la session à l'utilisateur.
const DELAIS_INIT_MS = [1000, 3000]
const MAX_TENTATIVES_INIT = DELAIS_INIT_MS.length + 1
const attendre = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

function App() {
  const { t, i18n } = useTranslation()
  const dispatch = useAppDispatch()
  const { language, theme } = useAppSelector((state) => state.ui)
  const { isAuthenticated, user, isLoading, error } = useAppSelector((state) => state.auth)

  // Abonnement de la société courante : rechargé à chaque bascule de société.
  useEntitlementsSync()

  // Initialize authentication on app start
  useEffect(() => {
    let isInitializing = false

    const initializeAuth = async (tentative = 1) => {
      if (isInitializing) return
      isInitializing = true

      const storedToken = localStorage.getItem('token')
      const storedRefreshToken = localStorage.getItem('refreshToken')
      
      if (storedToken && storedRefreshToken && storedToken !== 'null' && storedRefreshToken !== 'null') {
        dispatch(loginStart())
        
        try {
          // Try to get current user info to validate the token
          const userResponse = await apiService.getCurrentUser()
          
          // Get available companies first
          const companiesResponse = await apiService.getCompanies()
          
          dispatch(loginSuccess({
            user: userResponse,
            token: storedToken,
            refreshToken: storedRefreshToken,
          }))

          // Applique la langue enregistrée dans le compte (fr par défaut).
          if (userResponse.language) {
            const uiLang = apiLangToUi(userResponse.language)
            dispatch(setLanguage(uiLang))
            i18nInstance.changeLanguage(uiLang)
          }

          if (companiesResponse.results) {
            dispatch(setCompanies(companiesResponse.results))

            // Priorité à la société que l'utilisateur avait choisie : elle est
            // conservée d'une session à l'autre. Écraser systématiquement par
            // la société par défaut du compte renvoyait sur une autre société
            // à chaque rechargement de page — la sélection semblait ne pas
            // tenir alors qu'elle était bien enregistrée.
            //
            // Le repli couvre le cas où la société mémorisée n'existe plus
            // (société supprimée, démo régénérée) : on retombe alors sur la
            // société par défaut plutôt que sur un écran vide.
            const memorisee = localStorage.getItem('currentCompanyId')
            const choisie =
              (memorisee && companiesResponse.results.find(
                (c: any) => c.id === parseInt(memorisee, 10))) ||
              companiesResponse.results.find(
                (c: any) => c.id === userResponse.default_company) ||
              companiesResponse.results[0]
            if (choisie) {
              dispatch(setCurrentCompany(choisie))
            }
          }
        } catch (error) {
          console.warn('Auth initialization failed:', error)
          const status = (error as { response?: { status?: number } })?.response?.status

          if (status === 401 || status === 403) {
            // Session réellement expirée : on déconnecte, la redirection vers
            // le login se fait toute seule.
            dispatch(logout())
          } else if (tentative < MAX_TENTATIVES_INIT) {
            // Serveur injoignable ou en erreur. Ce n'est pas une session
            // invalide : on réessaie, avec une attente croissante, plutôt que
            // de déconnecter sur une coupure passagère.
            await attendre(DELAIS_INIT_MS[tentative - 1])
            isInitializing = false
            return initializeAuth(tentative + 1)
          } else {
            // Après plusieurs tentatives, on rend la main. Sans ça,
            // l'application restait bloquée sur « Loading… » pour toujours :
            // ni écran d'erreur, ni retour possible au login, et un
            // rechargement de page repartait dans le même mur puisque les
            // jetons étaient toujours là.
            dispatch(sessionCheckUnavailable(
              "Le serveur est injoignable. Vérifiez votre connexion, puis réessayez."))
          }
        }
      } else {
        // No stored tokens, ensure we're logged out
        dispatch(logout())
      }
      
      isInitializing = false
    }

    // Always run initialization on app start
    if (!isInitializing) {
      initializeAuth()
    }
  }, []) // Keep empty dependency array to run only once

  useEffect(() => {
    // Sync language with i18n
    if (language !== i18n.language) {
      i18n.changeLanguage(language)
    }
  }, [language, i18n])

  useEffect(() => {
    // Listen for language changes from i18n
    const handleLanguageChange = (lng: string) => {
      if (lng !== language) {
        dispatch(setLanguage(lng as 'en' | 'fr'))
      }
    }

    i18n.on('languageChanged', handleLanguageChange)
    return () => {
      i18n.off('languageChanged', handleLanguageChange)
    }
  }, [dispatch, language, i18n])

  useEffect(() => {
    // Apply initial theme to DOM
    if (theme === 'dark') {
      document.documentElement.classList.add('dark')
    } else {
      document.documentElement.classList.remove('dark')
    }
  }, [theme])

  // Show loading spinner during auth initialization
  if (isLoading) {
    return (
      <div className="min-h-screen bg-gray-50 dark:bg-gray-900 flex items-center justify-center">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-brand-600 mx-auto"></div>
          <p className="mt-4 text-gray-600 dark:text-gray-400">Loading...</p>
        </div>
      </div>
    )
  }

  // Des jetons en poche, mais le serveur n'a jamais répondu : on ne sait pas si
  // la session est encore valide. Plutôt qu'un tableau de bord vide ou un
  // spinner éternel, on le dit et on laisse deux issues — réessayer, ou
  // repartir de l'écran de connexion.
  if (isAuthenticated && !user && error) {
    return (
      <div className="min-h-screen bg-gray-50 dark:bg-gray-900 flex items-center justify-center px-4">
        <div className="max-w-sm text-center">
          <h1 className="text-lg font-semibold text-gray-900 dark:text-gray-100">
            {t('errors.serverUnreachableTitle', 'Serveur injoignable')}
          </h1>
          <p className="mt-2 text-sm text-gray-600 dark:text-gray-400">{error}</p>
          <div className="mt-6 flex items-center justify-center gap-3">
            <button
              onClick={() => window.location.reload()}
              className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700"
            >
              {t('common.retry', 'Réessayer')}
            </button>
            <button
              onClick={() => dispatch(logout())}
              className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-300 dark:hover:bg-gray-800"
            >
              {t('auth.logout', 'Se déconnecter')}
            </button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-900">
      <Routes>
        {/* Public routes */}
        <Route
          path="/login"
          element={
            <PublicRoute>
              <AuthLayout>
                <LoginPage />
              </AuthLayout>
            </PublicRoute>
          }
        />

        {/* Portail client public (jeton dans l'URL, aucune authentification) */}
        <Route path="/portal/:token" element={<PortalPage />} />
        <Route path="/signature/:token" element={<SignaturePage />} />
        <Route path="/lead/:token" element={<LeadFormPage />} />
        <Route path="/outils" element={<PublicToolsPage />} />

        {/* Protected routes */}
        <Route
          path="/"
          element={
            <ProtectedRoute>
              <DashboardLayout />
            </ProtectedRoute>
          }
        >
          <Route index element={<Navigate to={landingHref(user as any)} replace />} />
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="analytics" element={<AnalyticsPage />} />
          <Route path="companies/*" element={<CompaniesPage />} />
          <Route path="entreprises/*" element={<EntreprisesPage />} />
          <Route path="particuliers/*" element={<ParticuliersPage />} />
          <Route path="contacts/*" element={<ContactsPage />} />
          <Route path="contrats" element={<ContractsPage />} />
          <Route path="projects" element={<ProjectsPage />} />
          <Route path="rh" element={<HrPage />} />
          <Route path="projects/:id" element={<ProjectDetailPage />} />
          <Route path="notes-de-frais" element={<ExpensesPage />} />
          <Route path="planning" element={<PlanningPage />} />
          <Route path="passages" element={<PassagesPage />} />
          <Route path="passages/agent/:id" element={<AgentDetailPage />} />
          <Route path="scan" element={<ScanPage />} />
          <Route path="articles/*" element={<ArticlesPage />} />
          <Route path="sites/*" element={<SitesPage />} />
          <Route path="carte" element={<SitesMap />} />
          <Route path="crm" element={<CrmPage />} />
          <Route path="users/*" element={<UsersPage />} />
          <Route path="accounting/*" element={<AccountingPage />} />
          <Route path="stock" element={<StockPage />} />
          <Route path="whats-new" element={<WhatsNewPage />} />
          <Route path="guide" element={<GuidePage />} />
          <Route path="billing/*" element={<BillingPage />} />
          <Route path="facturation" element={<PassageBillingPage />} />
          <Route path="purchasing/*" element={<PurchasingPage />} />
          <Route path="activities" element={<ActivitiesPage />} />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route path="validations" element={<ApprovalsPage />} />
          <Route path="champs-personnalises" element={<CustomFieldsPage />} />
          <Route path="automatisations" element={<AutomationsPage />} />
          <Route path="tarifs" element={<PriceListsPage />} />
          <Route path="documents" element={<DocumentsPage />} />
          <Route path="assistance" element={<HelpdeskPage />} />
          <Route path="parc" element={<FleetPage />} />
          <Route path="recrutement" element={<RecruitmentPage />} />
          <Route path="rapports" element={<ReportsPage />} />
          <Route path="caisse" element={<PosPage />} />
          <Route path="caisse/sessions" element={<PosSessionsPage />} />
          <Route path="caisse/reglages" element={<PosSettingsPage />} />
          <Route path="api" element={<ApiPage />} />
          <Route path="inventaires" element={<StockCountsPage />} />
          <Route path="cabinet" element={<FirmPage />} />
          <Route path="mon-espace" element={<MySpacePage />} />
          <Route path="messaging" element={<MessagingPage />} />
          <Route path="profile" element={<ProfilePage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>

        {/* Fallback route */}
        <Route
          path="*"
          element={
            isAuthenticated ? (
              <Navigate to={landingHref(user as any)} replace />
            ) : (
              <Navigate to="/login" replace />
            )
          }
        />
      </Routes>
    </div>
  )
}

export default App
