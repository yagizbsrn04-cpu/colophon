import { getViewer } from "@/lib/session";
import { Teams } from "./view";
export default async function Page() {
  const viewer = await getViewer();
  return viewer.kind === "signed-in" && viewer.org ? <Teams key={viewer.org.id} me={viewer.me} org={viewer.org} /> : null;
}
