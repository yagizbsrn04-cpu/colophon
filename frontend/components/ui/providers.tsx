"use client";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Direction, Toast, Tooltip } from "radix-ui";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

const ToastContext = createContext<(text: string) => void>(() => {});
export const useToast = () => useContext(ToastContext);

export function Providers({ dir, children }: { dir: "ltr" | "rtl"; children: ReactNode }) {
  const t = useTranslations("common");
  const [toasts, setToasts] = useState<{ id: string; text: string }[]>([]);
  const show = useCallback((text: string) => setToasts((all) => [...all.filter((x) => x.text !== text).slice(-2), { id: crypto.randomUUID(), text }]), []);
  const value = useMemo(() => show, [show]);
  return (
    <Direction.Provider dir={dir}>
      <Tooltip.Provider delayDuration={400}>
        <Toast.Provider swipeDirection={dir === "rtl" ? "left" : "right"}>
          <ToastContext.Provider value={value}>{children}</ToastContext.Provider>
          {toasts.map((toast) => (
            <Toast.Root key={toast.id} onOpenChange={(open) => { if (!open) setToasts((all) => all.filter((x) => x.id !== toast.id)); }}
              className="slide-up flex items-start gap-3 rounded-float border border-line bg-surface p-3 ps-4 shadow-float">
              <Toast.Description className="flex-1 py-0.5">{toast.text}</Toast.Description>
              <Toast.Close aria-label={t("close")} className="grid size-6 place-items-center rounded-control text-muted hover:bg-raised"><X size={14} /></Toast.Close>
            </Toast.Root>
          ))}
          <Toast.Viewport className="fixed inset-x-4 bottom-4 z-50 grid gap-2 outline-none md:start-auto md:w-88" />
        </Toast.Provider>
      </Tooltip.Provider>
    </Direction.Provider>
  );
}
