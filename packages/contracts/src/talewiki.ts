import type { components } from '../generated/api.ts';

type Models = components['schemas'];
export type TalewikiEntityType = Models['TalewikiEntityType'];
export type TalewikiFreshness = Models['TalewikiFreshness'];
export type TalewikiReach = Models['TalewikiReach'];
export type TalewikiEntityRef = Models['TalewikiEntityRef'];
export type TalewikiSearchResult = Models['TalewikiSearchResult'];
export type TalewikiSearchData = Models['TalewikiSearchData'];
export type TalewikiSimulatorGuidance = Models['TalewikiSimulatorGuidance'];
export type TalewikiDocumentBlock = Models['TalewikiDocumentBlock'];
export type TalewikiDocumentSection = Models['TalewikiDocumentSection'];
export type TalewikiDocument = Models['TalewikiDocument'];
export type TalewikiSource = Models['TalewikiSource'];
export type TalewikiViewData = Models['TalewikiViewData'];
export type TalewikiAskRequest = Models['TalewikiAskRequest'];
export type TalewikiAskEvent = Models['TalewikiAskEvent'];
export type TalewikiMissingInput = Models['TalewikiMissingInput'];
export type TalewikiUsageData = Models['TalewikiUsageData'];
export type TalewikiFeedbackRequest = Models['TalewikiFeedbackRequest'];

export const talewikiEntityTypes: readonly TalewikiEntityType[] = [
  'item', 'monster', 'npc', 'place', 'content',
  'system', 'skill', 'quest', 'recipe', 'character',
];

/** Public search route (no auth). */
export function talewikiSearchRoute(query: string, type?: TalewikiEntityType, limit?: number): string {
  const params = new URLSearchParams({ q: query });
  if (type) params.set('type', type);
  if (limit !== undefined) params.set('limit', String(limit));
  return `/v1/talewiki/search?${params}`;
}

/** Public knowledge-view route (no auth). */
export function talewikiViewRoute(type: TalewikiEntityType, slug: string): string {
  return `/v1/talewiki/views/${encodeURIComponent(type)}/${encodeURIComponent(slug)}`;
}

/** Authenticated routes; callers attach the Firebase ID token as a bearer token. */
export const talewikiAskRoute = '/v1/talewiki/ask';
export const talewikiUsageRoute = '/v1/talewiki/me/usage';
export const talewikiFeedbackRoute = '/v1/talewiki/feedback';
