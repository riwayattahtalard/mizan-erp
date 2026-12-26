// Clés de fonctionnalités vendues, côté client.
//
// Le contenu de l'abonnement (qui a droit à quoi) vient toujours du serveur —
// ce fichier ne contient que des constantes d'affichage et des noms de clés,
// pour éviter les chaînes magiques dans les composants. Il doit rester aligné
// avec apps/companies/features.py.
//
// Voir OFFRE_ET_ABONNEMENTS.md pour la grille commerciale.

export const PLAN_LABELS: Record<string, string> = {
  free: 'Mizangestion Essentiel',
  starter: 'Mizangestion Pro',
  professional: 'Mizangestion Business',
  enterprise: 'Mizangestion Entreprise',
}

export const PLAN_ORDER = ['free', 'starter', 'professional', 'enterprise'] as const

export const FEATURES = {
  billing: {
    core: 'billing.core',
    legal: 'billing.legal',
    templates: 'billing.templates',
    deliveryNotes: 'billing.delivery_notes',
    recurring: 'billing.recurring',
    reminders: 'billing.reminders',
    remindersWhatsapp: 'billing.reminders_whatsapp',
    portal: 'billing.portal',
    onlinePayment: 'billing.online_payment',
    esign: 'billing.esign',
    tracking: 'billing.tracking',
    multicurrency: 'billing.multicurrency',
    multilangPdf: 'billing.multilang_pdf',
    teif: 'billing.teif',
  },
  crm: {
    contacts: 'crm.contacts',
    sites: 'crm.sites',
    pipeline: 'crm.pipeline',
    leadforms: 'crm.leadforms',
    campaigns: 'crm.campaigns',
    ocr: 'crm.ocr',
  },
  field: {
    planning: 'field.planning',
    passages: 'field.passages',
    billing: 'field.billing',
    reports: 'field.reports',
    maps: 'field.maps',
    routing: 'field.routing',
  },
  projects: {
    core: 'projects.core',
    tasks: 'projects.tasks',
    time: 'projects.time',
    profitability: 'projects.profitability',
    expenses: 'projects.expenses',
  },
  hr: {
    employees: 'hr.employees',
    attendance: 'hr.attendance',
    leave: 'hr.leave',
    payroll: 'hr.payroll',
    declarations: 'hr.declarations',
  },
  accounting: {
    books: 'accounting.books',
    core: 'accounting.core',
    reports: 'accounting.reports',
    bank: 'accounting.bank',
    tejRs: 'accounting.tej_rs',
  },
  fiscal: {
    deadlines: 'fiscal.deadlines',
    estimates: 'fiscal.estimates',
  },
  stock: {
    core: 'stock.core',
    alerts: 'stock.alerts',
  },
  purchasing: {
    core: 'purchasing.core',
  },
  messaging: {
    chat: 'messaging.chat',
    push: 'messaging.push',
    calls: 'messaging.calls',
  },
  ai: {
    assistant: 'ai.assistant',
    briefing: 'ai.briefing',
    anomalies: 'ai.anomalies',
    verification: 'ai.verification',
    categorization: 'ai.categorization',
    actions: 'ai.actions',
  },
  platform: {
    multiCompany: 'platform.multi_company',
    permissions: 'platform.permissions',
    import: 'platform.import',
    export: 'platform.export',
    api: 'platform.api',
    audit: 'platform.audit',
    branding: 'platform.branding',
  },
} as const

// Quotas exposés par l'API, pour éviter les chaînes magiques.
export const QUOTAS = {
  users: 'users',
  storageMb: 'storage_mb',
  salesDocumentsPerMonth: 'sales_documents_per_month',
  sitesPerContact: 'sites_per_contact',
  apiRequestsPerDay: 'api_requests_per_day',
  aiRequestsPerMonth: 'ai_requests_per_month',
} as const
