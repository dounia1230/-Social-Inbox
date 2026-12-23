import type { Metadata } from "next";
import { AppProvider } from "@/components/providers";
import "@fontsource-variable/inter";
import "@fontsource-variable/space-grotesk";
import "./globals.css";

export const metadata: Metadata = {
  title: "Social Inbox",
  description: "Boîte de réception unifiée, triée par IA, validée par un humain",
  icons: {
    icon: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' fill='%234f46e5'/><path d='M7 11h18v10a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2z' fill='white'/><path d='M7 11l9 7 9-7' stroke='%234f46e5' stroke-width='2' fill='none'/></svg>",
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" suppressHydrationWarning>
      <body>
        <AppProvider>{children}</AppProvider>
      </body>
    </html>
  );
}
