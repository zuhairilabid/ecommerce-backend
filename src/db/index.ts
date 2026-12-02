/*import { drizzle } from "drizzle-orm/postgres-js";
import postgres from "postgres";
import { config } from "../config/index.js";
import {
user
} from "./schema/index.js";


const schema = {
  user,
} as const;

const sql = postgres(config.DB_URL || "", { max: 1 });
const db = drizzle(sql, { schema, logger: false });

export default db;*/

/*import { config } from 'dotenv';
import { drizzle } from 'drizzle-orm/postgres-js';
import postgres from 'postgres';

config({ path: '.env' }); // or .env.local

const client = postgres(process.env.DATABASE_URL!);
export const db = drizzle({ client });*/

/*------------------------------------------------------*/
import { drizzle } from "drizzle-orm/postgres-js";
import postgres from "postgres";

import * as schema from "./schema";

import { config } from 'dotenv';
config({ path: '.env' }); // or .env.local

const databaseUrl = process.env.DATABASE_URL;
if (!databaseUrl) {
  throw new Error("DATABASE_URL is not set");
}

export const sqlClient = postgres(databaseUrl, {
  prepare: false,
  max: process.env.NODE_ENV === "production" ? 10 : 1,
  idle_timeout: 20,
  connect_timeout: 15,
  ssl: process.env.DATABASE_SSL ? "require" : false,
});

export const db = drizzle(sqlClient, { schema });