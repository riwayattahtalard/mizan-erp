import axios, { AxiosInstance, AxiosRequestConfig, AxiosResponse } from 'axios'
import { toast } from 'react-hot-toast'
import { store } from '../store'
import { logout, setTokens } from '../store/slices/authSlice'

// Exports (PDF/Excel) : URLs de téléchargement de documents. Un toast suit
// l'état (génération → prêt / erreur) pour tous ces appels, sans toucher aux
// autres blobs silencieux (QR codes, aperçus…).
const EXPORT_URL_RE = /pdf|export|xlsx|report|statement|releve|certificate|teif|download/i
const isExportRequest = (config: any) =>
  config?.responseType === 'blob' && EXPORT_URL_RE.test(config?.url || '') && !config?.silentExport

class ApiService {
  private api: AxiosInstance

  constructor() {
    this.api = axios.create({
      baseURL: (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1',
      timeout: 10000,
      headers: {
        'Content-Type': 'application/json',
      },
    })

    this.setupInterceptors()
  }

  private setupInterceptors() {
    // Request interceptor to add auth token
    this.api.interceptors.request.use(
      (config) => {
        const token = store.getState().auth.token
        if (token) {
          config.headers.Authorization = `Bearer ${token}`
        }

        // Add company context if available
        try {
          const currentCompany = store.getState().company?.currentCompany
          if (currentCompany) {
            config.headers['X-Company-ID'] = currentCompany.id.toString()
          }
        } catch (error) {
          // Company context not available, continue without it
        }

        // Export de document : toast de progression (résolu en réponse/erreur)
        // + délai élargi (un gros Excel/PDF peut dépasser les 10s par défaut).
        // Ne pas recréer de toast si la requête est rejouée après refresh du token.
        if (isExportRequest(config)) {
          config.timeout = Math.max(config.timeout || 0, 60000)
          if (!(config as any)._exportToastId) {
            (config as any)._exportToastId = toast.loading('Génération du document…')
          }
        }

        return config
      },
      (error) => Promise.reject(error)
    )

    // Response interceptor to handle token refresh
    this.api.interceptors.response.use(
      (response) => {
        const toastId = (response.config as any)?._exportToastId
        if (toastId) toast.success('Document prêt — téléchargement lancé.', { id: toastId })
        return response
      },
      async (error) => {
        const originalRequest = error.config
        // Ne jamais tenter un refresh pour les endpoints d'auth eux-mêmes
        // (un refresh token expiré renverrait 401 → boucle infinie).
        const isAuthEndpoint = originalRequest?.url?.includes('/auth/login/')
          || originalRequest?.url?.includes('/auth/refresh/')

        if (error.response?.status === 401 && !originalRequest._retry && !isAuthEndpoint) {
          originalRequest._retry = true

          const refreshToken = store.getState().auth.refreshToken
          if (refreshToken) {
            try {
              const response = await this.refreshToken(refreshToken)
              store.dispatch(setTokens({
                token: response.access,
                refreshToken: response.refresh,
              }))

              // Retry the original request
              originalRequest.headers.Authorization = `Bearer ${response.access}`
              return this.api(originalRequest)
            } catch (refreshError) {
              console.warn('Token refresh failed:', refreshError)
              this.forceLogout()
            }
          } else {
            // 401 sans refresh token : session expirée, déconnexion immédiate.
            this.forceLogout()
          }
        }

        // Export échoué : ferme le toast de progression avec l'erreur.
        const exportToastId = (originalRequest as any)?._exportToastId
        if (exportToastId) {
          toast.error("Échec de l'export — réessayez ou vérifiez les filtres.", { id: exportToastId })
        }

        return Promise.reject(error)
      }
    )
  }

  // Session expirée / jeton invalide : purge l'état d'auth et renvoie au login.
  private forceLogout() {
    store.dispatch(logout())
    if (window.location.pathname !== '/login') {
      window.location.href = '/login'
    }
  }

  // Auth endpoints
  async login(email: string, password: string) {
    const response = await this.api.post('/auth/login/', { username: email, password })
    return response.data
  }

  async refreshToken(refreshToken: string) {
    const response = await this.api.post('/auth/refresh/', { refresh: refreshToken })
    return response.data
  }

  // User Profile endpoints
  async getUserProfile() {
    const response = await this.api.get('/auth/users/profile/')
    return response.data
  }

  async updateUserProfile(profileData: any) {
    const response = await this.api.patch('/auth/users/profile/', profileData)
    return response.data
  }

  async uploadAvatar(avatarFile: File) {
    const formData = new FormData()
    formData.append('avatar', avatarFile)
    const response = await this.api.post('/auth/users/upload-avatar/', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    })
    return response.data
  }

  // User Settings endpoints
  async getUserSettings() {
    const response = await this.api.get('/auth/users/settings/')
    return response.data
  }

  async updateUserSettings(settingsData: any) {
    const response = await this.api.patch('/auth/users/settings/', settingsData)
    return response.data
  }

  async logout() {
    const refreshToken = store.getState().auth.refreshToken
    if (refreshToken) {
      await this.api.post('/auth/logout/', { refresh: refreshToken })
    }
  }

  async getCurrentUser() {
    const response = await this.api.get('/auth/users/profile/')
    return response.data
  }

  // Company endpoints
  async getCompanies(params: { search?: string; page?: number; page_size?: number } = {}) {
    const queryParams = new URLSearchParams()
    if (params.search) queryParams.append('search', params.search)
    if (params.page) queryParams.append('page', params.page.toString())
    if (params.page_size) queryParams.append('page_size', params.page_size.toString())
    else queryParams.append('page_size', '20') // Default page size
    
    const url = queryParams.toString() ? `/companies/?${queryParams}` : '/companies/'
    const response = await this.api.get(url)
    return response.data
  }

  async getCompany(id: number) {
    const response = await this.api.get(`/companies/${id}/`)
    return response.data
  }

  // Abonnement de la société : apps, plan, fonctionnalités, quotas.
  // Source unique de vérité pour l'affichage — la grille tarifaire n'est jamais
  // dupliquée côté client. Voir OFFRE_ET_ABONNEMENTS.md.
  async getEntitlements(companyId: number) {
    const response = await this.api.get(`/companies/${companyId}/entitlements/`)
    return response.data
  }

  // Build a multipart payload when a logo File is present, else plain JSON.
  private buildCompanyPayload(data: any) {
    if (!(data && data.logo instanceof File)) {
      // logo is a read-only URL string (or absent) — don't send it back.
      const { logo, ...rest } = data || {}
      return { body: rest, config: undefined as any }
    }
    const form = new FormData()
    Object.entries(data).forEach(([key, value]) => {
      if (value === undefined || value === null) return
      // Les champs JSON (email_settings, pdf_settings…) doivent être sérialisés
      // en multipart, sinon FormData produit "[object Object]".
      if (typeof value === 'object' && !(value instanceof File) && !(value instanceof Blob)) {
        form.append(key, JSON.stringify(value))
        return
      }
      form.append(key, value as any)
    })
    // Content-Type must be unset so axios/the browser generates the multipart
    // boundary; forcing 'multipart/form-data' (no boundary) breaks parsing.
    return { body: form, config: { headers: { 'Content-Type': undefined } as any } }
  }

  // ---- Projets, temps et rentabilité (apps/projects) --------------------
  async getProjects(params?: any) {
    return (await this.api.get('/projects/projects/', { params })).data
  }
  async getProject(id: number) {
    return (await this.api.get(`/projects/projects/${id}/`)).data
  }
  async createProject(data: any) {
    return (await this.api.post('/projects/projects/', data)).data
  }
  async closeProject(id: number, force = false) {
    return (await this.api.post(`/projects/projects/${id}/close/`, { force })).data
  }
  async getProjectPortfolio(params?: any) {
    return (await this.api.get('/projects/portfolio/', { params })).data
  }

  async createProjectTask(data: any) {
    return (await this.api.post('/projects/tasks/', data)).data
  }
  async updateProjectTask(id: number, data: any) {
    return (await this.api.patch(`/projects/tasks/${id}/`, data)).data
  }
  async deleteProjectTask(id: number) {
    return (await this.api.delete(`/projects/tasks/${id}/`)).data
  }

  async getTimeEntries(params?: any) {
    return (await this.api.get('/projects/time-entries/', { params })).data
  }
  async createTimeEntry(data: any) {
    return (await this.api.post('/projects/time-entries/', data)).data
  }
  async deleteTimeEntry(id: number) {
    return (await this.api.delete(`/projects/time-entries/${id}/`)).data
  }
  async getRunningTimer() {
    return (await this.api.get('/projects/time-entries/running/')).data
  }
  async startTimer(data: { project: number; task?: number | null; note?: string }) {
    return (await this.api.post('/projects/time-entries/start/', data)).data
  }
  async stopTimer(id: number) {
    return (await this.api.post(`/projects/time-entries/${id}/stop/`)).data
  }

  async getExpenses(params?: any) {
    return (await this.api.get('/projects/expenses/', { params })).data
  }
  async createExpense(data: any) {
    return (await this.api.post('/projects/expenses/', data)).data
  }
  async deleteExpense(id: number) {
    return (await this.api.delete(`/projects/expenses/${id}/`)).data
  }
  async submitExpense(id: number) {
    return (await this.api.post(`/projects/expenses/${id}/submit/`)).data
  }
  async reviewExpense(id: number, approved: boolean, note = '') {
    return (await this.api.post(`/projects/expenses/${id}/review/`, { approved, note })).data
  }
  async reimburseExpenses(ids: number[], reference = '') {
    return (await this.api.post('/projects/expenses/reimburse/', { ids, reference })).data
  }
  async getExpenseSummary(params?: any) {
    return (await this.api.get('/projects/expenses/summary/', { params })).data
  }
  async getExpenseCategories() {
    return (await this.api.get('/projects/expense-categories/')).data
  }
  // Lecture d'un justificatif : renvoie une proposition, ne crée rien.
  async analyseReceipt(file: File) {
    const form = new FormData()
    form.append('receipt', file)
    return (await this.api.post('/projects/expenses/analyse-receipt/', form, {
      headers: { 'Content-Type': undefined } as any,
      timeout: 60000, // OCR + éventuel modèle : plus lent qu'un appel normal
    })).data
  }

  // Suivi et signature des devis (apps/billing/signing.py).
  async createSignatureLink(quoteId: number, rotate = false) {
    return (await this.api.post(`/billing/sales-orders/${quoteId}/signature-link/`,
      { rotate })).data
  }
  async getQuoteEvents(quoteId: number) {
    return (await this.api.get(`/billing/sales-orders/${quoteId}/events/`)).data
  }
  // Lien direct vers l'attestation PDF (ouverte dans un onglet, pas via axios).
  signatureProofUrl(quoteId: number) {
    const base = (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1'
    return `${base}/billing/sales-orders/${quoteId}/signature-proof/pdf/`
  }

  async getCurrencies() {
    const response = await this.api.get('/currencies/')
    return response.data
  }

  // Render a sample invoice/devis PDF with the given (unsaved) pdf_settings and
  // return an object URL for an <iframe>. Throws with response.status on error.
  async previewCompanyPdf(companyId: number, docType: string, settings: any): Promise<string> {
    const response = await this.api.post(
      `/companies/${companyId}/pdf-preview/`,
      { doc_type: docType, settings },
      { responseType: 'blob', timeout: 60000 },
    )
    return URL.createObjectURL(response.data)
  }

  async createCompany(data: any) {
    const { body, config } = this.buildCompanyPayload(data)
    const response = await this.api.post('/companies/', body, config)
    return response.data
  }

  async updateCompany(id: number, data: any) {
    const { body, config } = this.buildCompanyPayload(data)
    const response = await this.api.patch(`/companies/${id}/`, body, config)
    return response.data
  }

  async deleteCompany(id: number) {
    await this.api.delete(`/companies/${id}/`)
  }

  async switchCompany(companyId: number) {
    const response = await this.api.post(`/companies/${companyId}/switch/`)
    return response.data
  }

  // Contacts endpoints
  async getContacts(params?: any) {
    const response = await this.api.get('/contacts/', { params })
    return response.data
  }

  async getContact(id: number) {
    const response = await this.api.get(`/contacts/${id}/`)
    return response.data
  }

  async createContact(data: any) {
    const response = await this.api.post('/contacts/', data)
    return response.data
  }

  async updateContact(id: number, data: any) {
    const response = await this.api.patch(`/contacts/${id}/`, data)
    return response.data
  }

  async deleteContact(id: number) {
    await this.api.delete(`/contacts/${id}/`)
  }

  // --- Planning / rendez-vous agents --------------------------------------
  async getAgents() {
    const response = await this.api.get('/scheduling/agents/')
    return response.data
  }

  async getAppointments(params?: any) {
    const response = await this.api.get('/scheduling/appointments/', { params: { page_size: 1000, ...params } })
    return response.data?.results ?? response.data
  }

  async getSchedulingStats(params?: any) {
    const response = await this.api.get('/scheduling/stats/', { params })
    return response.data
  }

  // Crée une facture pour une sélection de passages (même client) et les lie.
  // ``allowConventionOverlap`` : confirmer la facturation de passages d'un mois
  // déjà couvert par la facture de convention (dépassement de quota).
  async invoicePassages(appointmentIds: number[], allowConventionOverlap = false) {
    const r = await this.api.post('/scheduling/appointments/invoice_passages/', {
      appointment_ids: appointmentIds, allow_convention_overlap: allowConventionOverlap })
    return r.data as { invoice_id: number; invoice_number: string; count: number }
  }
  // Ajoute une sélection de passages à une facture existante du client.
  async addPassagesToInvoice(appointmentIds: number[], invoiceId: number, allowConventionOverlap = false) {
    const r = await this.api.post('/scheduling/appointments/add_to_invoice/', {
      appointment_ids: appointmentIds, invoice: invoiceId, allow_convention_overlap: allowConventionOverlap })
    return r.data as { invoice_id: number; invoice_number: string; count: number }
  }
  // Factures ouvertes d'un client (pour « ajouter à une facture existante »).
  async getOpenInvoicesForContact(contactId: number) {
    // app_numbering: ne propose que les factures générées par l'app (numéro
    // séquentiel NN/NNNNNN), pas les factures importées d'Odoo (ACME-CUST.IN/…,
    // dates orphelines 1999) auxquelles on ne doit pas rattacher de passages.
    const r = await this.api.get('/billing/invoices/', { params: { contact: contactId, status: 'open', app_numbering: 'true', page_size: 100 } })
    return (r.data?.results ?? r.data) as any[]
  }

  // --- Demandes de validation manuelle de pointage (responsable absent) -----
  async getPassageRequests(params?: any) {
    const r = await this.api.get('/scheduling/passage-requests/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }
  async approvePassageRequest(id: number) {
    return (await this.api.post(`/scheduling/passage-requests/${id}/approve/`)).data
  }
  async rejectPassageRequest(id: number) {
    return (await this.api.post(`/scheduling/passage-requests/${id}/reject/`)).data
  }
  // Met à jour uniquement les produits/quantités d'un passage (sans clôturer).
  async adminValidateAppointment(id: number, data: { check_in?: string; check_out?: string }) {
    const response = await this.api.post(`/scheduling/appointments/${id}/admin_validate/`, data)
    return response.data
  }
  // Clôture en lot aux heures prévues (équipes sans application mobile).
  async adminValidateAppointmentsBulk(ids: number[]) {
    return (await this.api.post('/scheduling/appointments/admin_validate_bulk/', { ids })).data
  }
  // Copie du planning d'un mois vers les mois suivants (dry_run = aperçu).
  async copyPlanning(data: { source_month: string; to_month: string; mode: 'weekday' | 'date'; agent?: number; dry_run?: boolean }) {
    return (await this.api.post('/scheduling/copy-planning/', data)).data
  }
  async getSchedulingSettings() {
    return (await this.api.get('/scheduling/settings/')).data
  }
  async updateSchedulingSettings(data: { auto_cancel_overdue: boolean }) {
    return (await this.api.put('/scheduling/settings/', data)).data
  }


  async setAppointmentProducts(
    id: number,
    products: { article: number | null; article_name: string; quantity: number }[],
  ) {
    return (await this.api.post(`/scheduling/appointments/${id}/set_products/`, { products })).data
  }

  // --- Achats / Fournisseurs -----------------------------------------------
  async getArticleSuppliers(params?: any) {
    const r = await this.api.get('/purchasing/article-suppliers/', { params: { page_size: 500, ...params } })
    return r.data?.results ?? r.data
  }
  async createArticleSupplier(data: any) { return (await this.api.post('/purchasing/article-suppliers/', data)).data }
  async updateArticleSupplier(id: number, data: any) { return (await this.api.patch(`/purchasing/article-suppliers/${id}/`, data)).data }
  async deleteArticleSupplier(id: number) { await this.api.delete(`/purchasing/article-suppliers/${id}/`) }

  async getPurchaseInvoices(params?: any) {
    const r = await this.api.get('/purchasing/invoices/', { params: { page_size: 500, ...params } })
    return r.data?.results ?? r.data
  }
  async createPurchaseInvoice(data: any) { return (await this.api.post('/purchasing/invoices/', data)).data }
  // Extraction OCR d'une facture fournisseur (PDF/photo) -> champs pré-remplis.
  async ocrExtractPurchaseInvoice(file: File): Promise<{
    method: string
    fields: {
      invoice_number: string | null; invoice_date: string | null; tax_id: string | null
      subtotal_ht: number | null; total_tax: number | null; stamp_duty: number | null
      total_amount: number | null; tax_rate: number | null
    }
    supplier: { id: number; name: string } | null
    text_excerpt: string
  }> {
    const fd = new FormData()
    fd.append('file', file)
    return (await this.api.post('/purchasing/ocr-extract/', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })).data
  }
  // Avoir sur une facture client. Sans `items`, l'avoir contrepasse la totalité ;
  // avec, il ne porte que les lignes et quantités indiquées (retour, remise).
  async createCreditNote(invoiceId: number, payload: { reason?: string; items?: { item: number; quantity: string }[] } = {}) {
    return (await this.api.post(`/billing/invoices/${invoiceId}/create_credit_note/`, payload)).data
  }

  // Justificatif (photo/PDF de la facture fournisseur) attaché après création.
  async uploadPurchaseInvoiceAttachment(id: number, file: File) {
    const fd = new FormData()
    fd.append('attachment', file)
    return (await this.api.patch(`/purchasing/invoices/${id}/`, fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })).data
  }
  async updatePurchaseInvoice(id: number, data: any) { return (await this.api.patch(`/purchasing/invoices/${id}/`, data)).data }
  async deletePurchaseInvoice(id: number) { await this.api.delete(`/purchasing/invoices/${id}/`) }
  async recordSupplierPayment(invoiceId: number, data: any) {
    return (await this.api.post(`/purchasing/invoices/${invoiceId}/record_payment/`, data)).data
  }
  async getSupplierUnpaid(params?: any) {
    const r = await this.api.get('/purchasing/unpaid/', { params })
    return r.data
  }

  async getPurchaseOrders(params?: any) {
    const r = await this.api.get('/purchasing/orders/', { params: { page_size: 500, ...params } })
    return r.data?.results ?? r.data
  }
  async createPurchaseOrder(data: any) { return (await this.api.post('/purchasing/orders/', data)).data }
  async markOrderSent(id: number) { return (await this.api.post(`/purchasing/orders/${id}/mark_sent/`)).data }
  async receiveOrder(id: number, items?: any[]) { return (await this.api.post(`/purchasing/orders/${id}/receive/`, { items: items || [] })).data }
  async convertOrderToInvoice(id: number) { return (await this.api.post(`/purchasing/orders/${id}/convert_to_invoice/`)).data }
  async cancelPurchaseOrder(id: number) { return (await this.api.post(`/purchasing/orders/${id}/cancel/`)).data }

  // --- Circuits de validation -------------------------------------------
  // `pending` est la file personnelle : ce que l'utilisateur doit trancher
  // maintenant. `requests` sert au suivi (mes demandes, historique).
  async getPendingApprovals() {
    return (await this.api.get('/approvals/requests/pending/')).data
  }
  async getApprovalRequests(params?: any) {
    const r = await this.api.get('/approvals/requests/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }
  async approveRequest(id: number, comment = '') {
    return (await this.api.post(`/approvals/requests/${id}/approve/`, { comment })).data
  }
  async rejectRequest(id: number, comment = '') {
    return (await this.api.post(`/approvals/requests/${id}/reject/`, { comment })).data
  }
  async getApprovalPolicies(params?: any) {
    const r = await this.api.get('/approvals/policies/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }
  async getApprovalDocumentTypes() {
    return (await this.api.get('/approvals/policies/document_types/')).data
  }
  async createApprovalPolicy(data: any) { return (await this.api.post('/approvals/policies/', data)).data }
  async updateApprovalPolicy(id: number, data: any) { return (await this.api.patch(`/approvals/policies/${id}/`, data)).data }
  async deleteApprovalPolicy(id: number) { await this.api.delete(`/approvals/policies/${id}/`) }

  async downloadAgentReport(agentName: string, params: Record<string, any>) {
    const response = await this.api.get('/scheduling/agent-report/', { params, responseType: 'blob' })
    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `fiche_${(agentName || 'agent').replace(/[^\w\-]+/g, '_')}.pdf`
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(url)
  }

  async downloadTeamMonthPlanning(agentName: string, agent: string, month: string, output: 'pdf' | 'xlsx' = 'pdf') {
    // `output` et non `format` : DRF réserve ?format= à la négociation de contenu.
    const response = await this.api.get('/scheduling/team-month-planning/', {
      params: { agent, month, ...(output === 'xlsx' ? { output } : {}) }, responseType: 'blob',
    })
    const mime = output === 'xlsx'
      ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' : 'application/pdf'
    const url = window.URL.createObjectURL(new Blob([response.data], { type: mime }))
    const a = document.createElement('a')
    a.href = url
    a.download = `planning_${(agentName || 'equipe').replace(/[^\w\-]+/g, '_')}_${month}.${output}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(url)
  }

  // Envoi du planning aux clients par email (réglages + envoi immédiat).
  async getClientPlanningMail(month: string) {
    return (await this.api.get('/scheduling/client-planning-mail/', { params: { month } })).data
  }
  async saveClientPlanningMail(month: string, data: { enabled: boolean; day: number; subject: string; body: string }) {
    return (await this.api.put('/scheduling/client-planning-mail/', data, { params: { month } })).data
  }
  async sendClientPlanningMail(data: { month: string; client_ids?: number[]; subject?: string; body?: string }) {
    return (await this.api.post('/scheduling/client-planning-mail/send/', data)).data
  }

  async createAppointment(data: any) {
    const response = await this.api.post('/scheduling/appointments/', data)
    return response.data
  }

  async updateAppointment(id: number, data: any) {
    const response = await this.api.patch(`/scheduling/appointments/${id}/`, data)
    return response.data
  }

  async deleteAppointment(id: number) {
    await this.api.delete(`/scheduling/appointments/${id}/`)
  }

  // Pointage terrain : scan du QR client (entrée/sortie).
  async scanClient(identifier: string, force = false) {
    const response = await this.api.post('/scheduling/scan/', { identifier, force })
    return response.data
  }

  // --- Contact QR code (identifiant unique) --------------------------------
  // Fetch the client's QR code (authenticated) as a blob and return an object URL
  // plus the identifier it encodes.
  async getContactQrCode(id: number): Promise<{ url: string; identifier: string }> {
    const response = await this.api.get(`/contacts/${id}/qrcode/`, { responseType: 'blob' })
    const identifier = response.headers['x-client-identifier'] || ''
    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'image/png' }))
    return { url, identifier }
  }

  // --- Contact documents (contrats) ---------------------------------------
  async getContactDocuments(contactId: number) {
    const response = await this.api.get('/contacts/documents/', { params: { contact: contactId, page_size: 1000 } })
    return response.data?.results ?? response.data
  }

  async uploadContactDocument(contactId: number, file: File, documentType = 'contract', name?: string) {
    const form = new FormData()
    form.append('contact', String(contactId))
    form.append('file', file)
    form.append('document_type', documentType)
    form.append('name', name || file.name)
    const response = await this.api.post('/contacts/documents/', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return response.data
  }

  async deleteContactDocument(id: number) {
    await this.api.delete(`/contacts/documents/${id}/`)
  }

  // Fetch the document (authenticated) as a blob and return an object URL.
  async getContactDocumentBlobUrl(id: number, asAttachment = false): Promise<{ url: string; type: string }> {
    const response = await this.api.get(`/contacts/documents/${id}/download/`, {
      params: asAttachment ? { download: 1 } : {},
      responseType: 'blob',
    })
    const type = String(response.headers['content-type'] || 'application/octet-stream')
    const url = window.URL.createObjectURL(new Blob([response.data], { type }))
    return { url, type }
  }

  // Open the document inline in a new tab (preview).
  async viewContactDocument(id: number) {
    const { url } = await this.getContactDocumentBlobUrl(id, false)
    window.open(url, '_blank')
    setTimeout(() => window.URL.revokeObjectURL(url), 60000)
  }

  // Download the document with its name.
  async downloadContactDocument(id: number, fileName: string) {
    const { url } = await this.getContactDocumentBlobUrl(id, true)
    const a = document.createElement('a')
    a.href = url
    a.download = fileName
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(url)
  }

  // ---- CRM : pipeline d'opportunités, tâches de relance, stats ----------
  async getOpportunities(params?: any) {
    const response = await this.api.get('/crm/opportunities/', { params: { page_size: 500, ...params } })
    return response.data.results ?? response.data
  }

  async createOpportunity(data: any) {
    return (await this.api.post('/crm/opportunities/', data)).data
  }

  async updateOpportunity(id: number, data: any) {
    return (await this.api.patch(`/crm/opportunities/${id}/`, data)).data
  }

  async deleteOpportunity(id: number) {
    await this.api.delete(`/crm/opportunities/${id}/`)
  }

  async getCrmTasks(params?: any) {
    const response = await this.api.get('/crm/tasks/', { params: { page_size: 500, ...params } })
    return response.data.results ?? response.data
  }

  async createCrmTask(data: any) {
    return (await this.api.post('/crm/tasks/', data)).data
  }

  async updateCrmTask(id: number, data: any) {
    return (await this.api.patch(`/crm/tasks/${id}/`, data)).data
  }

  async deleteCrmTask(id: number) {
    await this.api.delete(`/crm/tasks/${id}/`)
  }

  async getCrmStats() {
    return (await this.api.get('/crm/stats/')).data
  }

  // Timeline d'activité (appels, emails, WhatsApp, réunions, notes).
  async getCrmActivities(params?: any) {
    const response = await this.api.get('/crm/activities/', { params: { page_size: 200, ...params } })
    return response.data.results ?? response.data
  }

  async createCrmActivity(data: any) {
    return (await this.api.post('/crm/activities/', data)).data
  }

  // Objectifs mensuels par commercial (POST = upsert par mois).
  async saveCrmTarget(data: { user: number; year: number; month: number; amount: string | number }) {
    return (await this.api.post('/crm/targets/', data)).data
  }

  // Rapports commerciaux : entonnoir, raisons de perte, cycle, par vendeur.
  async getCrmReports(params?: { date_from?: string; date_to?: string }) {
    return (await this.api.get('/crm/reports/', { params })).data
  }

  // Étapes du pipeline personnalisables par société (won/lost structurels).
  async getCrmStages() {
    const r = await this.api.get('/crm/stages/', { params: { page_size: 100 } })
    return r.data.results ?? r.data
  }

  async createCrmStage(data: any) { return (await this.api.post('/crm/stages/', data)).data }
  async updateCrmStage(id: number, data: any) { return (await this.api.patch(`/crm/stages/${id}/`, data)).data }
  async deleteCrmStage(id: number) { await this.api.delete(`/crm/stages/${id}/`) }

  // --- Champs personnalisés (Studio) --------------------------------------
  // Un seul mécanisme pour toutes les fiches : la cible dit laquelle.
  async getCustomFields(target?: string) {
    const r = await this.api.get('/custom-fields/definitions/', {
      params: { page_size: 200, ...(target ? { target } : {}) },
    })
    return r.data?.results ?? r.data
  }
  async getCustomFieldTargets() {
    return (await this.api.get('/custom-fields/definitions/targets/')).data
  }
  async createCustomField(data: any) {
    return (await this.api.post('/custom-fields/definitions/', data)).data
  }
  async updateCustomField(id: number, data: any) {
    return (await this.api.patch(`/custom-fields/definitions/${id}/`, data)).data
  }
  async deleteCustomField(id: number) {
    await this.api.delete(`/custom-fields/definitions/${id}/`)
  }

  // --- Règles d'automatisation ---------------------------------------------
  async getAutomationRules(params?: any) {
    const r = await this.api.get('/automations/rules/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }
  async getAutomationTargets() {
    return (await this.api.get('/automations/rules/targets/')).data
  }
  async createAutomationRule(data: any) {
    return (await this.api.post('/automations/rules/', data)).data
  }
  async updateAutomationRule(id: number, data: any) {
    return (await this.api.patch(`/automations/rules/${id}/`, data)).data
  }
  async deleteAutomationRule(id: number) { await this.api.delete(`/automations/rules/${id}/`) }
  async runAutomationNow(id: number) {
    return (await this.api.post(`/automations/rules/${id}/run_now/`)).data
  }
  async getAutomationRuns(params?: any) {
    const r = await this.api.get('/automations/runs/', { params: { page_size: 100, ...params } })
    return r.data?.results ?? r.data
  }

  // --- Grilles tarifaires ---------------------------------------------------
  async getPriceLists(params?: any) {
    const r = await this.api.get('/pricing/price-lists/', { params: { page_size: 100, ...params } })
    return r.data?.results ?? r.data
  }
  async createPriceList(data: any) { return (await this.api.post('/pricing/price-lists/', data)).data }
  async updatePriceList(id: number, data: any) {
    return (await this.api.patch(`/pricing/price-lists/${id}/`, data)).data
  }
  async deletePriceList(id: number) { await this.api.delete(`/pricing/price-lists/${id}/`) }

  // --- Discussions sur les fiches -------------------------------------------
  // La fiche visée et son identifiant sont dans l'URL : une seule route sert
  // tous les types d'objet, et le contrôle d'accès reste à un seul endroit.
  async getComments(target: string, objectId: number) {
    return (await this.api.get(`/comments/${target}/${objectId}/`)).data
  }
  async getMentionable(target: string, objectId: number) {
    return (await this.api.get(`/comments/${target}/${objectId}/mentionable/`)).data
  }
  async postComment(
    target: string, objectId: number, body: string,
    mentions: number[] = [], isInternal = true,
  ) {
    return (await this.api.post(`/comments/${target}/${objectId}/`, {
      body, mentions, is_internal: isInternal,
    })).data
  }
  async updateComment(target: string, objectId: number, id: number, body: string) {
    return (await this.api.patch(`/comments/${target}/${objectId}/${id}/`, { body })).data
  }
  async deleteComment(target: string, objectId: number, id: number) {
    await this.api.delete(`/comments/${target}/${objectId}/${id}/`)
  }

  // --- GED centrale ---------------------------------------------------------
  async getDocuments(params?: any) {
    const r = await this.api.get('/documents/', { params: { page_size: 100, ...params } })
    return r.data?.results ?? r.data
  }
  async getDocumentStats(params?: any) {
    return (await this.api.get('/documents/stats/', { params })).data
  }
  async getDocumentFolders() {
    const r = await this.api.get('/documents/folders/')
    return r.data?.results ?? r.data
  }
  async createDocumentFolder(data: any) {
    return (await this.api.post('/documents/folders/', data)).data
  }
  async moveDocument(id: number, folder: number | null) {
    return (await this.api.post(`/documents/${id}/move/`, { folder })).data
  }
  async holdDocument(id: number, legalHold: boolean) {
    return (await this.api.post(`/documents/${id}/hold/`, { legal_hold: legalHold })).data
  }
  async getDocumentVersions(id: number) {
    return (await this.api.get(`/documents/${id}/versions/`)).data
  }
  async uploadDocumentVersion(id: number, file: File, note = '') {
    const form = new FormData()
    form.append('file', file)
    form.append('note', note)
    return (await this.api.post(`/documents/${id}/new_version/`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })).data
  }
  async deleteDocument(id: number) { await this.api.delete(`/documents/${id}/`) }

  // --- Assistance -----------------------------------------------------------
  async getTickets(params?: any) {
    const r = await this.api.get('/helpdesk/tickets/', { params: { page_size: 100, ...params } })
    return r.data?.results ?? r.data
  }
  async getTicketStats(params?: any) {
    return (await this.api.get('/helpdesk/tickets/stats/', { params })).data
  }
  async createTicket(data: any) { return (await this.api.post('/helpdesk/tickets/', data)).data }
  async ticketAction(id: number, action: 'respond' | 'resolve' | 'close' | 'reopen', data: any = {}) {
    return (await this.api.post(`/helpdesk/tickets/${id}/${action}/`, data)).data
  }

  // --- Inventaires physiques -------------------------------------------------
  async getStockCounts(params?: any) {
    const r = await this.api.get('/inventory/counts/', { params: { page_size: 100, ...params } })
    return r.data?.results ?? r.data
  }
  async createStockCount(data: any) { return (await this.api.post('/inventory/counts/', data)).data }
  async openStockCount(id: number, articles?: number[]) {
    return (await this.api.post(`/inventory/counts/${id}/open/`, { articles })).data
  }
  async getStockCountLines(id: number) {
    return (await this.api.get(`/inventory/counts/${id}/lines/`)).data
  }
  async countStockLine(id: number, line: number, quantity: string, note = '') {
    return (await this.api.post(`/inventory/counts/${id}/count_line/`, { line, quantity, note })).data
  }
  async validateStockCount(id: number) {
    return (await this.api.post(`/inventory/counts/${id}/validate_count/`)).data
  }
  async deleteStockCount(id: number) { await this.api.delete(`/inventory/counts/${id}/`) }

  // --- Trésorerie : comptes et mouvements attendus ---------------------------
  async getCashAccounts() {
    const r = await this.api.get('/accounting/cash-accounts/')
    return r.data?.results ?? r.data
  }
  async saveCashAccount(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/accounting/cash-accounts/${id}/`, data)).data
      : (await this.api.post('/accounting/cash-accounts/', data)).data
  }
  async deleteCashAccount(id: number) { await this.api.delete(`/accounting/cash-accounts/${id}/`) }
  async getCashEntries() {
    const r = await this.api.get('/accounting/cash-entries/')
    return r.data?.results ?? r.data
  }
  async saveCashEntry(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/accounting/cash-entries/${id}/`, data)).data
      : (await this.api.post('/accounting/cash-entries/', data)).data
  }
  async deleteCashEntry(id: number) { await this.api.delete(`/accounting/cash-entries/${id}/`) }

  // --- Espace expert-comptable ----------------------------------------------
  async getFirmDossiers() { return (await this.api.get('/accounting/firm/dossiers/')).data }
  async getDocumentRequests(params?: any) {
    const r = await this.api.get('/accounting/document-requests/', { params })
    return r.data?.results ?? r.data
  }
  async createDocumentRequest(data: any) {
    return (await this.api.post('/accounting/document-requests/', data)).data
  }
  async resolveDocumentRequest(id: number, action: 'provide' | 'waive', data: any = {}) {
    return (await this.api.post(`/accounting/document-requests/${id}/${action}/`, data)).data
  }
  async deleteDocumentRequest(id: number) {
    await this.api.delete(`/accounting/document-requests/${id}/`)
  }

  // --- Liasse fiscale, FEC et exports en lot --------------------------------
  async getCashFlowStatement(params?: any) {
    return (await this.api.get('/accounting/reports/cash-flow-statement/', { params })).data
  }
  async getTaxResult(params?: any) {
    return (await this.api.get('/accounting/reports/tax-result/', { params })).data
  }
  async getLiassePreview(params?: any) {
    return (await this.api.get('/accounting/reports/liasse/', { params })).data
  }
  async saveTaxAdjustment(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/accounting/tax-adjustments/${id}/`, data)).data
      : (await this.api.post('/accounting/tax-adjustments/', data)).data
  }
  async deleteTaxAdjustment(id: number) {
    await this.api.delete(`/accounting/tax-adjustments/${id}/`)
  }

  /**
   * Message d'erreur d'un téléchargement.
   *
   * Avec `responseType: 'blob'`, axios enveloppe aussi le corps des réponses
   * d'erreur dans un Blob : `e.response.data.error` vaut alors toujours
   * `undefined`, et l'écran affichait son message générique quel que soit le
   * motif réel — « WeasyPrint manquant » comme « rapport inconnu » se
   * ressemblaient à l'écran. On relit le blob pour retrouver ce que le
   * serveur a effectivement répondu.
   */
  async readBlobError(e: any): Promise<string | null> {
    const data = e?.response?.data
    if (!(data instanceof Blob)) return e?.response?.data?.error || null
    try {
      const parsed = JSON.parse(await data.text())
      return parsed.error || parsed.detail || null
    } catch {
      return null
    }
  }

  /**
   * Téléchargements comptables. Ils passent par le même toast de progression
   * que les autres exports (voir EXPORT_URL_RE) : une liasse de six fichiers
   * met plusieurs secondes, et un bouton sans retour paraît cassé.
   */
  private async downloadFile(url: string, params: any, fallbackName: string) {
    const r = await this.api.get(url, { params, responseType: 'blob' })
    const disposition = r.headers['content-disposition'] || ''
    const match = /filename="?([^"]+)"?/.exec(disposition)
    const objectUrl = window.URL.createObjectURL(new Blob([r.data]))
    const a = document.createElement('a')
    a.href = objectUrl
    a.download = match ? match[1] : fallbackName
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(objectUrl)
    return r.headers
  }
  async downloadLiasse(params?: any) {
    return this.downloadFile('/accounting/reports/liasse/export/', params, 'liasse.zip')
  }
  async downloadFec(params?: any) {
    return this.downloadFile('/accounting/reports/fec/', params, 'fec.txt')
  }
  async downloadBatchExport(params?: any) {
    return this.downloadFile('/accounting/reports/batch-export/', params, 'dossier.zip')
  }

  // --- Outils du cabinet -----------------------------------------------------
  async getFirmCalendar(params?: any) {
    return (await this.api.get('/accounting/firm/calendar/', { params })).data
  }
  async getFirmChecks() {
    return (await this.api.get('/accounting/firm/checks/')).data
  }
  async getClientProfitability(params?: any) {
    return (await this.api.get('/projects/client-profitability/', { params })).data
  }

  // --- Parc automobile -------------------------------------------------------
  async getVehicles(params?: any) {
    const r = await this.api.get('/fleet/vehicles/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }
  async saveVehicle(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/fleet/vehicles/${id}/`, data)).data
      : (await this.api.post('/fleet/vehicles/', data)).data
  }
  async deleteVehicle(id: number) { await this.api.delete(`/fleet/vehicles/${id}/`) }
  async getVehicleEvents(id: number) {
    return (await this.api.get(`/fleet/vehicles/${id}/events/`)).data
  }
  // Avec un justificatif (photo du ticket, PDF de la facture), la dépense part
  // en multipart : un POST JSON ne transporterait pas le fichier.
  async createVehicleEvent(data: any) {
    if (!(data?.receipt instanceof File)) {
      const { receipt, ...sansFichier } = data || {}
      return (await this.api.post('/fleet/events/', sansFichier)).data
    }
    const fd = new FormData()
    Object.entries(data).forEach(([cle, valeur]) => {
      if (valeur === undefined || valeur === null || valeur === '') return
      fd.append(cle, valeur as any)
    })
    return (await this.api.post('/fleet/events/', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })).data
  }
  async getFleetSummary(params?: any) {
    return (await this.api.get('/fleet/summary/', { params })).data
  }

  // --- Budgets ---------------------------------------------------------------
  async getBudgets(params?: any) {
    const r = await this.api.get('/accounting/budgets/', { params })
    return r.data?.results ?? r.data
  }
  async saveBudget(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/accounting/budgets/${id}/`, data)).data
      : (await this.api.post('/accounting/budgets/', data)).data
  }
  async deleteBudget(id: number) { await this.api.delete(`/accounting/budgets/${id}/`) }
  async getBudgetTracking(id: number, params?: any) {
    return (await this.api.get(`/accounting/budgets/${id}/tracking/`, { params })).data
  }

  // --- Recrutement -----------------------------------------------------------
  async getJobPostings(params?: any) {
    const r = await this.api.get('/recruitment/postings/', { params: { page_size: 100, ...params } })
    return r.data?.results ?? r.data
  }
  async saveJobPosting(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/recruitment/postings/${id}/`, data)).data
      : (await this.api.post('/recruitment/postings/', data)).data
  }
  async getApplications(params?: any) {
    const r = await this.api.get('/recruitment/applications/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }
  async saveApplication(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/recruitment/applications/${id}/`, data)).data
      : (await this.api.post('/recruitment/applications/', data)).data
  }
  async hireApplication(id: number, data: any) {
    return (await this.api.post(`/recruitment/applications/${id}/hire/`, data)).data
  }
  async getRecruitmentStats(params?: any) {
    return (await this.api.get('/recruitment/applications/stats/', { params })).data
  }
  async getOnboardingTasks(params?: any) {
    const r = await this.api.get('/recruitment/onboarding-tasks/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }
  async updateOnboardingTask(id: number, data: any) {
    return (await this.api.patch(`/recruitment/onboarding-tasks/${id}/`, data)).data
  }

  // --- Rapports paramétrables ------------------------------------------------
  async getReportDatasets() {
    return (await this.api.get('/reporting/reports/datasets/')).data
  }
  async getReports() {
    const r = await this.api.get('/reporting/reports/')
    return r.data?.results ?? r.data
  }
  async saveReport(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/reporting/reports/${id}/`, data)).data
      : (await this.api.post('/reporting/reports/', data)).data
  }
  async deleteReport(id: number) { await this.api.delete(`/reporting/reports/${id}/`) }
  async runReport(id: number, params?: any) {
    return (await this.api.get(`/reporting/reports/${id}/run/`, { params })).data
  }
  async downloadReport(id: number, params?: any) {
    return this.downloadFile(`/reporting/reports/${id}/export/`, params, 'rapport.xlsx')
  }
  async downloadFirmBatchExport(params?: any) {
    return this.downloadFile('/accounting/firm/batch-export/', params, 'cabinet.zip')
  }

  /** Reprise de balance : aperçu sans `confirm`, écriture avec. */
  async importBalance(file: File, options: { confirm?: boolean; opening_date?: string } = {}) {
    const form = new FormData()
    form.append('file', file)
    if (options.confirm) form.append('confirm', '1')
    if (options.opening_date) form.append('opening_date', options.opening_date)
    return (await this.api.post('/accounting/balance-import/', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })).data
  }

  // --- Espace salarié --------------------------------------------------------
  async getMyDocuments() { return (await this.api.get('/hr/me/documents/')).data }
  async getMyRequests() { return (await this.api.get('/hr/me/requests/')).data }
  async createMyRequest(data: any) { return (await this.api.post('/hr/me/requests/', data)).data }
  async updateMyContactDetails(data: any) {
    return (await this.api.patch('/hr/me/contact-details/', data)).data
  }
  myPayslipPdfUrl(id: number) {
    const base = (import.meta as any).env.VITE_API_URL || 'http://localhost:8000/api/v1'
    return `${base}/hr/me/payslips/${id}/pdf/`
  }

  // Champs personnalisés des opportunités : conservés comme raccourci sur la
  // cible du CRM, pour que la page CRM garde son écran de paramétrage local.
  async getCrmFields() { return this.getCustomFields('crm.opportunity') }
  async createCrmField(data: any) {
    return this.createCustomField({ ...data, target: 'crm.opportunity' })
  }
  async deleteCrmField(id: number) { await this.deleteCustomField(id) }

  // Modèles d'email commerciaux + envoi (variables {client}/{titre}/{montant}/{societe}/{utilisateur}).
  async getCrmEmailTemplates() {
    const r = await this.api.get('/crm/email-templates/', { params: { page_size: 100 } })
    return r.data.results ?? r.data
  }

  async createCrmEmailTemplate(data: { name: string; subject: string; body: string }) {
    return (await this.api.post('/crm/email-templates/', data)).data
  }

  async sendOpportunityEmail(opportunityId: number, data: { subject: string; body: string }) {
    return (await this.api.post(`/crm/opportunities/${opportunityId}/send-email/`, data)).data
  }

  // Formulaires publics de capture de leads.
  async getCrmLeadForms() {
    const r = await this.api.get('/crm/lead-forms/', { params: { page_size: 100 } })
    return r.data.results ?? r.data
  }

  async createCrmLeadForm(data: { name: string; title?: string }) {
    return (await this.api.post('/crm/lead-forms/', data)).data
  }

  async updateCrmLeadForm(id: number, data: any) {
    return (await this.api.patch(`/crm/lead-forms/${id}/`, data)).data
  }

  async deleteCrmLeadForm(id: number) { await this.api.delete(`/crm/lead-forms/${id}/`) }

  // Séquences de relance + inscriptions.
  async getCrmSequences() {
    const r = await this.api.get('/crm/sequences/', { params: { page_size: 100 } })
    return r.data.results ?? r.data
  }

  async createCrmSequence(data: any) { return (await this.api.post('/crm/sequences/', data)).data }
  async updateCrmSequence(id: number, data: any) { return (await this.api.patch(`/crm/sequences/${id}/`, data)).data }
  async deleteCrmSequence(id: number) { await this.api.delete(`/crm/sequences/${id}/`) }

  async enrollOpportunity(opportunityId: number, sequenceId: number) {
    return (await this.api.post(`/crm/opportunities/${opportunityId}/enroll/`, { sequence: sequenceId })).data
  }

  async unenrollOpportunity(opportunityId: number) {
    return (await this.api.post(`/crm/opportunities/${opportunityId}/unenroll/`, {})).data
  }

  async getOpportunityEnrollments(opportunityId: number) {
    return (await this.api.get(`/crm/opportunities/${opportunityId}/enrollments/`)).data
  }

  // Historique commercial d'un client (fiche contact).
  async getCrmContactSummary(contactId: number) {
    return (await this.api.get(`/crm/contact-summary/${contactId}/`)).data
  }

  // Sites endpoints
  async getSites(params?: any) {
    const response = await this.api.get('/sites/', { params })
    return response.data
  }

  async getSite(id: number) {
    const response = await this.api.get(`/sites/${id}/`)
    return response.data
  }

  // Applique l'ordre optimisé au planning d'une équipe (réordonne les créneaux).
  async applyRoute(agent: number, date: string): Promise<{ message?: string; applied: number; saved_km: number }> {
    const response = await this.api.post('/scheduling/apply-route/', { agent, date })
    return response.data
  }

  // Points d'intervention géolocalisés : sites + sièges des clients + couverture.
  async getGeoPoints(): Promise<{
    sites: { total: number; located: number }; contacts: { total: number; located: number };
    total: number; located: number; unlocated: number; by_source: Record<string, number>;
    points: { type: 'site' | 'contact'; id: number; label: string; client: string | null; lat: number; lng: number; geo_source: string }[];
  }> {
    const response = await this.api.get('/scheduling/geo-points/')
    return response.data
  }

  // Optimisation de tournée(s) : un ou plusieurs agents, sur des points (sites
  // ou sièges) choisis, ou par journée d'un agent. Routes réelles via OSRM si dispo.
  async optimizeRoute(opts: {
    points?: { type: 'site' | 'contact'; id: number }[];
    numAgents?: number; agent?: number; date?: string;
  }): Promise<{
    count: number; agents: number; skipped: { type: string; id: number; label?: string }[]; distance_source: string;
    optimized_km: number; baseline_km: number; saved_km: number; saved_pct: number; optimized_minutes: number;
    routes: {
      vehicle: number; km: number; minutes: number;
      stops: { sequence: number; type: string; id: number; label: string; client: string | null; lat: number; lng: number }[];
    }[];
  }> {
    const response = await this.api.post('/scheduling/optimize-route/', {
      points: opts.points, num_agents: opts.numAgents, agent: opts.agent, date: opts.date,
    })
    return response.data
  }

  async getSiteQrCode(id: number): Promise<{ url: string; identifier: string }> {
    const response = await this.api.get(`/sites/${id}/qrcode/`, { responseType: 'blob' })
    const identifier = response.headers['x-site-identifier'] || ''
    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'image/png' }))
    return { url, identifier }
  }

  async createSite(data: any) {
    const response = await this.api.post('/sites/', data)
    return response.data
  }

  async updateSite(id: number, data: any) {
    const response = await this.api.patch(`/sites/${id}/`, data)
    return response.data
  }

  async deleteSite(id: number) {
    await this.api.delete(`/sites/${id}/`)
  }

  // Contracts endpoints
  async getContracts(params?: any) {
    const response = await this.api.get('/contracts/', { params })
    return response.data
  }

  async createContract(data: any) {
    const response = await this.api.post('/contracts/', data)
    return response.data
  }

  async updateContract(id: number, data: any) {
    const response = await this.api.patch(`/contracts/${id}/`, data)
    return response.data
  }

  async deleteContract(id: number) {
    await this.api.delete(`/contracts/${id}/`)
  }

  // Annuaire des collègues (nom, avatar) : ouvert à tous les membres de la
  // société, contrairement à getUsers qui relève de la section Utilisateurs.
  async getUserDirectory() {
    const response = await this.api.get('/auth/users/directory/')
    return response.data
  }

  // Users API
  async getUsers(params?: any) {
    const response = await this.api.get('/auth/users/', { params })
    return response.data
  }

  async getUser(id: number) {
    const response = await this.api.get(`/auth/users/${id}/`)
    return response.data
  }

  async createUser(data: any) {
    const response = await this.api.post('/auth/users/', data)
    return response.data
  }

  async updateUser(id: number, data: any) {
    const response = await this.api.patch(`/auth/users/${id}/`, data)
    return response.data
  }

  async deleteUser(id: number) {
    await this.api.delete(`/auth/users/${id}/`)
  }

  // Messagerie interne
  async getConversations() {
    const response = await this.api.get('/messaging/conversations/')
    return response.data
  }

  async createConversation(data: { participant_ids: number[]; name?: string; is_group?: boolean }) {
    const response = await this.api.post('/messaging/conversations/', data)
    return response.data
  }

  async getConversationMessages(conversationId: number, before?: number) {
    const response = await this.api.get(`/messaging/conversations/${conversationId}/messages/`, {
      params: before ? { before } : undefined,
    })
    return response.data
  }

  async sendMessage(conversationId: number, content: string) {
    const response = await this.api.post(`/messaging/conversations/${conversationId}/messages/`, { content })
    return response.data
  }

  async markConversationRead(conversationId: number) {
    const response = await this.api.post(`/messaging/conversations/${conversationId}/read/`)
    return response.data
  }

  async getUnreadMessagesCount() {
    const response = await this.api.get('/messaging/conversations/unread-count/')
    return response.data
  }

  async sendAttachment(conversationId: number, file: File, content = '') {
    const formData = new FormData()
    formData.append('attachment', file, file.name)
    if (content) formData.append('content', content)
    const response = await this.api.post(
      `/messaging/conversations/${conversationId}/messages/`,
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' } }
    )
    return response.data
  }

  async sendVoiceMessage(conversationId: number, audio: Blob, durationSeconds: number, fileName = 'voice.webm') {
    const formData = new FormData()
    formData.append('attachment', audio, fileName)
    formData.append('duration_seconds', String(durationSeconds))
    const response = await this.api.post(
      `/messaging/conversations/${conversationId}/messages/`,
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' } }
    )
    return response.data
  }

  async editMessage(conversationId: number, messageId: number, content: string) {
    const response = await this.api.patch(
      `/messaging/conversations/${conversationId}/messages/${messageId}/`,
      { content }
    )
    return response.data
  }

  async deleteMessage(conversationId: number, messageId: number) {
    const response = await this.api.delete(
      `/messaging/conversations/${conversationId}/messages/${messageId}/`
    )
    return response.data
  }

  async searchMessages(query: string) {
    const response = await this.api.get('/messaging/conversations/search/', {
      params: { q: query },
    })
    return response.data
  }

  async getOnlineUsers() {
    const response = await this.api.get('/messaging/conversations/online/')
    return response.data
  }

  async getIceServers() {
    const response = await this.api.get('/messaging/conversations/ice-servers/')
    return response.data
  }

  async renameConversation(conversationId: number, name: string) {
    const response = await this.api.post(`/messaging/conversations/${conversationId}/rename/`, { name })
    return response.data
  }

  async updateConversationParticipants(conversationId: number, changes: { add_ids?: number[]; remove_ids?: number[] }) {
    const response = await this.api.post(`/messaging/conversations/${conversationId}/participants/`, changes)
    return response.data
  }

  // Télécharge un média protégé (JWT requis) et renvoie une URL objet locale.
  // ``path`` vaut « /api/v1/media/... » : on le sert relativement à la baseURL
  // (qui est déjà .../api/v1, absolue en dev ou relative en production).
  async fetchProtectedMedia(path: string): Promise<string> {
    const response = await this.api.get(path.replace(/^\/api\/v1/, ''), { responseType: 'blob' })
    return URL.createObjectURL(response.data)
  }

  // Contact Categories and Tags
  async getContactCategories() {
    const response = await this.api.get('/contacts/categories/')
    return response.data
  }

  // Site Categories
  async getSiteCategories() {
    const response = await this.api.get('/sites/categories/')
    return response.data
  }

  // Articles API
  async getArticles(params?: any) {
    const response = await this.api.get('/articles/articles/', { params })
    return response.data
  }

  async getArticle(id: number) {
    const response = await this.api.get(`/articles/articles/${id}/`)
    return response.data
  }

  async createArticle(data: any) {
    const response = await this.api.post('/articles/articles/', data)
    return response.data
  }

  async updateArticle(id: number, data: any) {
    const response = await this.api.patch(`/articles/articles/${id}/`, data)
    return response.data
  }

  async deleteArticle(id: number) {
    await this.api.delete(`/articles/articles/${id}/`)
  }

  async duplicateArticle(id: number) {
    const response = await this.api.post(`/articles/articles/${id}/duplicate/`)
    return response.data
  }

  async getArticleStats() {
    const response = await this.api.get('/articles/articles/stats/')
    return response.data
  }

  // Categories API
  async getCategories(params?: any) {
    const response = await this.api.get('/articles/categories/', { params })
    return response.data
  }

  async createCategory(data: any) {
    const response = await this.api.post('/articles/categories/', data)
    return response.data
  }

  async updateCategory(id: number, data: any) {
    const response = await this.api.patch(`/articles/categories/${id}/`, data)
    return response.data
  }

  async deleteCategory(id: number) {
    await this.api.delete(`/articles/categories/${id}/`)
  }

  // Units API
  async getUnits(params?: any) {
    const response = await this.api.get('/articles/units/', { params })
    return response.data
  }

  async createUnit(data: any) {
    const response = await this.api.post('/articles/units/', data)
    return response.data
  }

  async updateUnit(id: number, data: any) {
    const response = await this.api.patch(`/articles/units/${id}/`, data)
    return response.data
  }

  async deleteUnit(id: number) {
    await this.api.delete(`/articles/units/${id}/`)
  }

  // Accounting Accounts API
  async getAccountingAccounts(params?: any) {
    const response = await this.api.get('/accounting/accounts/', { params })
    return response.data
  }

  async createAccountingAccount(data: any) {
    const response = await this.api.post('/accounting/accounts/', data)
    return response.data
  }

  // ===== Comptabilité (Tunisian accounting) =====
  // Recomptabilise tous les documents. Long sur une grosse base : timeout large.
  async syncAccounting() {
    const response = await this.api.post('/accounting/sync/', {}, { timeout: 120000 })
    return response.data
  }

  // Les deux listes sont paginées côté API : on renvoie directement les lignes.
  async getLedgerAccounts(params?: any) {
    const r = await this.api.get('/accounting/accounts/', { params: { page_size: 500, ...params } })
    return r.data?.results ?? r.data
  }

  async getJournalEntries(params?: any) {
    const r = await this.api.get('/accounting/journal-entries/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }

  // ── RH & Paie ─────────────────────────────────────────────────────────
  async hrList(resource: string, params?: Record<string, any>) {
    const response = await this.api.get(`/hr/${resource}/`, { params })
    return response.data
  }

  async hrCreate(resource: string, payload: any) {
    const response = await this.api.post(`/hr/${resource}/`, payload)
    return response.data
  }

  async hrUpdate(resource: string, id: number, payload: any) {
    const response = await this.api.patch(`/hr/${resource}/${id}/`, payload)
    return response.data
  }

  // Actions : approbation d'un congé, calcul ou clôture d'une période…
  async hrAction(resource: string, id: number, action: string, payload: any = {}) {
    const response = await this.api.post(`/hr/${resource}/${id}/${action}/`, payload, {
      timeout: 300000,   // le calcul d'une paie complète peut être long
    })
    return response.data
  }

  // Bulletin PDF : téléchargement direct, comme les autres documents.
  async hrDownloadPayslip(payslipId: number, filename: string) {
    const response = await this.api.get(`/hr/payslips/${payslipId}/pdf/`, {
      responseType: 'blob', timeout: 120000,
    })
    const url = window.URL.createObjectURL(new Blob([response.data]))
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(url)
  }

  async hrPayslipTotals(periodId: number) {
    const response = await this.api.get('/hr/payslips/totals/', { params: { period: periodId } })
    return response.data
  }

  async hrAttendanceSummary(params: { start_date: string; end_date: string }) {
    const response = await this.api.get('/hr/attendance/summary/', { params })
    return response.data
  }

  // Ouvre un accès applicatif à un employé : le serveur crée ou rattache le
  // compte, avec un rôle sans aucun module de back-office.
  async hrGrantAccess(employeeId: number, payload: { email?: string; role?: string }) {
    const response = await this.api.post(`/hr/employees/${employeeId}/grant_access/`, payload)
    return response.data
  }

  // Assistant IA — moteur auto-hébergé, voir apps/ai côté backend.
  async getAiStatus() {
    const response = await this.api.get('/ai/status/')
    return response.data
  }

  // La réponse contient `reponse` (la rédaction) ET `donnees` (les résultats
  // bruts des outils). Afficher les chiffres depuis `donnees` : le modèle
  // déforme les montants qu'il recopie.
  async askAi(payload: { question: string; history?: { role: string; content: string }[] }) {
    const response = await this.api.post('/ai/chat/', payload, { timeout: 300000 })
    return response.data
  }

  // Actions proposées par l'assistant. On n'envoie qu'un identifiant : ce qui
  // s'exécute est la charge utile préparée côté serveur au moment de la
  // proposition, jamais un contenu reconstruit ici.
  async confirmAiAction(actionId: number) {
    return (await this.api.post(`/ai/actions/${actionId}/confirm/`, {})).data
  }
  async cancelAiAction(actionId: number) {
    return (await this.api.post(`/ai/actions/${actionId}/cancel/`, {})).data
  }

  // Scan d'une facture fournisseur qui débouche sur une PROPOSITION, pas sur un
  // formulaire : le serveur lit le document, prépare la saisie complète et rend
  // un récapitulatif à confirmer via confirmAiAction(). C'est le chemin « une
  // seule main » (mobile) ; le formulaire de la page Achats reste là pour tout
  // ce qui demande une correction. 422 = document lu mais inexploitable, avec
  // les champs partiels pour se rabattre sur le formulaire.
  async proposePurchaseInvoiceFromScan(file: File, supplierId?: number) {
    const fd = new FormData()
    fd.append('file', file)
    if (supplierId) fd.append('fournisseur_id', String(supplierId))
    const response = await this.api.post('/ai/ocr/facture-achat/', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    })
    return response.data as {
      action_proposee: { id: number; outil: string; recapitulatif: string; expire_a: string }
      champs: Record<string, any>
      methode: string
    }
  }

  // Briefing du matin, préparé de nuit côté serveur. Le serveur répond 204
  // quand il n'y en a pas (tâche non passée, assistant coupé, journée sans
  // signal) : on renvoie `null` plutôt qu'une erreur, la carte disparaît.
  async getAiBriefingToday() {
    const response = await this.api.get('/ai/briefing/today/')
    return response.status === 204 || !response.data ? null : response.data
  }

  // Échéances légales (fiscales et sociales) autour de la date du jour.
  async getFiscalDeadlines(params?: { horizon_days?: number; amounts?: 0 | 1 }) {
    const response = await this.api.get('/accounting/deadlines/', { params, timeout: 120000 })
    return response.data
  }

  // Pointage déclaratif d'une échéance (aucune télédéclaration n'est effectuée).
  async markFiscalDeadline(payload: {
    code: string
    period_key: string
    due_date?: string
    filed?: boolean
    filed_at?: string
    amount_paid?: number
    reference?: string
  }) {
    const response = await this.api.post('/accounting/deadlines/mark/', payload)
    return response.data
  }

  async getVatDeclaration(year: number, month: number) {
    const response = await this.api.get('/accounting/reports/vat-declaration/', { params: { year, month } })
    return response.data
  }

  async getMonthlyTaxDeclaration(year: number, month: number) {
    const response = await this.api.get('/accounting/reports/monthly-tax/', { params: { year, month }, timeout: 120000 })
    return response.data
  }

  async downloadMonthlyTaxPdf(year: number, month: number) {
    const response = await this.api.get('/accounting/reports/monthly-tax/pdf/', {
      params: { year, month }, responseType: 'blob', timeout: 120000,
    })
    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `declaration_${year}_${String(month).padStart(2, '0')}.pdf`
    document.body.appendChild(a); a.click(); a.remove()
    window.URL.revokeObjectURL(url)
  }

  // Export TEJ : XML mensuel des certificats de RS (règlements fournisseurs),
  // prêt à déposer sur tej.finances.gov.tn. Le nom de fichier normalisé
  // (MATRICULE-ANNEE-MOIS-ACTE.xml) vient du backend.
  async downloadTejRsXml(year: number, month: number) {
    const response = await this.api.get('/accounting/reports/tej-rs/', {
      params: { year, month }, responseType: 'blob', timeout: 120000,
    })
    const dispo = response.headers['content-disposition'] || ''
    const name = /filename="([^"]+)"/.exec(dispo)?.[1] || `tej-rs-${year}-${month}.xml`
    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/xml' }))
    const a = document.createElement('a')
    a.href = url
    a.download = name
    document.body.appendChild(a); a.click(); a.remove()
    window.URL.revokeObjectURL(url)
  }

  // Les rapports comptables peuvent agréger beaucoup d'écritures et passent par
  // le tunnel distant : le timeout par défaut (10s) les annule (« canceled »).
  // On leur accorde une fenêtre plus large, comme l'export.
  private async reportGet(path: string, params: Record<string, any>) {
    const response = await this.api.get(path, { params, timeout: 120000 })
    return response.data
  }

  async getSalesJournal(dateFrom: string, dateTo: string) {
    return this.reportGet('/accounting/reports/sales-journal/', { date_from: dateFrom, date_to: dateTo })
  }

  async getTrialBalance(dateFrom: string, dateTo: string) {
    return this.reportGet('/accounting/reports/trial-balance/', { date_from: dateFrom, date_to: dateTo })
  }

  async getGeneralLedger(dateFrom: string, dateTo: string, account?: string) {
    return this.reportGet('/accounting/reports/general-ledger/', { date_from: dateFrom, date_to: dateTo, account })
  }

  async getIncomeStatement(dateFrom: string, dateTo: string) {
    return this.reportGet('/accounting/reports/income-statement/', { date_from: dateFrom, date_to: dateTo })
  }

  // État de résultat au format NC 01 (rubriques normalisées, comparatif N-1).
  async getIncomeStatementSce(dateFrom: string, dateTo: string) {
    return this.reportGet('/accounting/reports/income-statement-sce/', { date_from: dateFrom, date_to: dateTo })
  }
  // Notes aux états financiers (NC 01) et états annexes.
  async getFinancialNotes(dateFrom: string, dateTo: string) {
    return this.reportGet('/accounting/reports/notes/', { date_from: dateFrom, date_to: dateTo })
  }
  async getProvisionalInstalments(year: number) {
    return (await this.api.get('/accounting/reports/provisional-instalments/', { params: { year } })).data
  }
  async getEmployerDeclaration(year: number) {
    return (await this.api.get('/accounting/reports/employer-declaration/', { params: { year } })).data
  }
  async getStockVariation(year: number) {
    return (await this.api.get('/accounting/stock-variation/', { params: { year } })).data
  }
  async postStockVariation(year: number) {
    return (await this.api.post('/accounting/stock-variation/', { year })).data
  }
  async getBalanceSheet(asOf: string) {
    return this.reportGet('/accounting/reports/balance-sheet/', { as_of: asOf })
  }

  // --- Écritures comptables : saisie manuelle (OD) ------------------------- #
  async createJournalEntry(payload: any) {
    return (await this.api.post('/accounting/journal-entries/', payload)).data
  }
  async deleteJournalEntry(id: number) {
    await this.api.delete(`/accounting/journal-entries/${id}/`)
  }

  // --- État du grand livre et verrou de période ---------------------------- #
  async getJournalStatus() {
    return (await this.api.get('/accounting/journal-status/')).data
  }
  async getAccountingLock() {
    return (await this.api.get('/accounting/lock/')).data
  }
  async setAccountingLock(lockDate: string | null) {
    return (await this.api.post('/accounting/lock/', { lock_date: lockDate })).data
  }

  // --- Immobilisations ------------------------------------------------------ #
  async getFixedAssets(params?: any) {
    const r = await this.api.get('/accounting/fixed-assets/', { params: { page_size: 200, ...params } })
    return r.data?.results ?? r.data
  }
  async createFixedAsset(payload: any) {
    return (await this.api.post('/accounting/fixed-assets/', payload)).data
  }
  async deleteFixedAsset(id: number) {
    await this.api.delete(`/accounting/fixed-assets/${id}/`)
  }
  async getAssetRegister(asOf: string) {
    return (await this.api.get('/accounting/fixed-assets/register/', { params: { as_of: asOf } })).data
  }
  async postAssetDepreciation(year: number) {
    return (await this.api.post('/accounting/fixed-assets/post-depreciation/', { year })).data
  }
  async disposeFixedAsset(id: number, payload: { date: string; amount: string }) {
    return (await this.api.post(`/accounting/fixed-assets/${id}/dispose/`, payload)).data
  }

  // --- Clôture d'exercice --------------------------------------------------- #
  async getClosingPreview(year: number) {
    return (await this.api.get('/accounting/closing/', { params: { year } })).data
  }
  async closeFiscalYear(year: number) {
    return (await this.api.post('/accounting/closing/', { year }, { timeout: 120000 })).data
  }
  async reopenFiscalYear(year: number) {
    return (await this.api.delete('/accounting/closing/', { params: { year } })).data
  }

  async getPartnerLedger(dateFrom: string, dateTo: string, partner?: string) {
    return this.reportGet('/accounting/reports/partner-ledger/', { date_from: dateFrom, date_to: dateTo, partner })
  }

  async getCashflowForecast(weeks = 12) {
    return this.reportGet('/accounting/reports/cashflow-forecast/', { weeks })
  }

  async getAgedBalance(asOf: string) {
    return this.reportGet('/accounting/reports/aged-balance/', { as_of: asOf })
  }

  async getTaxReport(dateFrom: string, dateTo: string) {
    return this.reportGet('/accounting/reports/tax-report/', { date_from: dateFrom, date_to: dateTo })
  }

  async getRevenueByPartner(dateFrom: string, dateTo: string) {
    return this.reportGet('/accounting/reports/revenue-by-partner/', { date_from: dateFrom, date_to: dateTo })
  }

  // month (1-12) = détail des factures de ce mois ; absent = toute l'année.
  async getRevenueByMonth(year: number, month?: number) {
    return this.reportGet('/accounting/reports/revenue-by-month/', { year, month: month || undefined })
  }

  // Impayés par équipe de vente (« État par PV » d'Odoo).
  async getUnpaidByTeam(dateFrom?: string, dateTo?: string) {
    return this.reportGet('/accounting/reports/unpaid-by-team/', {
      date_from: dateFrom || undefined, date_to: dateTo || undefined,
    })
  }
  async getUnpaidInvoices(dateFrom?: string, dateTo?: string, partner?: string) {
    return this.reportGet('/accounting/reports/unpaid-invoices/', {
      date_from: dateFrom || undefined, date_to: dateTo || undefined, partner: partner || undefined,
    })
  }

  async exportAccountingReport(report: string, fmt: 'xlsx' | 'pdf', params: Record<string, any>) {
    const response = await this.api.get('/accounting/reports/export/', {
      params: { report, fmt, ...params },
      responseType: 'blob',
      // Un grand livre d'exercice complet fait cinq mégaoctets en Excel : la
      // limite par défaut (10 s) le coupait systématiquement. Le PDF détaillé
      // (WeasyPrint, ~1000 lignes sur le Pi) dépasse parfois 2 min : 5 min.
      timeout: fmt === 'pdf' ? 300000 : 120000,
    })
    const url = window.URL.createObjectURL(new Blob([response.data]))
    const a = document.createElement('a')
    a.href = url
    a.download = `${report}.${fmt}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(url)
  }

  // Download an invoice PDF (authenticated) and save it with the server-set filename.
  async downloadInvoicePdf(invoice: { id: number; contact_name?: string; invoice_number?: string; issue_date?: string }) {
    const response = await this.api.get(`/billing/invoices/${invoice.id}/pdf/`, {
      responseType: 'blob',
      timeout: 60000, // la génération PDF peut dépasser les 10 s par défaut (Pi)
    })

    // Prefer the filename the backend put in Content-Disposition.
    let fileName = ''
    const disposition = response.headers['content-disposition']
    if (disposition) {
      const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
      if (match) fileName = decodeURIComponent(match[1])
    }
    // Fallback: build "<client>_<date>_<number>.pdf" from the invoice data.
    if (!fileName) {
      const safeClient = (invoice.contact_name || 'Client').replace(/[^\w\-]+/g, '_').replace(/^_+|_+$/g, '') || 'Client'
      const number = (invoice.invoice_number || '').replace(/\//g, '-')
      fileName = [safeClient, invoice.issue_date, number].filter(Boolean).join('_') + '.pdf'
    }

    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' }))
    const link = document.createElement('a')
    link.href = url
    link.download = fileName
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.URL.revokeObjectURL(url)
  }

  // Lien wa.me pré-rempli pour relancer un client par WhatsApp (gratuit, aucun envoi auto).
  async getInvoiceWhatsappLink(invoiceId: number): Promise<{ url: string; phone: string; has_phone: boolean }> {
    const response = await this.api.get(`/billing/invoices/${invoiceId}/whatsapp/`)
    return response.data
  }

  // ---- Bons de livraison --------------------------------------------------
  async getDeliveryNotes(params?: any) {
    const r = await this.api.get('/billing/delivery-notes/', { params: { page_size: 200, ...params } })
    return r.data.results ?? r.data
  }

  async createDeliveryNote(data: any) { return (await this.api.post('/billing/delivery-notes/', data)).data }
  async deleteDeliveryNote(id: number) { await this.api.delete(`/billing/delivery-notes/${id}/`) }

  // Génère un BL depuis une facture (reprend client + lignes/quantités).
  async createDeliveryNoteFromInvoice(invoiceId: number, deliveryDate?: string) {
    return (await this.api.post('/billing/delivery-notes/from_invoice/', {
      invoice: invoiceId, delivery_date: deliveryDate,
    })).data
  }

  async downloadDeliveryNotePdf(id: number, number: string) {
    const response = await this.api.get(`/billing/delivery-notes/${id}/pdf/`, { responseType: 'blob' })
    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `${number.replace('/', '-')}.pdf`
    document.body.appendChild(a); a.click(); a.remove()
    window.URL.revokeObjectURL(url)
  }

  // Relance SMS via la passerelle HTTP configurée de la société (envoi immédiat).
  async sendInvoiceSms(invoiceId: number): Promise<{ message: string }> {
    return (await this.api.post(`/billing/invoices/${invoiceId}/sms/`, {})).data
  }

  // Relevé de compte client (PDF) — période optionnelle.
  async downloadClientStatement(contactId: number, contactName?: string, from?: string, to?: string) {
    const response = await this.api.get(`/billing/contacts/${contactId}/statement/`, {
      params: { from: from || undefined, to: to || undefined },
      responseType: 'blob',
      timeout: 60000,
    })
    let fileName = ''
    const disposition = response.headers['content-disposition']
    if (disposition) {
      const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
      if (match) fileName = decodeURIComponent(match[1])
    }
    if (!fileName) {
      const safe = (contactName || 'client').replace(/[^\w\-]+/g, '_').replace(/^_+|_+$/g, '') || 'client'
      fileName = `releve_${safe}.pdf`
    }
    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' }))
    const link = document.createElement('a')
    link.href = url
    link.download = fileName
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.URL.revokeObjectURL(url)
  }

  // ---- Factures récurrentes (abonnements) ----
  async getRecurringInvoices() {
    return (await this.api.get('/billing/recurring-invoices/')).data
  }
  async getRecurringInvoice(id: number) {
    return (await this.api.get(`/billing/recurring-invoices/${id}/`)).data
  }
  async createRecurringInvoice(payload: any) {
    return (await this.api.post('/billing/recurring-invoices/', payload)).data
  }
  async updateRecurringInvoice(id: number, payload: any) {
    return (await this.api.put(`/billing/recurring-invoices/${id}/`, payload)).data
  }
  async deleteRecurringInvoice(id: number) {
    await this.api.delete(`/billing/recurring-invoices/${id}/`)
  }
  async generateRecurringNow(id: number) {
    return (await this.api.post(`/billing/recurring-invoices/${id}/generate-now/`)).data
  }

  // ---- Portail client ----
  async generatePortalLink(contactId: number) {
    const response = await this.api.post(`/billing/contacts/${contactId}/portal-link/`)
    return response.data
  }

  // ---- Gestion de stock ----
  async getStockLevels(warehouseId?: number) {
    const response = await this.api.get('/inventory/levels/', { params: warehouseId ? { warehouse: warehouseId } : {} })
    return response.data
  }

  async getExpiringLots(withinDays?: number) {
    const response = await this.api.get('/inventory/expiring/', { params: withinDays ? { within: withinDays } : {} })
    return response.data
  }

  async getStockMoves(params: any = {}) {
    const response = await this.api.get('/inventory/moves/', { params: { page_size: 50, ...params } })
    return response.data
  }

  async createStockMove(data: any) {
    const response = await this.api.post('/inventory/moves/', data)
    return response.data
  }

  async deleteStockMove(id: number) {
    await this.api.delete(`/inventory/moves/${id}/`)
  }

  async getWarehouses() {
    const response = await this.api.get('/inventory/warehouses/', { params: { page_size: 100 } })
    return response.data
  }

  async createWarehouse(data: any) {
    const response = await this.api.post('/inventory/warehouses/', data)
    return response.data
  }

  async createStockLot(data: any) {
    const response = await this.api.post('/inventory/lots/', data)
    return response.data
  }

  // Lignes par défaut d'une facture manuelle pour un client sous convention.
  async getConventionLines(contact: number, date?: string) {
    const response = await this.api.get('/billing/invoices/convention-lines/',
      { params: { contact, date } })
    return response.data
  }

  // Facturation mensuelle des conventions (dry_run = aperçu sans création).
  async generateMonthlyInvoices(year: number, month: number, dryRun: boolean) {
    const response = await this.api.post('/billing/invoices/generate-monthly/',
      { year, month, dry_run: dryRun })
    return response.data
  }

  // ---- Rapprochement bancaire ----
  async getBankStatements() {
    const response = await this.api.get('/accounting/bank-statements/', { params: { page_size: 100 } })
    return response.data?.results ?? response.data
  }

  async uploadBankStatement(file: File, label?: string, bankName?: string) {
    const form = new FormData()
    form.append('file', file)
    if (label) form.append('label', label)
    if (bankName) form.append('bank_name', bankName)
    const response = await this.api.post('/accounting/bank-statements/', form,
      { headers: { 'Content-Type': undefined } as any })
    return response.data
  }

  async getBankStatementLines(statementId: number, status?: string) {
    const response = await this.api.get(`/accounting/bank-statements/${statementId}/lines/`,
      { params: status ? { status } : {} })
    return response.data
  }

  // `kind` distingue un encaissement client ('customer') d'un décaissement
  // fournisseur ('supplier') : le relevé porte les deux sens.
  async bankStatementLineAction(statementId: number, action: string, lineId: number,
                                paymentId?: number, kind?: string) {
    const response = await this.api.post(`/accounting/bank-statements/${statementId}/${action}/`,
      { line_id: lineId, payment_id: paymentId, kind })
    return response.data
  }

  async autoMatchBankStatement(statementId: number) {
    const response = await this.api.post(`/accounting/bank-statements/${statementId}/auto-match/`)
    return response.data
  }

  async deleteBankStatement(statementId: number) {
    await this.api.delete(`/accounting/bank-statements/${statementId}/`)
  }

  // (Ré)envoie une facture validée par email au client (PDF joint).
  async emailInvoice(invoiceId: number) {
    const response = await this.api.post(`/billing/invoices/${invoiceId}/email/`, {}, { timeout: 60000 })
    return response.data
  }

  // Email de test avec la config d'envoi de la société (settings non sauvegardés acceptés).
  // ``to`` : destinataire choisi ; sans lui, l'email part vers l'utilisateur connecté.
  async testCompanyEmail(companyId: number, settings?: any, to?: string) {
    const response = await this.api.post(`/companies/${companyId}/email-test/`, { settings, to: to || undefined })
    return response.data
  }

  // Certificat de retenue à la source d'un règlement client (RS subie).
  async downloadRsCertificate(paymentId: number) {
    const response = await this.api.get(`/billing/payments/${paymentId}/download_certificate/`, {
      responseType: 'blob',
      timeout: 60000,
    })
    let fileName = `Certificat_RS_${paymentId}.pdf`
    const disposition = response.headers['content-disposition']
    if (disposition) {
      const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
      if (match) fileName = decodeURIComponent(match[1])
    }
    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' }))
    const link = document.createElement('a')
    link.href = url
    link.download = fileName
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.URL.revokeObjectURL(url)
  }

  // Download a sales order (devis) PDF (authenticated) with the server-set filename.
  async downloadSalesOrderPdf(order: { id: number; contact_name?: string; order_number?: string; order_date?: string }) {
    const response = await this.api.get(`/billing/sales-orders/${order.id}/pdf/`, {
      responseType: 'blob',
      timeout: 60000,
    })

    let fileName = ''
    const disposition = response.headers['content-disposition']
    if (disposition) {
      const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
      if (match) fileName = decodeURIComponent(match[1])
    }
    if (!fileName) {
      const safeClient = (order.contact_name || 'Client').replace(/[^\w\-]+/g, '_').replace(/^_+|_+$/g, '') || 'Client'
      const number = (order.order_number || '').replace(/\//g, '-')
      fileName = 'Devis_' + [safeClient, order.order_date, number].filter(Boolean).join('_') + '.pdf'
    }

    const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' }))
    const link = document.createElement('a')
    link.href = url
    link.download = fileName
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.URL.revokeObjectURL(url)
  }

  // --- Point de vente --------------------------------------------------------
  async getRegisters(params?: any) {
    const r = await this.api.get('/pos/registers/', { params })
    return r.data?.results ?? r.data
  }
  async saveRegister(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/pos/registers/${id}/`, data)).data
      : (await this.api.post('/pos/registers/', data)).data
  }
  async openPosSession(registerId: number, openingFloat: string) {
    return (await this.api.post(`/pos/registers/${registerId}/open-session/`, {
      opening_float: openingFloat,
    })).data
  }
  async getFloorPlan(registerId: number) {
    return (await this.api.get(`/pos/registers/${registerId}/floor/`)).data
  }
  async getPosSessions(params?: any) {
    const r = await this.api.get('/pos/sessions/', { params })
    return r.data?.results ?? r.data
  }
  async getPosZ(sessionId: number) {
    return (await this.api.get(`/pos/sessions/${sessionId}/z/`)).data
  }
  async closePosSession(sessionId: number, countedCash: string, note = '') {
    return (await this.api.post(`/pos/sessions/${sessionId}/close/`, {
      counted_cash: countedCash, note,
    })).data
  }
  async getPosCashMovements(sessionId: number) {
    return (await this.api.get(`/pos/sessions/${sessionId}/cash-movements/`)).data
  }
  async createPosCashMovement(sessionId: number, data: any) {
    return (await this.api.post(`/pos/sessions/${sessionId}/cash-movements/`, data)).data
  }
  async getPosCatalog() {
    return (await this.api.get('/pos/catalog/')).data
  }
  async getPosOrder(id: number) {
    return (await this.api.get(`/pos/orders/${id}/`)).data
  }
  async createPosOrder(data: any) {
    return (await this.api.post('/pos/orders/', data)).data
  }
  async addPosLine(orderId: number, data: any) {
    return (await this.api.post(`/pos/orders/${orderId}/lines/`, data)).data
  }
  async removePosLine(orderId: number, lineId: number) {
    return (await this.api.delete(`/pos/orders/${orderId}/lines/${lineId}/`)).data
  }
  async payPosOrder(orderId: number, payments: any[]) {
    return (await this.api.post(`/pos/orders/${orderId}/pay/`, { payments })).data
  }
  async cancelPosOrder(orderId: number) {
    return (await this.api.post(`/pos/orders/${orderId}/cancel/`, {})).data
  }
  async invoicePosOrder(orderId: number, contact?: number) {
    return (await this.api.post(`/pos/orders/${orderId}/invoice/`, { contact })).data
  }
  async sendPosOrderToKitchen(orderId: number, course = '') {
    return (await this.api.post(`/pos/orders/${orderId}/send-to-kitchen/`, { course })).data
  }
  async getPosFloors(params?: any) {
    const r = await this.api.get('/pos/floors/', { params })
    return r.data?.results ?? r.data
  }
  async savePosFloor(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/pos/floors/${id}/`, data)).data
      : (await this.api.post('/pos/floors/', data)).data
  }
  async getPosTables(params?: any) {
    const r = await this.api.get('/pos/tables/', { params })
    return r.data?.results ?? r.data
  }
  async savePosTable(data: any, id?: number) {
    return id
      ? (await this.api.patch(`/pos/tables/${id}/`, data)).data
      : (await this.api.post('/pos/tables/', data)).data
  }

  // --- API publique : clés et webhooks ---------------------------------------
  async getApiKeys() {
    const r = await this.api.get('/platform/keys/')
    return r.data?.results ?? r.data
  }
  async createApiKey(data: any) {
    return (await this.api.post('/platform/keys/', data)).data
  }
  async revokeApiKey(id: number) { await this.api.delete(`/platform/keys/${id}/`) }
  async getApiModules() {
    return (await this.api.get('/platform/modules/')).data
  }
  async getApiEvents() {
    return (await this.api.get('/platform/events/')).data
  }
  async getWebhooks() {
    const r = await this.api.get('/platform/webhooks/')
    return r.data?.results ?? r.data
  }
  async createWebhook(data: any) {
    return (await this.api.post('/platform/webhooks/', data)).data
  }
  async deleteWebhook(id: number) { await this.api.delete(`/platform/webhooks/${id}/`) }
  async testWebhook(id: number) {
    return (await this.api.post(`/platform/webhooks/${id}/test/`, {})).data
  }
  async reactivateWebhook(id: number) {
    return (await this.api.post(`/platform/webhooks/${id}/reactivate/`, {})).data
  }
  async getWebhookDeliveries(params?: any) {
    const r = await this.api.get('/platform/deliveries/', { params })
    return r.data?.results ?? r.data
  }
  async retryWebhookDelivery(id: number) {
    return (await this.api.post(`/platform/deliveries/${id}/retry/`, {})).data
  }

  // --- Facture électronique TTN (El Fatoora) --------------------------------
  // Signature + dépôt appellent TTN en direct : délais longs, jamais les 10 s par défaut.
  async getEInvoiceConfig() {
    return (await this.api.get('/billing/einvoice/config/')).data
  }
  async updateEInvoiceConfig(data: Record<string, any>) {
    return (await this.api.patch('/billing/einvoice/config/', data)).data
  }
  async uploadEInvoiceCertificate(file: File, password: string) {
    const form = new FormData()
    form.append('file', file)
    form.append('password', password)
    return (await this.api.post('/billing/einvoice/config/certificate/', form, {
      headers: { 'Content-Type': 'multipart/form-data' }, timeout: 30000,
    })).data
  }
  async generateEInvoiceDemoCertificate() {
    return (await this.api.post('/billing/einvoice/config/certificate/', { demo: true }, { timeout: 30000 })).data
  }
  async deleteEInvoiceCertificate() {
    return (await this.api.delete('/billing/einvoice/config/certificate/')).data
  }
  async testEInvoiceConnection() {
    return (await this.api.post('/billing/einvoice/config/test-connection/', {}, { timeout: 70000 })).data
  }
  async getInvoiceEInvoice(invoiceId: number) {
    return (await this.api.get(`/billing/einvoice/invoices/${invoiceId}/`)).data
  }
  async previewInvoiceEInvoice(invoiceId: number) {
    return (await this.api.get(`/billing/einvoice/invoices/${invoiceId}/preview/`, { timeout: 30000 })).data
  }
  async submitInvoiceEInvoice(invoiceId: number, documentHash?: string) {
    return (await this.api.post(`/billing/einvoice/invoices/${invoiceId}/submit/`,
      { document_hash: documentHash }, { timeout: 120000 })).data
  }
  async refreshInvoiceEInvoice(invoiceId: number) {
    return (await this.api.post(`/billing/einvoice/invoices/${invoiceId}/refresh/`, {}, { timeout: 70000 })).data
  }
  async verifyEInvoiceDocument(invoiceId: number, documentId: number) {
    return (await this.api.get(`/billing/einvoice/invoices/${invoiceId}/documents/${documentId}/verify/`,
      { timeout: 30000 })).data
  }
  async downloadEInvoiceDocument(invoiceId: number, documentId: number) {
    return this.downloadFile(`/billing/einvoice/invoices/${invoiceId}/documents/${documentId}/`, undefined,
      `TEIF_${invoiceId}.xml`)
  }
  async completeDigigoSignature(token: string) {
    return (await this.api.post('/billing/einvoice/digigo/complete/', { token }, { timeout: 120000 })).data
  }
  async downloadSignedInvoicePdf(invoiceId: number) {
    return this.downloadFile(`/billing/einvoice/invoices/${invoiceId}/signed-pdf/`, undefined,
      `facture_${invoiceId}_signee.pdf`)
  }
  async signDocument(file: File, format: 'asic' | 'cades') {
    const form = new FormData()
    form.append('file', file)
    form.append('format', format)
    const r = await this.api.post('/billing/einvoice/documents/sign/', form, {
      headers: { 'Content-Type': 'multipart/form-data' }, responseType: 'blob', timeout: 120000,
    })
    const match = /filename="?([^"]+)"?/.exec(r.headers['content-disposition'] || '')
    const objectUrl = window.URL.createObjectURL(new Blob([r.data]))
    const a = document.createElement('a')
    a.href = objectUrl
    a.download = match ? match[1] : `${file.name}.${format === 'asic' ? 'asics' : 'p7s'}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.URL.revokeObjectURL(objectUrl)
  }
  async verifySignedDocument(file: File, signature?: File | null) {
    const form = new FormData()
    form.append('file', file)
    if (signature) form.append('signature', signature)
    return (await this.api.post('/billing/einvoice/documents/verify/', form, {
      headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000,
    })).data
  }

  // Generic CRUD methods
  async get<T = any>(url: string, config?: AxiosRequestConfig): Promise<T> {
    const response: AxiosResponse<T> = await this.api.get(url, config)
    return response.data
  }

  async post<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T> {
    const response: AxiosResponse<T> = await this.api.post(url, data, config)
    return response.data
  }

  async patch<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T> {
    const response: AxiosResponse<T> = await this.api.patch(url, data, config)
    return response.data
  }

  async put<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T> {
    const response: AxiosResponse<T> = await this.api.put(url, data, config)
    return response.data
  }

  async delete<T = any>(url: string, config?: AxiosRequestConfig): Promise<T> {
    const response: AxiosResponse<T> = await this.api.delete(url, config)
    return response.data
  }
}

export const apiService = new ApiService()
export default apiService
