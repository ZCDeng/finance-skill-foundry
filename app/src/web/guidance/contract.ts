import { createContext, useContext } from 'react';
import type { PageId } from '../menu.js';

export type TargetKind = 'page' | 'issue' | 'governance' | 'collection' | 'variance' | 'source' | 'admin' | 'brief';
export type GuideTarget = {
  kind: TargetKind; page: PageId; label: string; params?: Record<string,string>; instruction?: string;
  exercise?: 'issue' | 'reconcile';
};
export type GuideStep = GuideTarget & { id: string; params: Record<string,string> };
export type GuidePlan = { title: string; steps: GuideTarget[] };
export type Guidance = {
  step?: GuideStep;
  start: (plan:GuidePlan) => void;
  reject: (id:string, reason:string) => void;
  launch?: (query?:string) => void;
};
export const GuideContext = createContext<Guidance | null>(null);
export function useGuidance() { return useContext(GuideContext); }
