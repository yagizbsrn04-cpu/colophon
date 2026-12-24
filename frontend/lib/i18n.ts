import { cookies, headers } from "next/headers";
import { getRequestConfig } from "next-intl/server";
import { resolveLocale } from "./locales";

export default getRequestConfig(async () => {
  const locale = resolveLocale((await cookies()).get("locale")?.value, (await headers()).get("accept-language"));
  return { locale, timeZone: "UTC", messages: (await import(`../messages/${locale}.json`)).default };
});
