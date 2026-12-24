export const THEMES = ["light", "dark", "system"] as const;
export const ACCENTS = ["violet", "blue", "magenta", "slate"] as const;
export const CORNERS = ["sharp", "soft", "round"] as const;
export type Theme = (typeof THEMES)[number];
export type Accent = (typeof ACCENTS)[number];
export type Corners = (typeof CORNERS)[number];
export type Look = { theme: Theme; accent: Accent; corners: Corners };
export type PreferenceName = keyof Look | "locale" | "org";
export const DEFAULT_LOOK: Look = { theme: "system", accent: "violet", corners: "soft" };

const pick = <T extends string>(allowed: readonly T[], value: string | undefined, fallback: T): T => allowed.find((a) => a === value) ?? fallback;
/** Cookies can hold anything, so unknown values fall back to the defaults. */
export const parseLook = (read: (name: string) => string | undefined): Look => ({
  theme: pick(THEMES, read("theme"), DEFAULT_LOOK.theme),
  accent: pick(ACCENTS, read("accent"), DEFAULT_LOOK.accent),
  corners: pick(CORNERS, read("corners"), DEFAULT_LOOK.corners),
});
/** Display preferences only; nothing sensitive is stored in script-readable cookies. */
export function savePreference(name: PreferenceName, value: string) {
  document.cookie = `${name}=${value}; path=/; max-age=31536000; samesite=lax`;
}
