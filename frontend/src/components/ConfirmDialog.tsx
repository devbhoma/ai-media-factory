"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type ConfirmOptions = {
  title: string;
  message?: React.ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "danger" | "default";
};

type Pending = ConfirmOptions & { resolve: (ok: boolean) => void };

/**
 * A small modal confirm. Usage:
 *   const [confirm, confirmDialog] = useConfirm();
 *   if (!(await confirm({ title: "Reject this script?" }))) return;
 *   ...render {confirmDialog} somewhere in the tree.
 */
export function useConfirm(): [(options: ConfirmOptions) => Promise<boolean>, React.ReactNode] {
  const [pending, setPending] = useState<Pending | null>(null);

  const confirm = useCallback(
    (options: ConfirmOptions) =>
      new Promise<boolean>((resolve) => {
        setPending({ ...options, resolve });
      }),
    [],
  );

  const close = useCallback(
    (ok: boolean) => {
      setPending((current) => {
        current?.resolve(ok);
        return null;
      });
    },
    [],
  );

  const dialog = pending ? <ConfirmModal options={pending} onClose={close} /> : null;
  return [confirm, dialog];
}

function ConfirmModal({ options, onClose }: { options: ConfirmOptions; onClose: (ok: boolean) => void }) {
  const confirmRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    confirmRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const danger = options.tone === "danger";
  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-3 sm:items-center"
      role="presentation"
      onClick={() => onClose(false)}
    >
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        className="desk-card w-full max-w-md p-5"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 id="confirm-title" className="font-display text-2xl leading-tight">
          {options.title}
        </h2>
        {options.message ? <div className="mt-2 text-sm text-muted">{options.message}</div> : null}
        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button
            type="button"
            className="rounded-full border border-line bg-card px-4 py-2.5 text-sm transition hover:border-ink/40"
            onClick={() => onClose(false)}
          >
            {options.cancelLabel || "Cancel"}
          </button>
          <button
            ref={confirmRef}
            type="button"
            className={`rounded-full px-4 py-2.5 text-sm font-semibold text-white transition hover:opacity-90 ${
              danger ? "bg-bad" : "bg-accent"
            }`}
            onClick={() => onClose(true)}
          >
            {options.confirmLabel || "Confirm"}
          </button>
        </div>
      </div>
    </div>
  );
}
