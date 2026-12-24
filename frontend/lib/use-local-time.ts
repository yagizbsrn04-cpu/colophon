"use client";
import { useFormatter } from "next-intl";
/** Date and time in the person's own time zone. Only for data loaded in the browser: the server does not know the zone. */
export function useLocalTime() {
  const f = useFormatter();
  return (iso: string, time = true) => f.dateTime(new Date(iso), { dateStyle: "medium", ...(time ? { timeStyle: "short" as const } : {}), timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone });
}
