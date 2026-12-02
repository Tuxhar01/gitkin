// Task 83.8: active-conversation persistence and credential-free storage.
// Requirements: 78.8, 78.28

import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  appendTurn,
  createConversation,
  deleteConversation,
  getActiveConversationId,
  HISTORY_KEY,
  listConversations,
  renameConversation,
  setActiveConversationId,
  type Conversation,
} from "../history";
import { makeTurn } from "./historyArb";

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.restoreAllMocks();
});

describe("active conversation persistence", () => {
  it("is null when nothing is stored", () => {
    expect(getActiveConversationId("r1")).toBeNull();
  });

  it("makes a new conversation active and remembers it per repo", () => {
    const a = createConversation("r1").value as Conversation;
    const b = createConversation("r2").value as Conversation;
    expect(getActiveConversationId("r1")).toBe(a.id);
    expect(getActiveConversationId("r2")).toBe(b.id);
  });

  it("switches the active conversation and survives a reload (re-read from storage)", () => {
    const a = createConversation("r1").value as Conversation;
    const b = createConversation("r1").value as Conversation;
    expect(getActiveConversationId("r1")).toBe(b.id);
    expect(setActiveConversationId("r1", a.id).ok).toBe(true);
    expect(getActiveConversationId("r1")).toBe(a.id);
  });

  it("rejects an unknown id and an id from another repo", () => {
    const a = createConversation("r1").value as Conversation;
    createConversation("r2");
    expect(setActiveConversationId("r2", a.id).reason).toBe("not_found");
    expect(setActiveConversationId("r1", "missing").ok).toBe(false);
    expect(getActiveConversationId("r1")).toBe(a.id);
  });

  it("clears the active id when that conversation is deleted", () => {
    const a = createConversation("r1").value as Conversation;
    expect(deleteConversation("r1", a.id).ok).toBe(true);
    expect(getActiveConversationId("r1")).toBeNull();
    expect(listConversations("r1")).toEqual([]);
  });

  it("drops a stored active id that points at a missing conversation", () => {
    const a = createConversation("r1").value as Conversation;
    const parsed = JSON.parse(window.localStorage.getItem(HISTORY_KEY) as string);
    parsed.repos.r1.activeConversationId = "ghost";
    window.localStorage.setItem(HISTORY_KEY, JSON.stringify(parsed));
    expect(getActiveConversationId("r1")).toBeNull();
    expect(listConversations("r1")[0].id).toBe(a.id);
  });
});

describe("conversation operations", () => {
  it("titles an untitled conversation from its first question", () => {
    const c = createConversation("r1").value as Conversation;
    expect(c.title).toBe("New conversation");
    appendTurn("r1", c.id, makeTurn("r1", 1, "  why   was auth rewritten? "));
    expect(listConversations("r1")[0].title).toBe("why was auth rewritten?");
  });

  it("renames, ignores empty titles, and ignores a duplicate turnId", () => {
    const c = createConversation("r1").value as Conversation;
    expect(renameConversation("r1", c.id, "  My  title ").value?.title).toBe("My title");
    expect(renameConversation("r1", c.id, "   ").ok).toBe(false);
    appendTurn("r1", c.id, makeTurn("r1", 1));
    appendTurn("r1", c.id, makeTurn("r1", 1));
    expect(listConversations("r1")[0].turns).toHaveLength(1);
  });

  it("writes only on mutations, not on reads", () => {
    const c = createConversation("r1").value as Conversation;
    const spy = vi.spyOn(Storage.prototype, "setItem");
    listConversations("r1");
    getActiveConversationId("r1");
    setActiveConversationId("r1", c.id); // already active: no write
    expect(spy).not.toHaveBeenCalled();
  });
});

describe("credential-free storage", () => {
  it("keeps only known turn fields and no key-like strings", () => {
    const c = createConversation("r1").value as Conversation;
    const dirty = {
      ...makeTurn("r1", 1, "how does login work?"),
      apiKey: "gsk_abcdefghijklmnopqrstuvwxyz0123456789",
      authorization: "Bearer sk-abcdefghijklmnopqrstuvwxyz",
      audio: "blob:http://localhost/abc",
    };
    expect(appendTurn("r1", c.id, dirty).ok).toBe(true);
    const raw = window.localStorage.getItem(HISTORY_KEY) as string;
    expect(raw).not.toMatch(/gsk_[A-Za-z0-9]{10,}/);
    expect(raw).not.toMatch(/sk-[A-Za-z0-9]{10,}/);
    expect(raw).not.toMatch(/Bearer\s/i);
    expect(raw).not.toMatch(/api[_-]?key|authorization|password|secret|token/i);
    expect(raw).not.toMatch(/blob:/);
    expect(Object.keys(listConversations("r1")[0].turns[0]).sort()).toEqual(
      ["answer", "at", "citations", "question", "repoId", "timeline", "turnId"],
    );
  });

  it("refuses non-turn data", () => {
    const c = createConversation("r1").value as Conversation;
    const r = appendTurn("r1", c.id, { token: "x" } as never);
    expect(r.ok).toBe(false);
    expect(r.reason).toBe("invalid");
  });
});
