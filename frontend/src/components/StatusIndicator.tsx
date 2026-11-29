import "./StatusIndicator.css";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type StatusState =
  | "idle"
  | "listening"
  | "transcribing"
  | "investigating"
  | "speaking"
  | "error";

export interface StatusIndicatorProps {
  status: StatusState;
  message?: string;
}

// ---------------------------------------------------------------------------
// Per-state configuration
// ---------------------------------------------------------------------------

interface StateConfig {
  /** SVG icon rendered inside the dot area. */
  icon: React.ReactNode;
  /** Primary label shown to the user. */
  label: string;
  /** BEM modifier applied to the root and dot elements. */
  modifier: string;
}

/** Microphone SVG (idle) */
const IdleIcon = () => (
  <svg
    className="status-indicator__icon"
    viewBox="0 0 24 24"
    aria-hidden="true"
    focusable="false"
    xmlns="http://www.w3.org/2000/svg"
  >
    <path d="M12 1a4 4 0 0 1 4 4v7a4 4 0 0 1-8 0V5a4 4 0 0 1 4-4z" />
    <path d="M6.5 11.5a5.5 5.5 0 0 0 11 0" />
    <line x1="12" y1="22" x2="12" y2="17.5" />
    <path d="M9 22h6" />
  </svg>
);

/** Waveform / recording SVG */
const RecordingIcon = () => (
  <svg
    className="status-indicator__icon"
    viewBox="0 0 24 24"
    aria-hidden="true"
    focusable="false"
    xmlns="http://www.w3.org/2000/svg"
  >
    <line x1="2" y1="12" x2="2" y2="12" />
    <line x1="5" y1="8" x2="5" y2="16" />
    <line x1="8" y1="6" x2="8" y2="18" />
    <line x1="11" y1="4" x2="11" y2="20" />
    <line x1="14" y1="6" x2="14" y2="18" />
    <line x1="17" y1="8" x2="17" y2="16" />
    <line x1="20" y1="10" x2="20" y2="14" />
  </svg>
);

/** Spinner / processing SVG */
const ProcessingIcon = () => (
  <svg
    className="status-indicator__icon status-indicator__icon--spin"
    viewBox="0 0 24 24"
    aria-hidden="true"
    focusable="false"
    xmlns="http://www.w3.org/2000/svg"
  >
    <path d="M12 2a10 10 0 0 1 10 10" />
    <path d="M12 22A10 10 0 0 1 2 12" />
  </svg>
);

/** Speaker SVG (ghost audio playing) */
const SpeakingIcon = () => (
  <svg
    className="status-indicator__icon"
    viewBox="0 0 24 24"
    aria-hidden="true"
    focusable="false"
    xmlns="http://www.w3.org/2000/svg"
  >
    <path d="M11 5 6 9H2v6h4l5 4V5z" />
    <path d="M15.5 8.5a5 5 0 0 1 0 7" />
    <path d="M18.5 5.5a9 9 0 0 1 0 13" />
  </svg>
);

/** Warning / error SVG */
const ErrorIcon = () => (
  <svg
    className="status-indicator__icon"
    viewBox="0 0 24 24"
    aria-hidden="true"
    focusable="false"
    xmlns="http://www.w3.org/2000/svg"
  >
    <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
    <line x1="12" y1="9" x2="12" y2="13" />
    <line x1="12" y1="17" x2="12.01" y2="17" />
  </svg>
);

/** Bar indexes for the playback waveform. */
const WAVE_BARS = [0, 1, 2, 3, 4, 5, 6];

const STATE_CONFIG: Record<StatusState, StateConfig> = {
  idle: {
    icon: <IdleIcon />,
    label: "The ghost is waiting",
    modifier: "idle",
  },
  listening: {
    icon: <RecordingIcon />,
    label: "Listening… speak your question",
    modifier: "recording",
  },
  transcribing: {
    icon: <ProcessingIcon />,
    label: "Transcribing your question…",
    modifier: "processing",
  },
  investigating: {
    icon: <ProcessingIcon />,
    label: "Consulting the commit history…",
    modifier: "processing",
  },
  speaking: {
    icon: <SpeakingIcon />,
    label: "The ghost is speaking…",
    modifier: "speaking",
  },
  error: {
    icon: <ErrorIcon />,
    label: "The séance failed",
    modifier: "error",
  },
};

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/**
 * StatusIndicator
 *
 * Displays exactly one of six states (idle, listening, transcribing,
 * investigating, speaking, error), each with a coloured dot, an SVG icon, and a primary label. An optional
 * `message` prop renders supplementary text beneath the label (useful for
 * surfacing error details).
 *
 * Uses `aria-live="polite"` so screen readers announce state changes without
 * interrupting the current speech stream.
 *
 * Requirements: 2.4, 4.4
 */
export default function StatusIndicator({
  status,
  message,
}: StatusIndicatorProps) {
  const { icon, label, modifier } = STATE_CONFIG[status];

  return (
    <div
      className={`status-indicator status-indicator--${modifier}`}
      role="status"
      data-status={status}
    >
      {/* Coloured dot + icon */}
      <span
        className={`status-indicator__dot status-indicator__dot--${modifier}`}
        aria-hidden="true"
      >
        {icon}
      </span>

      {/* Text region — polite live region so screen readers announce changes */}
      <span className="status-indicator__text" aria-live="polite">
        <span className="status-indicator__label">{label}</span>
        {(status === "transcribing" || status === "investigating") && (
          <span className="status-indicator__shimmer" aria-hidden="true" />
        )}
        {status === "speaking" && (
          <span className="status-indicator__wave" aria-hidden="true">
            {WAVE_BARS.map((i) => (
              <span key={i} className="status-indicator__bar" style={{ animationDelay: `-${i * 110}ms` }} />
            ))}
          </span>
        )}
        {message && (
          <span className="status-indicator__message">{message}</span>
        )}
      </span>
    </div>
  );
}
