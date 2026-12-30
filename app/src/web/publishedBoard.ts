import { createContext } from 'react';
import type { AnalysisRun } from '../bridge.js';
import type { Dashboard, DashboardCard } from '../views/analysis/dashboardModel.js';

export interface ProjectedCard { run: AnalysisRun; card: DashboardCard }
export const PeriodCards = createContext<{ periodId: string; items: ProjectedCard[] }>({periodId:'',items:[]});

// Only the read model includes approved topic selections. Board edits always
// start with the monthly cards, so a reorder can never delete a publication.
export function withTopicCards(board: Dashboard | null, periodId: string, items: ProjectedCard[]): Dashboard | null {
  if (!items.length) return board;
  const base = board ?? {id: periodId, parent_id: null, created_at: items[0].run.created_at, cards: []};
  return {...base,cards:[...base.cards,...items.map(p=>p.card)]};
}
