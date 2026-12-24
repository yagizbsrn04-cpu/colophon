import { cookies } from "next/headers";
import { parseLook } from "./preferences";
export async function getLook() {
  const jar = await cookies();
  return parseLook((name) => jar.get(name)?.value);
}
