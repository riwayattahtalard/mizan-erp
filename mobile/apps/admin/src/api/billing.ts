// Endpoints de facturation utilisés par l'app Direction.
//
// Ils vivent ici et non dans @mizan/core : l'app Agent n'a aucun accès à la
// facturation. Le jour où elle en aurait besoin, ce module remontera dans core.
import { api } from '@mizan/core';

export interface MobileDashboard {
  currency: string;
  period: { month_start: string; today: string };
  revenue_month: string;
  revenue_prev_month: string;
  /** Évolution en % vs mois précédent ; null si le mois précédent est vide. */
  revenue_growth: number | null;
  collected_month: string;
  outstanding_amount: string;
  outstanding_count: number;
  to_validate_count: number;
}

export interface Invoice {
  id: number;
  invoice_number: string;
  contact_name?: string;
  invoice_date: string;
  due_date: string | null;
  status: string;
  total_amount: string;
  remaining_amount: string;
  is_locked?: boolean;
}

export const getDashboard = async (): Promise<MobileDashboard> => {
  const res = await api.get('/billing/mobile-dashboard/');
  return res.data;
};

export const getInvoices = async (params: Record<string, any> = {}): Promise<Invoice[]> => {
  const res = await api.get('/billing/invoices/', { params: { page_size: 50, ...params } });
  return res.data?.results ?? res.data;
};

/**
 * Validation d'une facture (brouillon -> ouverte) : lui attribue son numéro
 * légal et la verrouille. IRRÉVERSIBLE — l'écran doit demander confirmation
 * avant d'appeler ceci. N'envoie aucun email (action séparée côté web).
 */
export const validateInvoice = async (
  id: number,
): Promise<{ message: string; invoice_number: string }> => {
  const res = await api.post(`/billing/invoices/${id}/validate/`);
  return res.data;
};

/** URL du PDF de la facture (à ouvrir/partager, jamais à parser). */
export const invoicePdfUrl = (id: number) => `/billing/invoices/${id}/pdf/`;

const STATUS_LABELS: Record<string, string> = {
  draft: 'Brouillon',
  open: 'À payer',
  sent: 'Envoyée',
  paid: 'Payée',
  partially_paid: 'Partiellement payée',
  overdue: 'En retard',
  cancelled: 'Annulée',
};

export const invoiceStatusLabel = (status: string) => STATUS_LABELS[status] ?? status;
