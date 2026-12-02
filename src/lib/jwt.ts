import jwt, { type SignOptions } from "jsonwebtoken";

import type { UserRole } from "../constants";
import { config } from 'dotenv';
config({ path: '.env' }); // or .env.local

export interface AuthTokenPayload {
  sub: string;
  email: string;
  role: UserRole;
}

function getJwtSecret(): string {
  const secret = process.env.JWT_SECRET;
  if (!secret) throw new Error("JWT_SECRET is not set");
  return secret;
}

const JWT_EXPIRES_IN = process.env.JWT_EXPIRES_IN;
if (!JWT_EXPIRES_IN) {
  throw new Error("JWT_EXPIRES_IN is not set");
}

export function signAuthToken(payload: AuthTokenPayload): string {
  return jwt.sign(payload, getJwtSecret(), {
    expiresIn: JWT_EXPIRES_IN as SignOptions["expiresIn"],
  });
}

export function verifyAuthToken(token: string): AuthTokenPayload {
  const decoded = jwt.verify(token, getJwtSecret());

  if (typeof decoded === "string" || !decoded.sub) {
    throw new Error("Token tidak valid.");
  }

  return {
    sub: String(decoded.sub),
    email: String(decoded.email ?? ""),
    role: decoded.role as UserRole,
  };
}
