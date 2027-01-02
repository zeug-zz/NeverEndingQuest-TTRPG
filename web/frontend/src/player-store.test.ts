// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { describe, expect, it, vi } from "vitest";
import { chosenCharacter, PlayerStore } from "./player-store";
import type { PlayerEvent, PlayerSnapshot } from "./player-protocol";

const INSTANCE_ID = "I".repeat(32);
const SESSION_EPOCH = "E".repeat(32);

function snapshot(eventCursor = 0): PlayerSnapshot {
  return {
    schema_version: 2,
    instance_id: INSTANCE_ID,
    session_epoch: SESSION_EPOCH,
    revision: 1,
    event_cursor: eventCursor,
    projection: {
      party: {
        members: [{ name: "Acheron" }],
        active_character: "Acheron",
        active_character_revision: 0,
        world: {},
      },
      transcript: { available: true, messages: [] },
    },
  };
}

function event(eventId: number, name: string): PlayerEvent {
  return {
    schema_version: 2,
    instance_id: INSTANCE_ID,
    session_epoch: SESSION_EPOCH,
    event_id: eventId,
    revision: eventId + 1,
    type: "projection.updated",
    projection: {
      party: {
        members: [{ name }],
        active_character: name,
        active_character_revision: eventId,
        world: {},
      },
      transcript: { available: true, messages: [] },
    },
  };
}

function hydratedStore(): PlayerStore {
  const store = new PlayerStore();
  store.beginHydration("S".repeat(43));
  expect(store.acceptSnapshot(snapshot())).toBe(true);
  return store;
}

describe("PlayerStore ordered cache", () => {
  it("applies contiguous events in cursor order and suppresses duplicates", () => {
    const store = hydratedStore();
    expect(store.acceptEvent(event(1, "Merisiel"))).toBe(true);
    expect(store.acceptEvent(event(2, "Acheron"))).toBe(true);
    expect(store.acceptEvent(event(1, "Merisiel"))).toBe(true);
    expect(store.getSnapshot().snapshot?.event_cursor).toBe(2);
    expect(store.getSnapshot().snapshot?.projection.party.active_character).toBe("Acheron");
  });

  it("requests a snapshot on a cursor gap and does not guess the missing update", () => {
    const store = hydratedStore();
    const requestSnapshot = vi.fn();
    store.setSnapshotRequester(requestSnapshot);

    expect(store.acceptEvent(event(2, "Merisiel"))).toBe(false);
    expect(store.getSnapshot().snapshot?.event_cursor).toBe(0);
    expect(store.getSnapshot().snapshot?.projection.party.active_character).toBe("Acheron");
    expect(requestSnapshot).toHaveBeenCalledWith({
      schema_version: 2,
      instance_id: INSTANCE_ID,
      session_epoch: SESSION_EPOCH,
    });
    expect(store.acceptEvent(event(3, "Merisiel"))).toBe(false);
    expect(requestSnapshot).toHaveBeenCalledTimes(1);

    expect(store.acceptSnapshot(snapshot(2))).toBe(true);
    expect(store.acceptEvent(event(3, "Merisiel"))).toBe(true);
    expect(store.getSnapshot().snapshot?.event_cursor).toBe(3);
  });

  it("requests resynchronization for malformed events and changed identities", () => {
    const store = hydratedStore();
    const requestSnapshot = vi.fn();
    store.setSnapshotRequester(requestSnapshot);

    expect(store.acceptEvent({ ...event(1, "Merisiel"), host_route: "/admin" })).toBe(false);
    expect(store.acceptEvent({ ...event(1, "Merisiel"), instance_id: "X".repeat(32) })).toBe(false);
    expect(requestSnapshot).toHaveBeenCalledTimes(1);

    store.acceptSnapshot(snapshot());
    expect(store.acceptError({ schema_version: 2, code: "session_epoch_changed" })).toBe(true);
    expect(requestSnapshot).toHaveBeenCalledTimes(2);
  });

  it("binds receipts only to the in-flight request ID and resyncs stale outcomes", () => {
    const store = hydratedStore();
    const requestSnapshot = vi.fn();
    store.setSnapshotRequester(requestSnapshot);
    store.markConnected();
    store.editDraft("Move north.");
    expect(store.beginInput("request-1", "Acheron")).toBe(true);
    expect(store.getSnapshot().pendingInput).toEqual({
      requestId: "request-1",
      characterName: "Acheron",
      instanceId: INSTANCE_ID,
      sessionEpoch: SESSION_EPOCH,
      draft: { characterName: "Acheron", text: "Move north." },
      status: "pending",
    });
    expect(store.beginInput("request-2", "Acheron")).toBe(false);

    expect(store.acceptReceipt({
      schema_version: 2,
      instance_id: INSTANCE_ID,
      session_epoch: SESSION_EPOCH,
      request_id: "unknown-request",
      status: "accepted",
    })).toBe(false);
    expect(store.getSnapshot().pendingInput?.requestId).toBe("request-1");
    expect(store.getSnapshot().lastReceipt).toBeNull();

    expect(store.acceptReceipt({
      schema_version: 2,
      instance_id: INSTANCE_ID,
      session_epoch: SESSION_EPOCH,
      request_id: "request-1",
      status: "stale",
    })).toBe(true);
    expect(store.getSnapshot().pendingInput).toBeNull();
    expect(store.getSnapshot().lastReceipt?.status).toBe("stale");
    expect(store.getSnapshot().requiresResync).toBe(true);
    expect(requestSnapshot).toHaveBeenCalledTimes(2);
    expect(store.beginInput("request-2", "Acheron")).toBe(false);

    expect(store.acceptSnapshot(snapshot())).toBe(true);
    expect(store.getSnapshot().requiresResync).toBe(false);
  });

  it("marks a disconnected in-flight input uncertain and allows new work only after a snapshot", () => {
    const store = hydratedStore();
    const requestSnapshot = vi.fn();
    store.setSnapshotRequester(requestSnapshot);
    store.markConnected();
    store.editDraft("Move north.");
    expect(store.beginInput("request-1", "Acheron")).toBe(true);

    store.markDisconnected();
    expect(store.getSnapshot().pendingInput?.status).toBe("uncertain");
    expect(store.getSnapshot().requiresResync).toBe(true);
    expect(store.beginInput("request-2", "Acheron")).toBe(false);

    store.markConnected();
    expect(store.getSnapshot().pendingInput?.requestId).toBe("request-1");
    expect(requestSnapshot).toHaveBeenCalledTimes(2);
    store.acceptSnapshot(snapshot());
    expect(store.getSnapshot().requiresResync).toBe(false);
    expect(store.beginInput("request-2", "Acheron")).toBe(true);
    expect(store.getSnapshot().pendingInput?.requestId).toBe("request-2");
  });

  it("rejects v1 and keeps independent choices and drafts across an instance change", () => {
    const base = snapshot();
    const initial = { ...base, projection: { ...base.projection,
      party: { ...base.projection.party, members: [{ name: "Acheron" }, { name: "Merisiel" }] },
    } };
    const first = new PlayerStore("Acheron");
    const second = new PlayerStore("Merisiel");
    first.beginHydration("S".repeat(43));
    second.beginHydration("T".repeat(43));
    expect(first.acceptSnapshot({ ...initial, schema_version: 1 })).toBe(false);
    for (const store of [first, second]) {
      expect(store.acceptSnapshot(initial)).toBe(true);
      store.markConnected();
      store.editDraft("I listen.");
      store.markDisconnected();
      store.markConnected();
      expect(store.acceptSnapshot({ ...initial, instance_id: "X".repeat(32) })).toBe(true);
    }
    expect(chosenCharacter(first.getSnapshot())).toBe("Acheron");
    expect(chosenCharacter(second.getSnapshot())).toBe("Merisiel");
    expect(first.getSnapshot().draft?.characterName).toBe("Acheron");
    expect(second.getSnapshot().draft?.characterName).toBe("Merisiel");
    first.logoutComplete();
    expect(first.getSnapshot().draft).toBeNull();
    expect(second.getSnapshot().draft?.text).toBe("I listen.");
  });

  it("does not retarget a removed member's draft or clear it on a foreign receipt", () => {
    const store = hydratedStore();
    store.markConnected();
    store.editDraft("I listen.");
    expect(store.beginInput("request-1", "Acheron")).toBe(true);
    expect(store.acceptReceipt({
      schema_version: 2, instance_id: "X".repeat(32), session_epoch: SESSION_EPOCH,
      request_id: "request-1", status: "accepted",
    })).toBe(false);
    expect(store.getSnapshot().requiresResync).toBe(true);
    expect(store.acceptEvent(event(1, "Merisiel"))).toBe(true);
    expect(store.acceptSnapshot({ ...snapshot(1), projection: event(1, "Merisiel").projection })).toBe(true);
    expect(chosenCharacter(store.getSnapshot())).toBe("Merisiel");
    expect(store.beginInput("request-2", "Merisiel")).toBe(false);
    expect(store.getSnapshot().draft).toEqual({ characterName: "Acheron", text: "I listen." });
  });
});
