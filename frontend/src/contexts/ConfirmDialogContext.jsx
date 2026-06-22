import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const ConfirmDialogContext = createContext(null);

/**
 * Promise-based confirm dialog styled like admin modals (ResourcePage, ContactSubmissions).
 * Usage: if (!(await confirm("Delete this item?"))) return;
 */
export function ConfirmDialogProvider({ children }) {
  const [state, setState] = useState(null);
  const resolveRef = useRef(null);

  const confirm = useCallback((options) => {
    const opts = typeof options === "string" ? { message: options } : options || {};
    return new Promise((resolve) => {
      resolveRef.current = resolve;
      setState({
        title: opts.title ?? "Confirm",
        message: opts.message ?? "",
        confirmLabel: opts.confirmLabel ?? "Confirm",
        cancelLabel: opts.cancelLabel ?? "Cancel",
        destructive: opts.destructive !== false,
      });
    });
  }, []);

  const finish = useCallback((result) => {
    setState(null);
    const resolve = resolveRef.current;
    resolveRef.current = null;
    resolve?.(result);
  }, []);

  useEffect(() => {
    if (!state) return undefined;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (e) => {
      if (e.key === "Escape") finish(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [state, finish]);

  return (
    <ConfirmDialogContext.Provider value={confirm}>
      {children}
      {state &&
        createPortal(
          <div
            className="fixed inset-0 z-[7000] flex items-center justify-center overflow-y-auto overscroll-contain bg-black/50 p-4 backdrop-blur-[2px]"
            data-testid="confirm-dialog-overlay"
            onClick={() => finish(false)}
          >
            <div
              role="alertdialog"
              aria-modal="true"
              aria-labelledby="confirm-dialog-title"
              aria-describedby="confirm-dialog-message"
              className="w-full max-w-md overflow-hidden rounded-sm border border-neutral-200 bg-white shadow-2xl ring-1 ring-black/[0.04]"
              onClick={(e) => e.stopPropagation()}
              data-testid="confirm-dialog"
            >
              <div className="border-b border-neutral-200 bg-white px-5 py-4 sm:px-6">
                <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-neutral-500">
                  Confirmation
                </div>
                <h2
                  id="confirm-dialog-title"
                  className="font-display text-lg font-bold tracking-tight text-neutral-900 sm:text-xl"
                >
                  {state.title}
                </h2>
              </div>
              <div id="confirm-dialog-message" className="px-5 py-4 text-sm leading-relaxed text-neutral-700 sm:px-6">
                {state.message}
              </div>
              <div className="flex flex-col-reverse gap-2 border-t border-neutral-200 bg-neutral-50/80 p-4 sm:flex-row sm:justify-end sm:gap-3 sm:px-6 sm:py-4">
                <button
                  type="button"
                  onClick={() => finish(false)}
                  className="min-h-[44px] rounded-sm border border-neutral-300 bg-white px-4 py-2 text-xs font-semibold uppercase tracking-wider text-neutral-800 hover:bg-neutral-50 sm:min-h-0"
                  data-testid="confirm-dialog-cancel"
                >
                  {state.cancelLabel}
                </button>
                <button
                  type="button"
                  autoFocus
                  onClick={() => finish(true)}
                  className={[
                    "min-h-[44px] rounded-sm px-6 py-2 text-xs font-semibold uppercase tracking-wider text-white shadow-sm sm:min-h-0",
                    state.destructive
                      ? "bg-[#E60000] hover:bg-[#CC0000]"
                      : "bg-neutral-900 hover:bg-neutral-800",
                  ].join(" ")}
                  data-testid="confirm-dialog-confirm"
                >
                  {state.confirmLabel}
                </button>
              </div>
            </div>
          </div>,
          document.body,
        )}
    </ConfirmDialogContext.Provider>
  );
}

export function useConfirm() {
  const ctx = useContext(ConfirmDialogContext);
  if (!ctx) {
    throw new Error("useConfirm must be used within ConfirmDialogProvider");
  }
  return ctx;
}
