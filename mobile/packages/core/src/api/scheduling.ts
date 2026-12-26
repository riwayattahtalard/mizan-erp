import { api } from './client';

export interface Appointment {
  id: number;
  agent: number;
  agent_name?: string;
  client: number;
  client_name?: string;
  client_address?: string;
  client_identifier?: string;
  site_name?: string;
  date: string;
  start_time: string;
  end_time?: string | null;
  check_in_at?: string | null;
  check_out_at?: string | null;
  status: string;
  notes?: string;
  actual_duration_minutes?: number | null;
  products_used?: { id: number; article: number | null; article_name: string; quantity: string | number }[];
}

export const getAppointments = async (params: any): Promise<Appointment[]> => {
  const res = await api.get('/scheduling/appointments/', { params: { page_size: 500, ...params } });
  return res.data?.results ?? res.data;
};

export const scanClient = async (
  identifier: string,
  force = false,
  coords?: { latitude: number; longitude: number } | null,
) => {
  const res = await api.post('/scheduling/scan/', {
    identifier,
    force,
    ...(coords ? { latitude: coords.latitude, longitude: coords.longitude } : {}),
  });
  return res.data as {
    action?: 'check_in' | 'check_out' | 'already_done';
    conflict?: boolean;
    in_progress_client?: string;
    client_name?: string;
    duration_minutes?: number | null;
    appointment?: Appointment;
  };
};

export const finalizeAppointment = async (
  id: number,
  products: { article: number | null; article_name: string; quantity: number }[],
) => {
  const res = await api.post(`/scheduling/appointments/${id}/finalize/`, { products });
  return res.data as Appointment;
};

export interface PassageRequest {
  id: number;
  appointment: number;
  agent: number;
  agent_name?: string;
  client: number;
  client_name?: string;
  client_address?: string;
  date?: string;
  kind: 'check_in' | 'check_out';
  kind_display?: string;
  status: 'pending' | 'approved' | 'rejected';
  resolved_at?: string | null;
  created_at?: string;
}

// Demande de validation manuelle quand le QR du client n'est pas scannable.
export const createPassageRequest = async (client: number) => {
  const res = await api.post('/scheduling/passage-requests/', { client });
  return res.data as PassageRequest;
};

export const getPassageRequest = async (id: number) => {
  const res = await api.get(`/scheduling/passage-requests/${id}/`);
  return res.data as PassageRequest;
};

// Met à jour uniquement les produits/quantités d'un passage (sans clôturer).
export const updateAppointmentProducts = async (
  id: number,
  products: { article: number | null; article_name: string; quantity: number }[],
) => {
  const res = await api.post(`/scheduling/appointments/${id}/set_products/`, { products });
  return res.data as Appointment;
};

export const searchArticles = async (search: string) => {
  const res = await api.get('/articles/articles/', { params: { search: search || undefined, page_size: 30 } });
  return (res.data?.results ?? res.data) as { id: number; name: string; sale_price?: string | number }[];
};
