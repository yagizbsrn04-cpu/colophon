import { getViewer } from "@/lib/session";
import { Organization } from "./view";
export default async function Page() {
  const viewer = await getViewer();
  return viewer.kind === "signed-in" && viewer.org ? <Organization key={viewer.org.id} me={viewer.me} org={viewer.org} /> : null;
}
