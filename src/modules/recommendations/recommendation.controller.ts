/**
 * HTTP handlers for semantic search, similar books, and session recommendations.
 * The implementation lives in `recommendation.service.ts`; this module keeps the
 * controller boundary consistent with the other LPPM modules.
 */
export {
  addSessionEvent,
  clearSession,
  getHomeRecommendations,
  getSession,
  getSimilarBooks,
  recommendSession,
  removeSessionBookEvents,
  removeSessionEvent,
  searchBooks,
  syncCatalogueAdmin,
} from "./recommendation.service";
