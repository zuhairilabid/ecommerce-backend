export interface IJwtPayload {
    id: string;
    role: "user" | "admin";
    nama: string;
    email: string;
}
