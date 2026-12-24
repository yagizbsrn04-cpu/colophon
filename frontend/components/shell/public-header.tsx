import Link from "next/link";
import type { ReactNode } from "react";
import { getLook } from "@/lib/look";
import { Brand } from "./brand";
import { Preferences } from "./preferences";
export async function PublicHeader({ children }: { children?: ReactNode }) {
  const { theme } = await getLook();
  return <header className="mx-auto flex w-full max-w-[76rem] items-center gap-1 px-5 py-4 md:px-10"><Link href="/" className="me-auto flex min-h-11 items-center"><Brand /></Link><Preferences theme={theme} />{children}</header>;
}
