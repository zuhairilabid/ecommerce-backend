import type { NextFunction, Request, Response } from "express";
import { ZodError } from "zod";
import dotenv from "dotenv";
dotenv.config();
import { HttpError } from "../lib/http-error.js";
import { env } from "process";

interface PostgresErrorLike {
  code?: string;
  constraint?: string;
}

export function notFoundHandler(req: Request, res: Response) {
  res.status(404).json({
    success: false,
    message: `Endpoint ${req.method} ${req.originalUrl} tidak ditemukan.`,
  });
}

export function errorHandler(
  error: unknown,
  _req: Request,
  res: Response,
  next: NextFunction,
) {
  if (res.headersSent) {
    next(error);
    return;
  }

  if (error instanceof HttpError) {
    res.status(error.status).json({
      success: false,
      message: error.message,
      ...(error.details ? { errors: error.details } : {}),
    });
    return;
  }

  if (error instanceof ZodError) {
    res.status(422).json({
      success: false,
      message: "Data tidak valid.",
      errors: error.issues.map((issue) => ({
        path: issue.path.join("."),
        message: issue.message,
      })),
    });
    return;
  }

  const pgError = error as PostgresErrorLike;

  if (pgError.code === "23505") {
    res.status(409).json({
      success: false,
      message: "Data sudah ada. Silakan gunakan nilai lain.",
    });
    return;
  }

  if (pgError.code === "23503") {
    res.status(409).json({
      success: false,
      message: "Data masih digunakan oleh data lain dan tidak dapat dihapus.",
    });
    return;
  }

  console.error("[unhandled-error]", error);

  res.status(500).json({
    success: false,
    message:
      env.NODE_ENV === "production"
        ? "Terjadi kesalahan pada server."
        : error instanceof Error
          ? error.message
          : "Terjadi kesalahan pada server.",
  });
}
