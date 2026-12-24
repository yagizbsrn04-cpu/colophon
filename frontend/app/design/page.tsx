import type { Metadata } from "next";
import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { PublicHeader } from "@/components/shell/public-header";
import { buttonClass } from "@/components/ui/button-class";
import { getLook } from "@/lib/look";
import { isDesignPreview } from "@/lib/product";
import { AppearanceEditor } from "./appearance";
import { Gallery } from "./gallery";

export async function generateMetadata(): Promise<Metadata> { return { title: (await getTranslations("gallery"))("title") }; }
export default async function Page() {
  const t = await getTranslations();
  return (
    <>
      <PublicHeader>{isDesignPreview() ? <span className="ms-2 hidden md:block"><Link href="/workspace" className={buttonClass("secondary")}>{t("landing.openApp")}</Link></span> : null}</PublicHeader>
      <Gallery><AppearanceEditor look={await getLook()} /></Gallery>
    </>
  );
}
