import dotenv from "dotenv";
dotenv.config();

export const config = {
	DATABASE_URL: process.env.DATABASE_URL,
	PORT: Number(process.env.PORT) || 8000
};
