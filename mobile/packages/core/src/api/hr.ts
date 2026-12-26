import { api } from './client';

/**
 * Libre-service RH : pointage, congés, bulletins.
 *
 * Tous ces appels passent par `/hr/me/…` : le serveur résout l'employé depuis
 * le compte connecté. Aucun identifiant d'employé ne transite depuis le
 * téléphone — un salarié ne peut donc pas pointer ni consulter à la place d'un
 * autre, même en modifiant l'application.
 */

export interface Punch {
  id: number;
  punched_at: string;
  direction: 'in' | 'out';
  latitude?: string | null;
  longitude?: string | null;
  accuracy_m?: number | null;
  has_location: boolean;
}

export interface AttendanceDay {
  id: number;
  date: string;
  status: string;
  first_in: string | null;
  last_out: string | null;
  worked_hours: string;
  late_minutes: number;
  overtime_minutes: number;
  is_paid: boolean;
}

export interface PunchState {
  date: string;
  punches: Punch[];
  next_direction: 'in' | 'out';
  day: AttendanceDay | null;
}

export interface LeaveBalance {
  id: number;
  leave_type: number;
  leave_type_name: string;
  year: number;
  acquired_days: string;
  taken_days: string;
  remaining_days: string;
}

export interface LeaveRequest {
  id: number;
  leave_type: number;
  leave_type_name: string;
  leave_type_code: string;
  start_date: string;
  end_date: string;
  days_count: string;
  half_day_start?: boolean;
  half_day_end?: boolean;
  status: string;
  reason?: string;
  decision_note?: string;
}

/** Décompte renvoyé par le serveur avant l'envoi d'une demande. */
export interface LeavePreview {
  days_count: string;
  remaining_days: string | null;
  requires_certificate: boolean;
  /** Motif de refus anticipé, vide si la demande passera. */
  blocking_reason: string;
}

/** Journées pointées sur une période, avec leurs totaux. */
export interface AttendanceHistory {
  period: { start: string; end: string };
  days: AttendanceDay[];
  total_worked_hours: number;
  total_overtime_hours: number;
  total_late_minutes: number;
  worked_days: number;
}

export interface PayslipSummary {
  id: number;
  period_label: string;
  gross_salary: string;
  net_salary: string;
  paid_days: string;
  is_locked: boolean;
}

export interface MyProfile {
  employee: {
    id: number;
    matricule: string;
    full_name: string;
    job_title?: string;
    hire_date: string;
    cnss_number?: string;
  };
  balances: LeaveBalance[];
  recent_payslips: PayslipSummary[];
}

/** État du pointage du jour : a-t-il pointé, et que doit-il faire ensuite ? */
export const getPunchState = async (): Promise<PunchState> => {
  const res = await api.get('/hr/me/punch/');
  return res.data;
};

/**
 * Pointe l'entrée ou la sortie.
 *
 * Le sens n'est pas envoyé : le serveur le déduit du dernier pointage du jour.
 * Le laisser choisir produirait des séquences incohérentes dès la première
 * erreur de manipulation.
 */
export const punch = async (coords?: {
  latitude: number;
  longitude: number;
  accuracy_m?: number;
}, device?: string): Promise<{ punch: Punch; day: AttendanceDay }> => {
  const res = await api.post('/hr/me/punch/', { ...(coords || {}), device });
  return res.data;
};

export const getMyProfile = async (): Promise<MyProfile> => {
  const res = await api.get('/hr/me/');
  return res.data;
};

export const getMyLeaves = async (): Promise<LeaveRequest[]> => {
  const res = await api.get('/hr/me/leave/');
  return res.data;
};

/** Fichier local choisi sur le téléphone (photo ou document). */
export interface LocalFile {
  uri: string;
  name: string;
  type: string;
}

/**
 * Dépose une demande de congé, avec son justificatif s'il y en a un.
 *
 * Le passage en multipart n'a lieu QUE s'il y a un fichier : sans cela les
 * booléens partiraient en texte, et « false » redeviendrait vrai côté serveur.
 * Le serveur sait désormais les relire, mais on lui évite le problème.
 */
export const requestLeave = async (payload: {
  leave_type: number;
  start_date: string;
  end_date: string;
  half_day_start?: boolean;
  half_day_end?: boolean;
  reason?: string;
  certificate?: LocalFile | null;
}): Promise<LeaveRequest> => {
  const { certificate, ...champs } = payload;
  if (!certificate) {
    const res = await api.post('/hr/me/leave/', champs);
    return res.data;
  }

  const form = new FormData();
  form.append('leave_type', String(champs.leave_type));
  form.append('start_date', champs.start_date);
  form.append('end_date', champs.end_date);
  form.append('half_day_start', champs.half_day_start ? 'true' : 'false');
  form.append('half_day_end', champs.half_day_end ? 'true' : 'false');
  form.append('reason', champs.reason || '');
  // RN FormData accepte {uri, name, type} pour un fichier local.
  form.append('certificate', certificate as any);

  const res = await api.post('/hr/me/leave/', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return res.data;
};

/**
 * Décompte une demande avant de l'envoyer : jours retenus, solde restant, et
 * motif de refus s'il y en a un.
 *
 * Le calcul reste au serveur — le téléphone ne connaît ni les jours de repos
 * du régime de travail ni les jours fériés de la société, et afficherait donc
 * un nombre de jours faux.
 */
export const previewLeave = async (params: {
  leave_type: number;
  start_date: string;
  end_date: string;
  half_day_start?: boolean;
  half_day_end?: boolean;
}): Promise<LeavePreview> => {
  const res = await api.get('/hr/me/leave/preview/', {
    params: {
      ...params,
      half_day_start: params.half_day_start ? 'true' : 'false',
      half_day_end: params.half_day_end ? 'true' : 'false',
    },
  });
  return res.data;
};

/** Retire une demande. Le serveur refuse un congé déjà commencé. */
export const cancelMyLeave = async (id: number): Promise<LeaveRequest> => {
  const res = await api.post(`/hr/me/leave/${id}/cancel/`, {});
  return res.data;
};

/** Journées pointées du salarié connecté (30 derniers jours par défaut). */
export const getMyAttendance = async (params?: {
  start_date?: string;
  end_date?: string;
}): Promise<AttendanceHistory> => {
  const res = await api.get('/hr/me/attendance/', { params });
  return res.data;
};

export const getLeaveTypes = async (): Promise<
  { id: number; code: string; name: string; requires_certificate: boolean }[]
> => {
  // Route « me » : le référentiel /hr/leave-types/ relève de la section RH,
  // qu'un ouvrier n'a pas — son formulaire de congé restait sans type.
  const res = await api.get('/hr/me/leave-types/');
  return res.data?.results ?? res.data;
};
