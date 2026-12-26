// Supervision des équipes : agents de la société et avancement de leur journée.
//
// Le planning lui-même vient de @mizan/core (partagé avec l'app Agent) ; ce
// module n'ajoute que ce qui est propre à la Direction : la liste des agents
// et le regroupement des passages par agent.
import { api, Appointment, getAppointments } from '@mizan/core';

export interface Agent {
  id: number;
  name: string;
  email: string;
  phone?: string | null;
  region?: string | null;
  city?: string | null;
  avatar?: string | null;
}

export interface AgentDay {
  agent: Agent;
  appointments: Appointment[];
  done: number;
  total: number;
  /** Passage commencé et non terminé : l'agent est actuellement sur site. */
  onSite: Appointment | null;
}

export const getAgents = async (): Promise<Agent[]> => {
  const res = await api.get('/scheduling/agents/');
  return res.data;
};

/**
 * Journée de chaque agent pour une date donnée.
 *
 * Deux appels seulement (agents + passages du jour), puis regroupement local :
 * interroger le planning agent par agent ferait N requêtes sur un Pi.
 */
export const getAgentDays = async (date: string): Promise<AgentDay[]> => {
  const [agents, appointments] = await Promise.all([
    getAgents(),
    getAppointments({ date }),
  ]);

  const byAgent = new Map<number, Appointment[]>();
  for (const appointment of appointments) {
    const list = byAgent.get(appointment.agent) ?? [];
    list.push(appointment);
    byAgent.set(appointment.agent, list);
  }

  return agents.map((agent) => {
    const list = (byAgent.get(agent.id) ?? []).sort(
      (a, b) => (a.start_time || '').localeCompare(b.start_time || ''),
    );
    return {
      agent,
      appointments: list,
      done: list.filter((a) => a.status === 'done').length,
      total: list.length,
      onSite: list.find((a) => !!a.check_in_at && !a.check_out_at) ?? null,
    };
  });
};
