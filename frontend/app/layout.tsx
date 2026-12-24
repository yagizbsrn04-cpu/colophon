import "./globals.css";
import type { Metadata, Viewport } from "next";
import { NextIntlClientProvider } from "next-intl";
import { getLocale } from "next-intl/server";
import type { ReactNode } from "react";
import { Providers } from "@/components/ui/providers";
import { directionOf } from "@/lib/locales";
import { getLook } from "@/lib/look";
import { PRODUCT_NAME } from "@/lib/product";

export const metadata: Metadata = { title: { default: PRODUCT_NAME, template: `%s | ${PRODUCT_NAME}` }, robots: { index: false } };
export const viewport: Viewport = { themeColor: [{ media: "(prefers-color-scheme: light)", color: "#f7f8fb" }, { media: "(prefers-color-scheme: dark)", color: "#0e1320" }] };

export default async function RootLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale(), dir = directionOf(locale), look = await getLook();
  return (
    <html lang={locale} dir={dir} data-theme={look.theme === "system" ? undefined : look.theme} data-accent={look.accent} data-corners={look.corners}>
      <body><NextIntlClientProvider><Providers dir={dir}>{children}</Providers></NextIntlClientProvider></body>
    </html>
  );
}
