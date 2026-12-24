import { getViewer } from "@/lib/session";
import { Audit } from "./view";
export default async function Page() {
  const viewer = await getViewer();
  return viewer.kind === "signed-in" && viewer.org ? <Audit key={viewer.org.id} me={viewer.me} org={viewer.org} /> : null;
}
