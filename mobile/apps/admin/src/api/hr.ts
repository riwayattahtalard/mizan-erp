// RH côté responsable : demandes de congé à trancher et présence de l'équipe.
//
// Ne monte pas dans @mizan/core : l'app Terrain n'approuve rien et ne voit
// personne d'autre que son propre titulaire. Le libre-service `/hr/me/…`, lui,
// est partagé et vit dans le socle.
import { api } from '@mizan/core';

export interface PendingLeave {
  id: number;
  employee: number;
  employee_name: string;
  leave_type_name: string;
  leave_type_code: string;
  /** Le serveur refusera l'approbation sans pièce jointe pour ces types. */
  leave_type_requires_certificate: boolean;
  start_date: string;
  end_date: string;
  days_count: string;
  half_day_start: boolean;
  half_day_end: boolean;
  status: string;
  reason?: string;
  certificate?: string | null;
  created_at: string;
}

/** Un salarié et son état de la journée, pointé ou non. */
export interface TeamMemberDay {
  employee_id: number;
  full_name: string;
  job_title: string;
  /** present | absent | leave | holiday | rest | not_punched */
  state: string;
  day_status: string | null;
  first_in: string | null;
  last_out: string | null;
  worked_hours: string;
  late_minutes: number;
}

export interface TeamAttendance {
  date: string;
  counts: { present: number; absent: number; leave: number; not_punched: number };
  employees: TeamMemberDay[];
}

/** Demandes en attente, la plus proche en premier : c'est celle qui presse. */
export const getPendingLeaves = async (): Promise<PendingLeave[]> => {
  const res = await api.get('/hr/leave-requests/', {
    params: { status: 'pending', ordering: 'start_date' },
  });
  return res.data?.results ?? res.data;
};

/**
 * Approuve ou refuse une demande.
 *
 * Le serveur oppose un 409 quand un circuit de validation est en cours : la
 * décision se prend alors dans la file de validation, pas ici. Le message est
 * remonté tel quel plutôt que réécrit — l'application n'a pas à deviner l'état
 * du circuit.
 */
export const decideLeave = async (
  id: number, decision: 'approve' | 'reject', note = '',
): Promise<PendingLeave> => {
  const res = await api.post(`/hr/leave-requests/${id}/${decision}/`, { note });
  return res.data;
};

export const getTeamAttendance = async (date?: string): Promise<TeamAttendance> => {
  const res = await api.get('/hr/attendance/team/', { params: date ? { date } : {} });
  return res.data;
};
