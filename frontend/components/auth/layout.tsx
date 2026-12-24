import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";
import { PublicHeader } from "../shell/public-header";
export async function AuthLayout({ title, children }: { title: string; children: ReactNode }) {
  const t = await getTranslations("landing");
  return (
    <div className="flex min-h-dvh flex-col"><PublicHeader />
      <main id="content" className="mx-auto grid w-full max-w-[76rem] flex-1 content-start gap-16 px-5 pt-12 pb-16 md:grid-cols-[minmax(0,22rem)_minmax(0,1fr)] md:px-10 md:pt-24">
        <div><h1 className="mb-8 text-28 wrap-anywhere">{title}</h1>{children}</div>
        <p className="hidden max-w-[24ch] self-center justify-self-center text-28 md:block"><span className="claim" data-verdict="supported">{t("headline")}</span></p>
      </main></div>
  );
}
