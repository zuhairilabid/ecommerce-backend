import { and, eq, ne } from "drizzle-orm";
import type { Request, Response } from "express";

import { db } from "../db";
import { users } from "../db/schema";
import { HttpError } from "../lib/http-error";
import { hashPassword, verifyPassword } from "../lib/password";
import type {
  ChangeAdminPasswordInput,
  UpdatePasswordInput,
  UpdateProfileInput,
} from "../validators/schemas.js";
import { toPublicUser } from "./auth.controller";

export async function updateProfile(req: Request, res: Response) {
  const { nama, email } = req.body as UpdateProfileInput;
  const userId = req.user!.id;
  const cleanEmail = email.trim().toLowerCase();

  const [emailOwner] = await db
    .select({ id: users.id })
    .from(users)
    .where(and(eq(users.email, cleanEmail), ne(users.id, userId)))
    .limit(1);

  if (emailOwner) {
    throw new HttpError(409, "Email sudah digunakan akun lain.");
  }

  const [updated] = await db
    .update(users)
    .set({
      nama: nama.trim(),
      email: cleanEmail,
      updatedAt: new Date(),
    })
    .where(eq(users.id, userId))
    .returning();

  if (!updated) {
    throw new HttpError(404, "Pengguna tidak ditemukan.");
  }

  res.json({
    success: true,
    message: "Profil berhasil diperbarui.",
    data: await toPublicUser(updated),
  });
}

export async function updatePassword(req: Request, res: Response) {
  const { password, currentPassword } = req.body as UpdatePasswordInput;
  const userId = req.user!.id;

  const [user] = await db.select().from(users).where(eq(users.id, userId)).limit(1);

  if (!user) {
    throw new HttpError(404, "Pengguna tidak ditemukan.");
  }

  // The mock profile page only asks for the new password. If the client does
  // send the current password we verify it for an extra layer of safety.
  if (currentPassword && !(await verifyPassword(currentPassword, user.passwordHash))) {
    throw new HttpError(400, "Kata sandi saat ini salah.");
  }

  const passwordHash = await hashPassword(password);

  await db
    .update(users)
    .set({ passwordHash, updatedAt: new Date() })
    .where(eq(users.id, userId));

  res.json({ success: true, message: "Kata sandi berhasil diperbarui." });
}

export async function changeAdminPassword(req: Request, res: Response) {
  const { currentPassword, newPassword } = req.body as ChangeAdminPasswordInput;
  const userId = req.user!.id;

  const [user] = await db.select().from(users).where(eq(users.id, userId)).limit(1);

  if (!user) {
    throw new HttpError(404, "Pengguna tidak ditemukan.");
  }

  if (user.role !== "admin") {
    throw new HttpError(403, "Hanya admin yang dapat mengubah password di sini.");
  }

  if (!(await verifyPassword(currentPassword, user.passwordHash))) {
    throw new HttpError(400, "Password saat ini salah.");
  }

  const passwordHash = await hashPassword(newPassword);

  await db
    .update(users)
    .set({ passwordHash, updatedAt: new Date() })
    .where(eq(users.id, userId));

  res.json({ success: true, message: "Password berhasil diperbarui." });
}
