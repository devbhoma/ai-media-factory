"use client";

import { useEffect, useState } from "react";
import { authedBlob } from "@/lib/api";

/** An <img> for files behind sign-in. `version` forces a reload after the file changes. */
export function AuthedImage({ path, alt, className, version }: { path: string; alt: string; className?: string; version?: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | null = null;
    setFailed(false);
    authedBlob(path, controller.signal)
      .then((blob) => {
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path, version]);

  if (failed) return <div className={`${className || ""} grid place-items-center bg-black/5 text-[11px] text-muted`}>No picture</div>;
  if (!url) return <div className={`${className || ""} animate-pulse bg-black/5`} />;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={url} alt={alt} className={className} />;
}
