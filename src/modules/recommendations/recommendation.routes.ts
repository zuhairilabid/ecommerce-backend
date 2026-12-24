import { Router } from "express";

import { asyncHandler } from "../../core/http/async-handler";
import { validate } from "../../core/middleware/validate";
import * as recommendationController from "./recommendation.controller";
import {
  homeRecommendQuerySchema,
  sessionEventBodySchema,
  sessionEventParamSchema,
  sessionParamSchema,
  sessionRecommendBodySchema,
  sessionRemoveQuerySchema,
  similarBookParamSchema,
  similarBooksQuerySchema,
} from "./recommendation.schema";

export const recommendationRouter = Router();

recommendationRouter.get(
  "/books/:id/similar",
  validate({ params: similarBookParamSchema, query: similarBooksQuerySchema }),
  asyncHandler(recommendationController.getSimilarBooks),
);

recommendationRouter.get(
  "/recommendations/home",
  validate({ query: homeRecommendQuerySchema }),
  asyncHandler(recommendationController.getHomeRecommendations),
);

recommendationRouter.get(
  "/recommendations/session/:sessionId",
  validate({ params: sessionParamSchema }),
  asyncHandler(recommendationController.getSession),
);

recommendationRouter.post(
  "/recommendations/session/:sessionId/events",
  validate({ params: sessionParamSchema, body: sessionEventBodySchema }),
  asyncHandler(recommendationController.addSessionEvent),
);

recommendationRouter.delete(
  "/recommendations/session/:sessionId/events/:eventId",
  validate({ params: sessionEventParamSchema }),
  asyncHandler(recommendationController.removeSessionEvent),
);

recommendationRouter.delete(
  "/recommendations/session/:sessionId/events",
  validate({ params: sessionParamSchema, query: sessionRemoveQuerySchema }),
  asyncHandler(recommendationController.removeSessionBookEvents),
);

recommendationRouter.delete(
  "/recommendations/session/:sessionId",
  validate({ params: sessionParamSchema }),
  asyncHandler(recommendationController.clearSession),
);

recommendationRouter.post(
  "/recommendations/session/:sessionId/recommend",
  validate({ params: sessionParamSchema, body: sessionRecommendBodySchema }),
  asyncHandler(recommendationController.recommendSession),
);
