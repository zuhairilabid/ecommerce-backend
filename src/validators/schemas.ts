import { z } from "zod";

import {
  ORDER_STATUS_VALUES,
  PAYMENT_METHOD_VALUES,
  PRODUCT_STATUS_VALUES,
  SUBMISSION_STATUS_VALUES,
} from "../constants";

/* -------------------------------------------------------------------------- */
/* Shared                                                                     */
/* -------------------------------------------------------------------------- */

export const idParamSchema = z.object({
  id: z.string().trim().min(1, "ID wajib diisi."),
});

export const bookIdParamSchema = z.object({
  bookId: z.string().uuid("ID buku tidak valid."),
});

export const paginationQuerySchema = z.object({
  page: z.coerce.number().int().min(1).default(1),
  limit: z.coerce.number().int().min(1).max(100).default(10),
});

export const dateRangeSchema = z.object({
  startDate: z.string().trim().min(1).optional(),
  endDate: z.string().trim().min(1).optional(),
});

const optionalDateString = z
  .string()
  .trim()
  .refine((value) => !Number.isNaN(new Date(value).getTime()), "Format tanggal tidak valid.")
  .optional();

/* -------------------------------------------------------------------------- */
/* Auth                                                                       */
/* -------------------------------------------------------------------------- */

export const registerSchema = z.object({
  nama: z.string().trim().min(3, "Nama minimal 3 karakter.").max(160),
  email: z.string().trim().email("Format email tidak valid.").max(255),
  password: z.string().min(6, "Kata sandi minimal 6 karakter.").max(128),
});

export const loginSchema = z.object({
  email: z.string().trim().email("Format email tidak valid."),
  password: z.string().min(1, "Kata sandi wajib diisi."),
});

export const forgotPasswordSchema = z.object({
  email: z.string().trim().email("Format email tidak valid."),
});

export const verifyOtpSchema = z.object({
  email: z.string().trim().email("Format email tidak valid."),
  otp: z.string().trim().regex(/^[0-9]{6}$/, "OTP harus 6 digit."),
});

export const resetPasswordSchema = z.object({
  email: z.string().trim().email("Format email tidak valid."),
  password: z.string().min(6, "Kata sandi minimal 6 karakter.").max(128),
});

export const updateProfileSchema = z.object({
  nama: z.string().trim().min(3, "Nama minimal 3 karakter.").max(160),
  email: z.string().trim().email("Format email tidak valid.").max(255),
});

export const updatePasswordSchema = z.object({
  password: z.string().min(6, "Kata sandi minimal 6 karakter.").max(128),
  currentPassword: z.string().min(1).optional(),
});

export const changeAdminPasswordSchema = z.object({
  currentPassword: z.string().min(1, "Password saat ini wajib diisi."),
  newPassword: z
    .string()
    .min(8, "Kata sandi baru minimal 8 karakter.")
    .max(128)
    .regex(/[a-z]/, "Kata sandi harus memuat huruf kecil.")
    .regex(/[A-Z]/, "Kata sandi harus memuat huruf besar.")
    .regex(/[0-9]/, "Kata sandi harus memuat angka."),
});

/* -------------------------------------------------------------------------- */
/* Addresses                                                                  */
/* -------------------------------------------------------------------------- */

export const addressPayloadSchema = z.object({
  namaPenerima: z.string().trim().min(3, "Nama penerima minimal 3 karakter.").max(160),
  telepon: z
    .string()
    .trim()
    .regex(/^[0-9]{10,20}$/, "Nomor telepon harus 10-20 digit angka."),
  alamatLengkap: z.string().trim().min(10, "Alamat lengkap minimal 10 karakter.").max(500),
  provinsi: z.string().trim().min(2, "Provinsi wajib diisi.").max(100),
  kota: z.string().trim().min(2, "Kota wajib diisi.").max(100),
  kodePos: z.string().trim().regex(/^[0-9]{5}$/, "Kode pos harus 5 digit angka."),
});

export const updateAddressSchema = addressPayloadSchema.partial();

/* -------------------------------------------------------------------------- */
/* Catalog                                                                    */
/* -------------------------------------------------------------------------- */

const bookListQueryBase = paginationQuerySchema.extend({
  q: z.string().trim().optional(),
  kategori: z.string().trim().optional(),
  status: z.enum(PRODUCT_STATUS_VALUES).optional(),
  sort: z
    .enum(["terbaru", "termurah", "termahal", "judul", "newest", "price_asc", "price_desc", "title"])
    .default("terbaru")
    .transform((val) => {
      if (val === "newest") return "terbaru";
      if (val === "price_asc") return "termurah";
      if (val === "price_desc") return "termahal";
      if (val === "title") return "judul";
      return val;
    }),
});

export const bookListQuerySchema = bookListQueryBase;
export const adminBookListQuerySchema = bookListQueryBase;

const bookCoreFields = {
  judul: z.string().trim().min(1, "Judul wajib diisi.").max(300),
  kategori: z.string().trim().min(1).max(120).optional(),
  categoryId: z.string().uuid("ID kategori tidak valid.").optional(),
  deskripsi: z.string().trim().min(1, "Deskripsi wajib diisi.").max(5000),
  isbn: z.string().trim().min(1, "ISBN wajib diisi.").max(32),
  tahunTerbit: z.string().trim().min(1, "Tahun terbit wajib diisi.").max(8),
  harga: z.coerce.number().int().nonnegative("Harga tidak boleh negatif."),
  stok: z.coerce.number().int().nonnegative().default(10),
  coverUrl: z.string().trim().min(1).optional(),
  status: z.enum(PRODUCT_STATUS_VALUES).default("draft"),
  berat: z.coerce.number().nonnegative().default(0),
  panjang: z.coerce.number().nonnegative().default(0),
  lebar: z.coerce.number().nonnegative().default(0),
  tinggi: z.coerce.number().nonnegative().default(0),
  kataKunci: z.array(z.string().trim().min(1)).default([]),
  daftarPenulis: z.array(z.string().trim().min(1)).min(1, "Minimal satu penulis."),
  gambarProduk: z.array(z.string().trim().min(1)).default([]),
  submissionId: z.string().trim().min(1).optional(),
  originalPrice: z.coerce.number().int().nonnegative().optional(),
  discountLabel: z.string().trim().min(1).max(80).optional(),
};

export const createBookSchema = z.object(bookCoreFields);

export const updateBookSchema = z.object({
  judul: bookCoreFields.judul.optional(),
  kategori: bookCoreFields.kategori,
  categoryId: bookCoreFields.categoryId,
  deskripsi: bookCoreFields.deskripsi.optional(),
  isbn: bookCoreFields.isbn.optional(),
  tahunTerbit: bookCoreFields.tahunTerbit.optional(),
  harga: z.coerce.number().int().nonnegative().optional(),
  stok: z.coerce.number().int().nonnegative().optional(),
  coverUrl: z.string().trim().min(1).optional(),
  status: z.enum(PRODUCT_STATUS_VALUES).optional(),
  berat: z.coerce.number().nonnegative().optional(),
  panjang: z.coerce.number().nonnegative().optional(),
  lebar: z.coerce.number().nonnegative().optional(),
  tinggi: z.coerce.number().nonnegative().optional(),
  kataKunci: z.array(z.string().trim().min(1)).optional(),
  daftarPenulis: z.array(z.string().trim().min(1)).min(1).optional(),
  gambarProduk: z.array(z.string().trim().min(1)).optional(),
  originalPrice: z.coerce.number().int().nonnegative().optional(),
  discountLabel: z.string().trim().min(1).max(80).optional(),
});

export const updateBookStatusSchema = z.object({
  status: z.enum(PRODUCT_STATUS_VALUES),
});

/* -------------------------------------------------------------------------- */
/* Categories                                                                 */
/* -------------------------------------------------------------------------- */

export const categoryPayloadSchema = z.object({
  nama: z.string().trim().min(2, "Nama kategori minimal 2 karakter.").max(120),
  deskripsi: z.string().trim().max(1000).default(""),
});

export const updateCategorySchema = categoryPayloadSchema.partial();

/* -------------------------------------------------------------------------- */
/* Cart                                                                       */
/* -------------------------------------------------------------------------- */

export const addCartItemSchema = z.object({
  bookId: z.string().uuid("ID buku tidak valid."),
  qty: z.coerce.number().int().min(1).max(99).default(1),
});

export const updateCartItemSchema = z.object({
  qty: z.coerce.number().int().min(0).max(99),
});

/* -------------------------------------------------------------------------- */
/* Orders                                                                     */
/* -------------------------------------------------------------------------- */

export const createOrderSchema = z
  .object({
    paymentMethod: z.enum(PAYMENT_METHOD_VALUES),
    addressId: z.string().uuid("ID alamat tidak valid.").optional(),
    address: addressPayloadSchema.optional(),
    items: z
      .array(
        z.object({
          bookId: z.string().uuid("ID buku tidak valid."),
          qty: z.coerce.number().int().min(1).max(99),
        }),
      )
      .min(1)
      .optional(),
  })
  .refine((value) => Boolean(value.addressId ?? value.address), {
    message: "Alamat pengiriman wajib diisi.",
    path: ["address"],
  });

export const orderListQuerySchema = paginationQuerySchema.extend({
  status: z.enum(ORDER_STATUS_VALUES).optional(),
});

export const adminOrderListQuerySchema = orderListQuerySchema.extend({
  q: z.string().trim().optional(),
  startDate: optionalDateString,
  endDate: optionalDateString,
});

export const updateOrderStatusSchema = z.object({
  status: z.enum(ORDER_STATUS_VALUES),
  note: z.string().trim().max(500).optional(),
});

/* -------------------------------------------------------------------------- */
/* Submissions                                                                */
/* -------------------------------------------------------------------------- */

export const submissionAssetSchema = z.object({
  nama: z.string().trim().min(1).max(255),
  tipe: z.string().trim().min(1).max(32),
  ukuran: z.string().trim().min(1).max(32),
  url: z.string().trim().url().optional(),
});

export const createSubmissionSchema = z
  .object({
    judulKarya: z.string().trim().min(3, "Judul karya minimal 3 karakter.").max(300),
    kategori: z.string().trim().min(1, "Kategori wajib diisi.").max(120),
    penulis: z.string().trim().min(1).max(200).optional(),
    isbn: z.string().trim().min(1).max(32).optional(),
    tahunTerbit: z.string().trim().min(1).max(8).optional(),
    harga: z.coerce.number().int().nonnegative().optional(),
    deskripsi: z.string().trim().min(1, "Deskripsi wajib diisi.").max(5000),
    kataKunci: z.array(z.string().trim().min(1)).max(30).default([]),
    daftarPenulis: z.array(z.string().trim().min(1)).max(30).default([]),
    aset: z.array(submissionAssetSchema).max(30).default([]),
  })
  .refine((value) => Boolean(value.penulis ?? value.daftarPenulis[0]), {
    message: "Nama penulis wajib diisi.",
    path: ["penulis"],
  });

export const submissionListQuerySchema = paginationQuerySchema.extend({
  status: z.enum(SUBMISSION_STATUS_VALUES).optional(),
  q: z.string().trim().optional(),
  startDate: optionalDateString,
  endDate: optionalDateString,
});

export const updateSubmissionStatusSchema = z.object({
  status: z.enum(SUBMISSION_STATUS_VALUES),
});

/* -------------------------------------------------------------------------- */
/* Inferred input types                                                       */
/* -------------------------------------------------------------------------- */

export type RegisterInput = z.infer<typeof registerSchema>;
export type LoginInput = z.infer<typeof loginSchema>;
export type ForgotPasswordInput = z.infer<typeof forgotPasswordSchema>;
export type VerifyOtpInput = z.infer<typeof verifyOtpSchema>;
export type ResetPasswordInput = z.infer<typeof resetPasswordSchema>;
export type UpdateProfileInput = z.infer<typeof updateProfileSchema>;
export type UpdatePasswordInput = z.infer<typeof updatePasswordSchema>;
export type ChangeAdminPasswordInput = z.infer<typeof changeAdminPasswordSchema>;
export type AddressPayloadInput = z.infer<typeof addressPayloadSchema>;
export type UpdateAddressInput = z.infer<typeof updateAddressSchema>;
export type BookListQuery = z.infer<typeof bookListQuerySchema>;
export type CreateBookInput = z.infer<typeof createBookSchema>;
export type UpdateBookInput = z.infer<typeof updateBookSchema>;
export type UpdateBookStatusInput = z.infer<typeof updateBookStatusSchema>;
export type CategoryPayloadInput = z.infer<typeof categoryPayloadSchema>;
export type UpdateCategoryInput = z.infer<typeof updateCategorySchema>;
export type AddCartItemInput = z.infer<typeof addCartItemSchema>;
export type UpdateCartItemInput = z.infer<typeof updateCartItemSchema>;
export type CreateOrderInput = z.infer<typeof createOrderSchema>;
export type OrderListQuery = z.infer<typeof orderListQuerySchema>;
export type AdminOrderListQuery = z.infer<typeof adminOrderListQuerySchema>;
export type UpdateOrderStatusInput = z.infer<typeof updateOrderStatusSchema>;
export type CreateSubmissionInput = z.infer<typeof createSubmissionSchema>;
export type SubmissionListQuery = z.infer<typeof submissionListQuerySchema>;
export type UpdateSubmissionStatusInput = z.infer<typeof updateSubmissionStatusSchema>;
