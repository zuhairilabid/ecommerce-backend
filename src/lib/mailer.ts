import nodemailer from "nodemailer";

const smtpHost = process.env.SMTP_HOST || "smtp.gmail.com";
const smtpPort = Number(process.env.SMTP_PORT || 587);
const smtpUser = process.env.SMTP_USER;
const smtpPass = process.env.SMTP_PASS;
const smtpFrom = process.env.SMTP_FROM || smtpUser || "no-reply@upnvjpress.ac.id";

export async function sendOtpEmail(toEmail: string, otp: string, ttlMinutes: number) {
  if (!smtpUser || !smtpPass) {
    console.warn(
      `[mailer] SMTP_USER / SMTP_PASS belum diset di .env. OTP untuk ${toEmail}: ${otp}`
    );
    return { sent: false };
  }

  const transporter = nodemailer.createTransport({
    host: smtpHost,
    port: smtpPort,
    secure: smtpPort === 465,
    auth: {
      user: smtpUser,
      pass: smtpPass,
    },
  });

  await transporter.sendMail({
    from: `"UPNVJ Press" <${smtpFrom}>`,
    to: toEmail,
    subject: "Kode OTP Reset Kata Sandi - UPNVJ Press",
    text: `Kode OTP Anda adalah: ${otp}. Berlaku selama ${ttlMinutes} menit. Jangan bagikan kode ini kepada siapa pun.`,
    html: `
      <div style="font-family: sans-serif; max-width: 480px; margin: 0 auto; padding: 20px; border: 1px solid #e2e8f0; border-radius: 8px;">
        <h2 style="color: #1e293b; margin-top: 0;">Reset Kata Sandi</h2>
        <p style="color: #475569; font-size: 14px;">Gunakan kode OTP berikut untuk mengatur ulang kata sandi akun UPNVJ Press Anda:</p>
        <div style="background: #f1f5f9; padding: 14px; text-align: center; border-radius: 6px; margin: 20px 0;">
          <span style="font-size: 28px; font-weight: bold; letter-spacing: 6px; color: #2563eb;">${otp}</span>
        </div>
        <p style="color: #64748b; font-size: 12px;">Kode ini berlaku selama <strong>${ttlMinutes} menit</strong>. Abaikan email ini jika Anda tidak merasa meminta reset kata sandi.</p>
      </div>
    `,
  });

  return { sent: true };
}
