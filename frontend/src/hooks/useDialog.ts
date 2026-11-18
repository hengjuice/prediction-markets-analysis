import { useEffect, useRef } from "react";

export function useDialog(onClose: () => void, busy: boolean) {
  const ref = useRef<HTMLDivElement>(null);
  const options = useRef({ onClose, busy });
  useEffect(() => { options.current = { onClose, busy }; }, [onClose, busy]);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    dialog.focus({ preventScroll: true });
    function keydown(event: KeyboardEvent) {
      if (event.key === "Escape" && !options.current.busy) {
        event.preventDefault(); options.current.onClose(); return;
      }
      if (event.key !== "Tab" || !dialog) return;
      const controls = Array.from(dialog.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), a[href], [tabindex="0"]'))
        .filter(element => element.getClientRects().length > 0);
      const first = controls[0], last = controls[controls.length - 1];
      if (!first) { event.preventDefault(); dialog.focus(); return; }
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog)) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialog)) {
        event.preventDefault(); first.focus();
      }
    }
    document.addEventListener("keydown", keydown);
    return () => { document.removeEventListener("keydown", keydown); document.body.style.overflow = overflow; previous?.focus({ preventScroll: true }); };
  }, []);
  return ref;
}
