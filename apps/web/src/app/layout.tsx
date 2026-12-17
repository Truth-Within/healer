import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { AuthProvider } from "@/lib/auth";
import "./globals.css";

export const metadata: Metadata = {
  title: "HEALER — Care should be closer.",
  description: "Find verified health professionals and facilities, request appointments and manage your care.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0b3b3c" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
