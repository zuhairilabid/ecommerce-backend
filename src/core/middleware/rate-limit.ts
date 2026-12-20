import { rateLimit } from "express-rate-limit";

export const apiRateLimiter = rateLimit({
  windowMs: 15 * 60 * 1000,
  limit: 100,
  standardHeaders: true,
  legacyHeaders: false,
  skip: (req) => req.method === "OPTIONS",
  handler: (_req, res) => {
    res.status(429).json({
      success: false,
      message: "Terlalu banyak permintaan. Silakan coba lagi dalam sesaat.",
    });
  },
});