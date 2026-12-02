import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import MicRecorder from "../components/MicRecorder";
import StatusIndicator, { type StatusState } from "../components/StatusIndicator";
import { appendTurn, createConversation } from "../lib/history";
import type { StoredTurn } from "../lib/storage";
import { SHA_A, jsonResponse, makeAnswer, makeTimeline } from "../test/fixtures";

// Task 86: motion system and Kin's voice presence (Requirements 76, 77).
// 86.1 entrance once, 86.2 new-message-only reveal, 86.3 reduced motion in the stylesheets,
// 86.4 voice card states.

vi.mock("../components/AudioPlayer", async () => {
  const React = await import("react");
  return {
    default: React.forwardRef(function AudioPlayerStub(_props: unknown, ref: React.Ref<unknown>) {
      React.useImperativeHandle(ref, () => ({ play: async () => undefined, stop: () => undefined }));
      return null;
    }),
  };
});

const alpha = { repo_id: "r1", name: "alpha", path: "/tmp/alpha", commit_count: 12 };
const SAVED_AT = new Date(2024, 0, 5, 10, 0, 0).getTime();

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  window.localStorage.setItem("gitkin.activeRepo", "r1");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      if (url === "/api/repos") return jsonResponse({ repos: [alpha] });
      if (url === "/api/ingest") {
        return jsonResponse({ ingested: 3, skipped: 0, errors: [], repo_id: "r2", repo_name: "beta", commit_count: 3 });
      }
      if (url === "/api/rag/answer") {
        const q = (body as { question: string }).question;
        return jsonResponse(makeAnswer({ text: `Answer to ${q}. [SHA:${SHA_A}]`, turn_id: `turn-${q}` }));
      }
      if (url === "/api/tts/stream") return new Response("audio");
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

function stored(repoId: string, question: string): StoredTurn {
  return {
    turnId: `t-${repoId}-${question}`,
    repoId,
    question,
    answer: `Saved reply to ${question}. [SHA:${SHA_A}]`,
    citations: [SHA_A],
    timeline: makeTimeline(),
    at: SAVED_AT,
    status: "answered",
    timelineNote: "Order is not causation.",
    unknowns: [],
  };
}

function seed(repoId: string, question: string) {
  const c = createConversation(repoId, {}).value!;
  appendTurn(repoId, c.id, stored(repoId, question), {});
  return c;
}

async function ask(user: ReturnType<typeof userEvent.setup>, question: string) {
  const input = screen.getByLabelText("Or type your question") as HTMLInputElement;
  await waitFor(() => expect(input.disabled).toBe(false));
  await user.type(input, `${question}{Enter}`);
}

const bubbleFor = (text: string) =>
  screen.getByText(text).closest(".chat-bubble") as HTMLElement;

// ---------------------------------------------------------------------------
// 86.1 entrance once
// ---------------------------------------------------------------------------

describe("workspace entrance runs once (86.1)", () => {
  it("is active on first mount and never re-applied after a rerender, repo switch or conversation switch", async () => {
    seed("r1", "chat A");
    seed("r1", "chat B");
    const user = userEvent.setup();
    const view = render(<App />);
    const app = view.container.querySelector(".app") as HTMLElement;

    // Record every value the attribute ever takes.
    const seen: string[] = [app.getAttribute("data-entrance") ?? ""];
    const observer = new MutationObserver(() => seen.push(app.getAttribute("data-entrance") ?? ""));
    observer.observe(app, { attributes: true, attributeFilter: ["data-entrance"] });

    // First mount: the entrance is on and the five parts carry their stagger index.
    expect(app.getAttribute("data-entrance")).toBe("run");
    const parts = Array.from(app.querySelectorAll("[data-enter]")).map((el) => el.getAttribute("data-enter"));
    expect(parts.sort()).toEqual(["0", "1", "2", "3", "4"]);

    // A rerender of the same mount does not replay it.
    view.rerender(<App />);
    expect(app.getAttribute("data-entrance")).toBe("run");

    // It ends by itself.
    await waitFor(() => expect(app.getAttribute("data-entrance")).toBe("done"), { timeout: 3000 });

    // Rerender, conversation switch and repository switch do not bring it back.
    view.rerender(<App />);
    await screen.findByRole("button", { name: "History" });
    await user.click(screen.getByRole("button", { name: "History" }));
    const panel = screen.getByRole("region", { name: "Saved conversations" });
    await user.click(within(panel).getByRole("button", { name: /^chat A/ }));
    expect(app.getAttribute("data-entrance")).toBe("done");

    await user.click(screen.getByRole("button", { name: "Change repository" }));
    await user.type(screen.getByLabelText("Local repository path"), "/tmp/beta");
    await user.click(screen.getByRole("button", { name: "Ingest" }));
    await screen.findByText("beta · 3 commits");
    expect(app.getAttribute("data-entrance")).toBe("done");

    observer.disconnect();
    // Only ever run -> done, never back to run.
    expect(seen.filter((v, i) => i > 0 && v === "run")).toEqual([]);
    expect(seen[seen.length - 1]).toBe("done");
  });
});

// ---------------------------------------------------------------------------
// 86.2 new-message reveal
// ---------------------------------------------------------------------------

describe("new-message-only reveal (86.2)", () => {
  it("never marks hydrated turns, marks new turns, and leaves existing turns as they were", async () => {
    seed("r1", "restored question");
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("restored question");

    const restored = bubbleFor("restored question");
    expect(restored.hasAttribute("data-turn-origin")).toBe(false);

    await ask(user, "first new question");
    await screen.findByText(/Answer to first new question/);
    const first = bubbleFor("first new question");
    expect(first.getAttribute("data-turn-origin")).toBe("new");
    expect(restored.hasAttribute("data-turn-origin")).toBe(false);

    await ask(user, "second new question");
    await screen.findByText(/Answer to second new question/);
    expect(bubbleFor("second new question").getAttribute("data-turn-origin")).toBe("new");
    // Earlier turns keep their state: the restored one is still unmarked, the first one still new.
    expect(bubbleFor("restored question").hasAttribute("data-turn-origin")).toBe(false);
    expect(bubbleFor("first new question").getAttribute("data-turn-origin")).toBe("new");
  });

  it("does not mark turns of a conversation that is opened from history", async () => {
    seed("r1", "chat A");
    seed("r1", "chat B");
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("chat B");
    await user.click(screen.getByRole("button", { name: "History" }));
    const panel = screen.getByRole("region", { name: "Saved conversations" });
    await user.click(within(panel).getByRole("button", { name: /^chat A/ }));
    await screen.findByText("chat A");
    expect(bubbleFor("chat A").hasAttribute("data-turn-origin")).toBe(false);
  });

  it("styles the reveal only through data-turn-origin=new", () => {
    const source = css("components/ChatBubble.css");
    expect(source).toMatch(/\.chat-bubble\[data-turn-origin="new"\] \.chat-bubble__turn\s*\{[^}]*animation:/);
    // The base turn rule carries no animation, so restored turns never animate.
    const base = /\n\.chat-bubble__turn\s*\{([^}]*)\}/.exec(source)?.[1] ?? "";
    expect(base).not.toMatch(/animation/);
  });
});

// ---------------------------------------------------------------------------
// 86.3 reduced motion, read from the stylesheets
// ---------------------------------------------------------------------------

const SRC = resolve(__dirname, "..");
function css(rel: string): string {
  return readFileSync(join(SRC, rel), "utf8");
}

interface Rule {
  selector: string;
  body: string;
  reduced: boolean;
  keyframes: string | null;
}

function walk(src: string, reduced: boolean, out: Rule[]): void {
  let i = 0;
  while (i < src.length) {
    const open = src.indexOf("{", i);
    if (open === -1) break;
    const header = src.slice(i, open).trim();
    let depth = 1;
    let j = open + 1;
    while (j < src.length && depth > 0) {
      if (src[j] === "{") depth++;
      else if (src[j] === "}") depth--;
      j++;
    }
    const body = src.slice(open + 1, j - 1);
    if (header.startsWith("@media")) {
      walk(body, reduced || /prefers-reduced-motion:\s*reduce/.test(header), out);
    } else if (header.startsWith("@keyframes")) {
      out.push({ selector: header, body, reduced, keyframes: header.split(/\s+/)[1] });
    } else {
      out.push({ selector: header, body, reduced, keyframes: null });
    }
    i = j;
  }
}

function parseCss(source: string): Rule[] {
  const out: Rule[] = [];
  walk(source.replace(/\/\*[\s\S]*?\*\//g, ""), false, out);
  return out;
}

function declarations(body: string): Array<[string, string]> {
  return body
    .split(";")
    .map((d) => d.trim())
    .filter((d) => d.includes(":"))
    .map((d) => {
      const at = d.indexOf(":");
      return [d.slice(0, at).trim().toLowerCase(), d.slice(at + 1).trim()] as [string, string];
    });
}

/** Split on commas that are not inside parentheses. */
function splitTop(value: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let cur = "";
  for (const ch of value) {
    if (ch === "(") depth++;
    if (ch === ")") depth--;
    if (ch === "," && depth === 0) {
      parts.push(cur.trim());
      cur = "";
    } else cur += ch;
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts;
}

const STYLESHEETS = [
  "App.css",
  "style.css",
  ...readdirSync(join(SRC, "components"))
    .filter((f) => f.endsWith(".css"))
    .map((f) => `components/${f}`),
];

const LAYOUT_PROPS = /^(width|height|min-width|max-width|min-height|max-height|margin(-[a-z]+)?|padding(-[a-z]+)?|top|left|right|bottom|inset|font-size|grid-template-rows|grid-template-columns|box-shadow|filter|all)$/;

describe("reduced motion disables every animation (86.3)", () => {
  const sheets = STYLESHEETS.map((name) => ({ name, rules: parseCss(css(name)) }));

  it("scans the app, global and component stylesheets", () => {
    expect(sheets.length).toBeGreaterThanOrEqual(12);
  });

  it("zeroes the --dur-* tokens and forces animations and transitions to ~0 under reduce", () => {
    const style = sheets.find((s) => s.name === "style.css")!.rules.filter((r) => r.reduced);
    const root = style.find((r) => r.selector === ":root")!;
    for (const name of ["fast", "std", "enter", "workspace"]) {
      expect(root.body).toMatch(new RegExp(`--dur-${name}:\\s*0ms`));
    }
    const all = style.find((r) => r.selector.startsWith("*"))!;
    expect(all.body).toMatch(/animation-duration:\s*0\.001ms\s*!important/);
    expect(all.body).toMatch(/animation-iteration-count:\s*1\s*!important/);
    expect(all.body).toMatch(/animation-delay:\s*0ms\s*!important/);
    expect(all.body).toMatch(/transition-duration:\s*0\.001ms\s*!important/);
    expect(all.body).toMatch(/transition-delay:\s*0ms\s*!important/);
    expect(all.body).toMatch(/scroll-behavior:\s*auto\s*!important/);
  });

  it("every animation and transition outside a reduced-motion block uses the zeroed tokens or is covered", () => {
    let withToken = 0;
    for (const { name, rules } of sheets) {
      const hasOwnReducedBlock = rules.some((r) => r.reduced);
      for (const rule of rules) {
        if (rule.reduced || rule.keyframes) continue;
        for (const [prop, value] of declarations(rule.body)) {
          if (!/^(animation|transition)$/.test(prop) || value === "none") continue;
          if (value.includes("var(--dur-")) {
            withToken++;
            continue;
          }
          // A literal duration (for example a loop): the global !important rule above covers it,
          // and a component with its own reduced block must also switch infinite loops off.
          if (/infinite/.test(value)) {
            expect(hasOwnReducedBlock, `${name}: ${rule.selector} loops without a reduced-motion block`).toBe(true);
          }
        }
      }
    }
    expect(withToken).toBeGreaterThanOrEqual(25);
  });

  it("animates only transform and opacity in keyframes (two legacy background sheens excepted)", () => {
    const legacy = new Set(["button-sheen", "spectral-shimmer"]);
    for (const { name, rules } of sheets) {
      for (const rule of rules.filter((r) => r.keyframes)) {
        if (legacy.has(rule.keyframes!)) continue;
        const steps = [...rule.body.matchAll(/[^{}]+\{([^}]*)\}/g)];
        expect(steps.length, `${name}: ${rule.keyframes}`).toBeGreaterThan(0);
        for (const step of steps) {
          for (const [prop] of declarations(step[1])) {
            expect(["transform", "opacity"], `${name}: @keyframes ${rule.keyframes} animates ${prop}`).toContain(prop);
          }
        }
      }
    }
  });

  it("transitions no layout property, box-shadow or filter", () => {
    for (const { name, rules } of sheets) {
      for (const rule of rules) {
        if (rule.keyframes) continue;
        for (const [prop, value] of declarations(rule.body)) {
          if (prop === "transition") {
            for (const item of splitTop(value)) {
              const property = item.split(/\s+/)[0];
              if (property === "none") continue;
              expect(property, `${name}: ${rule.selector} transitions ${property}`).not.toMatch(LAYOUT_PROPS);
            }
          } else if (prop === "transition-property") {
            for (const property of splitTop(value)) {
              expect(property, `${name}: ${rule.selector}`).not.toMatch(LAYOUT_PROPS);
            }
          }
        }
      }
    }
  });

  it("uses no grid-rows or height animation for the Details expansion (opacity and transform reveal)", () => {
    const app = css("App.css");
    expect(app).toMatch(/\.ingest-details:not\(\[hidden\]\)\s*\{[^}]*animation:\s*gk-rise/);
    expect(app).not.toMatch(/grid-template-rows\s*:\s*0fr/);
  });

  it("history, drawer, starter and toggle motion run on the tokens", () => {
    expect(css("components/HistoryPanel.css")).toMatch(/history-panel\[data-state="open"\][^{]*\{[^}]*gk-slide-in-left var\(--dur-enter\)/);
    expect(css("components/CommitDrawer.css")).toMatch(/commit-drawer\[data-state="open"\][^{]*\{[^}]*gk-slide-in-right var\(--dur-enter\)/);
    expect(css("components/StarterQuestions.css")).toMatch(/translateY\(-2px\)/);
    expect(css("components/VoiceRepliesToggle.css")).toMatch(/translateX\(14px\)/);
  });
});

// ---------------------------------------------------------------------------
// 86.4 voice card states
// ---------------------------------------------------------------------------

class FakeMediaRecorder {
  static isTypeSupported() {
    return true;
  }
  state: "inactive" | "recording" = "inactive";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: ((e: Event) => void) | null = null;
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.onstop?.();
  }
}

function VoiceCardStub({ status, message }: { status: StatusState; message?: string }) {
  // Mirrors App: data-status on the controls wrapper, StatusIndicator inside it.
  return (
    <div className="voice-panel__controls" data-status={status}>
      <StatusIndicator status={status} message={message} />
    </div>
  );
}

describe("voice card states (86.4)", () => {
  const expected: Array<[StatusState, string]> = [
    ["idle", "idle"],
    ["listening", "recording"],
    ["transcribing", "processing"],
    ["investigating", "processing"],
    ["speaking", "speaking"],
    ["error", "error"],
  ];

  it.each(expected)("renders %s with data-status and the %s class", (status, modifier) => {
    const { container } = render(<VoiceCardStub status={status} message={status === "error" ? "Mic blocked." : undefined} />);
    expect(container.querySelector(".voice-panel__controls")!.getAttribute("data-status")).toBe(status);
    const indicator = container.querySelector(".status-indicator") as HTMLElement;
    expect(indicator.getAttribute("data-status")).toBe(status);
    expect(indicator.classList.contains(`status-indicator--${modifier}`)).toBe(true);

    const shimmer = container.querySelector(".status-indicator__shimmer");
    const wave = container.querySelector(".status-indicator__wave");
    const dot = container.querySelector(".status-indicator__dot");
    expect(Boolean(shimmer)).toBe(status === "transcribing" || status === "investigating");
    expect(Boolean(wave)).toBe(status === "speaking");
    expect(Boolean(dot)).toBe(status !== "idle");
    if (status === "speaking") expect(container.querySelectorAll(".status-indicator__bar").length).toBe(7);
    if (status === "error") expect(container.querySelector(".status-indicator__message")!.textContent).toBe("Mic blocked.");
  });

  it("idle has no running animation element or class", () => {
    const { container } = render(<VoiceCardStub status="idle" />);
    for (const cls of [
      ".status-indicator__shimmer",
      ".status-indicator__wave",
      ".status-indicator__bar",
      ".status-indicator__icon--spin",
      ".status-indicator__dot",
    ]) {
      expect(container.querySelector(cls), cls).toBeNull();
    }
    const mic = render(<MicRecorder onRecordingComplete={() => undefined} />);
    expect(mic.container.querySelector(".mic-recorder__button--recording")).toBeNull();
    expect(mic.container.querySelector(".mic-recorder__pulse")).toBeNull();
    // The base orb rule has no animation: motion only comes from state selectors.
    const base = /\n\.mic-recorder__button\s*\{([^}]*)\}/.exec(css("components/MicRecorder.css"))?.[1] ?? "";
    expect(base).not.toMatch(/animation\s*:/);
  });

  it("the mic shows the recording class and ring only while recording", async () => {
    vi.stubGlobal("MediaRecorder", FakeMediaRecorder);
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) },
    });
    const user = userEvent.setup();
    const { container } = render(<MicRecorder onRecordingComplete={() => undefined} />);
    await user.click(screen.getByRole("button", { name: "Start recording" }));
    await waitFor(() => expect(container.querySelector(".mic-recorder__button--recording")).not.toBeNull());
    expect(container.querySelector(".mic-recorder__pulse")).not.toBeNull();
    await act(async () => {
      await user.click(screen.getByRole("button", { name: "Stop recording" }));
    });
    await waitFor(() => expect(container.querySelector(".mic-recorder__pulse")).toBeNull());
  });

  it("derives every state from the status value, never from a timer, and keeps the speaking bars non-audio-reactive", () => {
    const indicator = readFileSync(join(SRC, "components", "StatusIndicator.tsx"), "utf8");
    expect(indicator).not.toMatch(/setTimeout|setInterval|requestAnimationFrame/);
    expect(indicator).toMatch(/NOT audio-reactive/);
    const mic = readFileSync(join(SRC, "components", "MicRecorder.tsx"), "utf8");
    expect(mic).not.toMatch(/setTimeout|setInterval|AudioContext|AnalyserNode/);
  });

  it("keys the processing visuals to data-status in CSS", () => {
    const micCss = css("components/MicRecorder.css");
    expect(micCss).toMatch(/\[data-status="transcribing"\] \.mic-recorder__button--disabled\s*\{[^}]*mic-breathe/);
    expect(micCss).toMatch(/\[data-status="investigating"\] \.mic-recorder__button::after\s*\{[^}]*mic-arc/);
    const status = css("components/StatusIndicator.css");
    expect(status).toMatch(/\.status-indicator__bar\s*\{[^}]*wave-bar/);
  });

  it("App shows idle data-status on first render", () => {
    render(<App />);
    expect(document.querySelector(".voice-panel__controls")!.getAttribute("data-status")).toBe("idle");
  });
});
