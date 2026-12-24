import { redirect } from "next/navigation";
import { getViewer } from "@/lib/session";
export default async function Page() {
  if ((await getViewer()).kind === "signed-in") redirect("/settings/members");
  return null; // the layout explains that a server is needed
}
