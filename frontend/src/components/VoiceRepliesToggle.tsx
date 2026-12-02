import "./VoiceRepliesToggle.css";

export interface VoiceRepliesToggleProps {
  checked: boolean;
  onChange: (next: boolean) => void;
}

/**
 * Compact switch for automatic spoken replies. A native button, so Space and Enter toggle it.
 * The visible text is the accessible name ("Voice replies"); the state is `aria-checked`.
 */
export default function VoiceRepliesToggle({ checked, onChange }: VoiceRepliesToggleProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      className="voice-toggle"
      onClick={() => onChange(!checked)}
    >
      <span className="voice-toggle__label">Voice replies</span>
      <span className="voice-toggle__track" aria-hidden="true">
        <span className="voice-toggle__thumb" />
      </span>
    </button>
  );
}
