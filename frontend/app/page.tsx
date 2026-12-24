import Link from "next/link";
import { getLocale, getTranslations } from "next-intl/server";
import { EvidenceDemo } from "@/components/evidence/demo";
import { PublicHeader } from "@/components/shell/public-header";
import { buttonClass } from "@/components/ui/button-class";
import { LOCALES, NATIVE_NAMES, type Locale } from "@/lib/locales";
import { isDesignPreview } from "@/lib/product";
import { getViewer } from "@/lib/session";
import { getSamples } from "@/samples";

async function Landing() {
  const t = await getTranslations(), { answer } = await getSamples((await getLocale()) as Locale), preview = isDesignPreview();
  return (
    <main id="content">
      <div className="mx-auto grid max-w-[76rem] items-end gap-x-12 gap-y-6 px-5 pt-10 pb-12 md:grid-cols-[minmax(0,1fr)_minmax(0,24rem)] md:px-10 md:pt-16 md:pb-14">
        <h1 className="max-w-[14ch] text-44 md:text-60">{t("landing.headline")}</h1>
        <div><p className="text-16 text-muted">{t("landing.body")}</p><div className="mt-6 flex flex-wrap gap-3">{preview ? <Link href="/workspace" className={buttonClass("primary")}>{t("landing.openApp")}</Link> : null}<Link href="/sign-in" className={buttonClass(preview ? "secondary" : "primary")}>{t("auth.title")}</Link>{(await getViewer()).kind === "signed-out" ? <Link href="/sign-up" className={buttonClass("secondary")}>{t("auth.signUp")}</Link> : null}</div></div>
      </div>
      <div className="mx-auto max-w-[76rem] md:px-10"><EvidenceDemo answer={answer} /></div>
      <dl className="mx-auto grid max-w-[76rem] gap-x-12 gap-y-8 px-5 py-14 md:grid-cols-3 md:px-10 md:py-18">
        {(["1", "2", "3"] as const).map((n) => <div key={n}><dt className="text-16 font-semibold">{t(`landing.t${n}`)}</dt><dd className="mt-2 text-muted">{t(`landing.b${n}`)}</dd></div>)}
      </dl>
      <footer className="border-t border-line"><ul className="mx-auto flex max-w-[76rem] flex-wrap gap-x-5 gap-y-1 px-5 py-6 text-13 text-muted md:px-10">{LOCALES.map((l) => <li key={l} lang={l}>{NATIVE_NAMES[l]}</li>)}</ul></footer>
    </main>
  );
}
export default function Page() { return <><PublicHeader /><Landing /></>; }
