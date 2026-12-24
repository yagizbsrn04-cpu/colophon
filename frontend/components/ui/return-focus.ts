"use client";
import { useRef } from "react";
/**
 * Returns focus to where the person was when a dialog without its own trigger closes.
 * With focusPanel, focus starts on the dialog itself, so its title is read first and no control is pre-selected.
 * If the dialog was opened from a menu item, that item is gone by then, so focus goes to the menu's button.
 */
export function useReturnFocus({ focusPanel = false } = {}) {
  const origin = useRef<{ element: HTMLElement; menuButtonId: string | null } | null>(null);
  return {
    onOpenAutoFocus: (event: Event) => {
      const element = document.activeElement;
      if (element instanceof HTMLElement) origin.current = { element, menuButtonId: element.closest("[role=menu]")?.getAttribute("aria-labelledby") ?? null };
      if (focusPanel && event.currentTarget instanceof HTMLElement) { event.preventDefault(); event.currentTarget.focus(); }
    },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault();
      const from = origin.current;
      if (!from) return;
      const target = from.element.isConnected && from.element !== document.body ? from.element : from.menuButtonId ? document.getElementById(from.menuButtonId) : null;
      target?.focus();
    },
  };
}
