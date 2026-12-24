import { getViewer } from "@/lib/session";
import { Profile } from "./view";
export default async function Page() {
  const viewer = await getViewer();
  return viewer.kind === "signed-in" && viewer.org ? <Profile key={viewer.org.id} me={viewer.me} org={viewer.org} /> : null;
}
