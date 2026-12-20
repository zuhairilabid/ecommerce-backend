import { z } from "zod";

import { idParamSchema } from "../../core/http/validation";

const sessionIdSchema = z
  .string()
  .trim()
  .regex(/^[A-Za-z0-9_-]{6,64}$/, "sessionId harus 6-64 karakter: huruf, angka, '-' atau '_'.");

export const sessionParamSchema = z.object({ sessionId: sessionIdSchema });

export const sessionEventParamSchema = z.object({
  sessionId: sessionIdSchema,
  eventId: z.string().trim().min(1).max(64),
});

export const similarBooksQuerySchema = z.object({
  limit: z.coerce.number().int().min(1).max(20).default(6),
});

export const sessionEventBodySchema = z
  .object({
    type: z.enum(["search", "view", "cart", "like", "dislike"]),
    bookId: z.string().uuid("ID buku tidak valid.").optional(),
    query: z.string().trim().max(300).optional(),
  })
  .superRefine((value, ctx) => {
    if (value.type === "search") {
      if (!value.query || value.query.length === 0) {
        ctx.addIssue({
          code: "custom",
          path: ["query"],
          message: "Event pencarian membutuhkan query yang tidak kosong.",
        });
      }
      return;
    }
    if (!value.bookId) {
      ctx.addIssue({
        code: "custom",
        path: ["bookId"],
        message: `Event ${value.type} membutuhkan bookId.`,
      });
    }
  });

export const sessionRemoveQuerySchema = z.object({
  book_id: z.string().uuid("ID buku tidak valid."),
  type: z.enum(["search", "view", "cart", "like", "dislike"]).optional(),
});

export const sessionRecommendBodySchema = z.object({
  limit: z.coerce.number().int().min(1).max(20).default(8),
  genre: z.string().trim().max(120).optional(),
  diversify: z.boolean().default(true),
});

export const homeRecommendQuerySchema = z.object({
  sessionId: sessionIdSchema.optional(),
  limit: z.coerce.number().int().min(1).max(20).default(8),
});

export const similarBookParamSchema = idParamSchema;

export type SessionEventInput = z.infer<typeof sessionEventBodySchema>;
export type SessionRecommendInput = z.infer<typeof sessionRecommendBodySchema>;
