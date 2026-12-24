import { getViewer } from "@/lib/session";
import { SystemView } from "./view";
export default async function Page() {
  const viewer = await getViewer();
  return viewer.kind === "signed-in" && viewer.org ? <SystemView key={viewer.org.id} me={viewer.me} org={viewer.org} /> : null;
}
