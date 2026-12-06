import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ClipinMoy",
  description: "AI Video Clipper untuk Sutradara Konten",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="id" className="dark">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
