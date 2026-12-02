import { eq } from "drizzle-orm";
import type { NextFunction, Request, Response } from "express";

import { db } from "../db/index.js";
import { users } from "../db/schema.js";
import { HttpError } from "../lib/http-error.js";
import { verifyAuthToken } from "../lib/jwt.js";

export async function requireAuth(req: Request, _res: Response, next: NextFunction) {
  try {
    const header = req.headers.authorization;

    if (!header?.startsWith("Bearer ")) {
      throw new HttpError(401, "Token autentikasi tidak ditemukan.");
    }

    const token = header.slice("Bearer ".length).trim();

    if (!token) {
      throw new HttpError(401, "Token autentikasi tidak ditemukan.");
    }

    let payload;

    try {
      payload = verifyAuthToken(token);
    } catch {
      throw new HttpError(401, "Token autentikasi tidak valid atau sudah kedaluwarsa.");
    }

    const [user] = await db.select().from(users).where(eq(users.id, payload.sub)).limit(1);

    if (!user) {
      throw new HttpError(401, "Akun tidak ditemukan.");
    }

    req.user = {
      id: user.id,
      nama: user.nama,
      email: user.email,
      role: user.role,
    };

    next();
  } catch (error) {
    next(error);
  }
}

export function requireAdmin(req: Request, _res: Response, next: NextFunction) {
  if (!req.user) {
    next(new HttpError(401, "Autentikasi diperlukan."));
    return;
  }

  if (req.user.role !== "admin") {
    next(new HttpError(403, "Akses ditolak: akun tidak memiliki hak akses admin."));
    return;
  }

  next();
}
