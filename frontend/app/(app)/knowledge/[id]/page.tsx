import { notFound } from "next/navigation";
import { getViewer } from "@/lib/session";
import { DocumentScreen } from "./screen";
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const viewer = await getViewer(), { id } = await params;
  if (viewer.kind !== "signed-in" || !viewer.org || !/^[0-9a-f-]{36}$/i.test(id)) notFound();
  return <DocumentScreen key={id} id={id} me={viewer.me} org={viewer.org} />;
}
