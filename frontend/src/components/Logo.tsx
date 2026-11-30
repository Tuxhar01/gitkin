import { useId } from "react";
import "./Logo.css";

export type LogoVariant = "mark" | "monogram" | "wordmark" | "full";

export interface LogoProps {
  /** "mark" (alias "monogram") is the GK monogram; "full" is a monogram tile plus the wordmark. */
  variant?: LogoVariant;
  /** Rendered height in CSS pixels; width follows the aspect ratio. */
  size?: number;
  className?: string;
}

// Geometric glyphs on a 40-unit cap height. No <text>, so rendering never depends on fonts.
const G = "M36.38 8.53A20 20 0 1 0 40 20H22V27H30.95A13 13 0 1 1 30.65 12.54Z";
const K = "M0 0H7V40H0Z M6 22L28 0H37.9L6 31.9Z M12.55 25.35L17.5 20.4L37.1 40H27.2Z";
const I = "M0 0H7V7H0Z M0 12H7V40H0Z";
const T = "M2 3H9V12H15V18H9V40H2V18H0V12H2Z";
const N = "M0 12H8V40H0Z M7 22.5A10.5 10.5 0 0 1 28 22.5H21A3.5 3.5 0 0 0 14 22.5Z M21 22H28V40H21Z";

const WHITE = "#F5F5F7";
const LAVENDER = "#A18AE2";
const TILE_BG = "#1B1730";

const VIEWBOX: Record<"mark" | "wordmark" | "full", { w: number; h: number }> = {
  mark: { w: 82, h: 40 },
  wordmark: { w: 164, h: 40 },
  full: { w: 216, h: 40 },
};

function Monogram({ gradient }: { gradient: string }) {
  return (
    <>
      <path fill={LAVENDER} d={G} />
      <path fill={`url(#${gradient})`} transform="translate(44 0)" d={K} />
    </>
  );
}

function Wordmark() {
  return (
    <>
      {/* "Git" in soft white, "Kin" in flat lavender. The gradient is reserved for the monogram K. */}
      <g data-part="git" fill={WHITE}>
        <path d={G} />
        <path transform="translate(46 0)" d={I} />
        <path transform="translate(59 0)" d={T} />
      </g>
      <g data-part="kin" fill={LAVENDER}>
        <path transform="translate(80 0)" d={K} />
        <path transform="translate(123 0)" d={I} />
        <path transform="translate(136 0)" d={N} />
      </g>
    </>
  );
}

export default function Logo({ variant = "wordmark", size = 28, className }: LogoProps) {
  // useId returns ids like ":r0:"; strip the colons so url(#...) stays valid.
  const gradient = `gk-grad-${useId().replace(/:/g, "")}`;
  const kind = variant === "monogram" ? "mark" : variant;
  const { w, h } = VIEWBOX[kind];
  const cls = className ? `logo ${className}` : "logo";

  return (
    <svg
      className={cls}
      xmlns="http://www.w3.org/2000/svg"
      viewBox={`0 0 ${w} ${h}`}
      width={(size * w) / h}
      height={size}
      role="img"
      aria-label="GitKin"
      focusable="false"
    >
      <title>GitKin</title>
      {kind !== "wordmark" && (
        <defs>
          <linearGradient id={gradient} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="40">
            <stop offset="0" stopColor="#EEEAF7" />
            <stop offset="1" stopColor="#9478D9" />
          </linearGradient>
        </defs>
      )}
      {kind === "mark" && <Monogram gradient={gradient} />}
      {kind === "wordmark" && <Wordmark />}
      {kind === "full" && (
        <>
          <rect width="40" height="40" rx="9" fill={TILE_BG} />
          <g transform="translate(2.8 11.6) scale(0.42)">
            <Monogram gradient={gradient} />
          </g>
          <g transform="translate(52 0)">
            <Wordmark />
          </g>
        </>
      )}
    </svg>
  );
}
