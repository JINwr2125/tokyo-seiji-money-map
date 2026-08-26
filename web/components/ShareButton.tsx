"use client";

import { openXShare } from "@/lib/share";

type Props = {
  text: string;
  url: string;
  size?: "sm" | "md";
  className?: string;
};

function XLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={className} fill="currentColor">
      <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-4.714-6.231-5.401 6.231H2.744l7.727-8.835L1.254 2.25H8.08l4.253 5.622L18.244 2.25zm-1.161 17.52h1.833L7.084 4.126H5.117z" />
    </svg>
  );
}

export function ShareButton({ text, url, size = "md", className = "" }: Props) {
  const compact = size === "sm";

  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        openXShare(text, url);
      }}
      className={`inline-flex items-center justify-center gap-1.5 rounded-full border border-white/15 bg-black font-semibold text-white shadow-[0_0_18px_rgba(255,45,107,0.35)] transition hover:border-fuchsia-300/60 hover:bg-zinc-950 hover:shadow-[0_0_24px_rgba(92,225,255,0.35)] ${
        compact ? "px-2.5 py-1 text-[11px]" : "px-3.5 py-1.5 text-xs"
      } ${className}`}
    >
      <XLogo className={compact ? "h-3 w-3" : "h-3.5 w-3.5"} />
      {compact ? "シェア" : "Xでシェア"}
    </button>
  );
}
