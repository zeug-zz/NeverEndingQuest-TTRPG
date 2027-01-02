// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  isPlayerError,
  isPlayerEvent,
  isPlayerReceipt,
  isPlayerSnapshot,
  PLAYER_PROTOCOL_VERSION,
  type PlayerError,
  type PlayerReceipt,
  type PlayerSnapshot,
  type PlayerSnapshotRequest,
} from "./player-protocol";

export type PlayerConnectionStatus =
  | "logged-out"
  | "authenticating"
  | "hydrating"
  | "connecting"
  | "connected"
  | "disconnected"
  | "logging-out"
  | "reload-required";

export type PlayerStoreState = Readonly<{
  status: PlayerConnectionStatus;
  sessionCsrfToken: string | null;
  snapshot: PlayerSnapshot | null;
  message: string | null;
  lastReceipt: PlayerReceipt | null;
  pendingInput: PendingPlayerInput | null;
  requiresResync: boolean;
  choice: string | null;
  draft: Draft | null;
}>;

type Draft = Readonly<{ characterName: string; text: string }>;

export type PendingPlayerInput = Readonly<{
  requestId: string;
  characterName: string;
  instanceId: string;
  sessionEpoch: string;
  draft: Draft;
  status: "pending" | "uncertain";
}>;

export function chosenCharacter(state: PlayerStoreState): string | null {
  const members = state.snapshot?.projection.party.members ?? [];
  if (members.some((member) => member.name === state.choice)) return state.choice;
  return members.length === 1 ? members[0].name : null;
}

export type SnapshotRequester = (request: PlayerSnapshotRequest) => void;

const RESYNC_ERROR_CODES = new Set([
  "cursor_expired",
  "event_gap",
  "future_cursor",
  "instance_mismatch",
  "invalid_cursor",
  "resync_required",
  "server_instance_changed",
  "session_epoch_changed",
  "session_epoch_mismatch",
]);

export class PlayerStore {
  private currentState: PlayerStoreState = {
    status: "logged-out",
    sessionCsrfToken: null,
    snapshot: null,
    message: null,
    lastReceipt: null,
    pendingInput: null,
    requiresResync: false,
    choice: null,
    draft: null,
  };
  private readonly listeners = new Set<() => void>();
  private snapshotRequester: SnapshotRequester | null = null;
  private snapshotRequestPending = false;

  constructor(rememberedChoice: string | null = null) {
    this.currentState = { ...this.currentState, choice: rememberedChoice };
  }

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  readonly getSnapshot = (): PlayerStoreState => this.currentState;

  chooseCharacter(name: string): boolean {
    if (!this.currentState.snapshot?.projection.party.members.some((member) => member.name === name)) {
      return false;
    }
    this.update({ choice: name });
    return true;
  }

  editDraft(text: string): void {
    const characterName = this.currentState.draft?.characterName ?? chosenCharacter(this.currentState);
    this.update({ draft: text && characterName !== null ? { characterName, text } : null });
  }

  beginAuthentication(): void {
    this.update({ status: "authenticating", message: null });
  }

  beginHydration(sessionCsrfToken: string): void {
    this.snapshotRequestPending = false;
    this.update({
      status: "hydrating",
      sessionCsrfToken,
      snapshot: null,
      message: null,
      lastReceipt: null,
      pendingInput: null,
      requiresResync: false,
    });
  }

  setSnapshotRequester(requester: SnapshotRequester | null): void {
    this.snapshotRequester = requester;
    if (requester !== null && this.snapshotRequestPending) {
      this.dispatchSnapshotRequest();
    }
  }

  acceptSnapshot(payload: unknown): boolean {
    if (!isPlayerSnapshot(payload)) {
      this.requestSnapshot();
      return false;
    }
    this.snapshotRequestPending = false;
    const currentSnapshot = this.currentState.snapshot;
    const pendingInput = this.currentState.pendingInput;
    const identityChanged =
      currentSnapshot !== null &&
      (currentSnapshot.instance_id !== payload.instance_id ||
        currentSnapshot.session_epoch !== payload.session_epoch);
    this.update({
      snapshot: payload,
      status: this.currentState.status === "hydrating" ? "connecting" : this.currentState.status,
      message: null,
      pendingInput:
        pendingInput?.status === "pending" && identityChanged
          ? { ...pendingInput, status: "uncertain" }
          : pendingInput,
      requiresResync: false,
    });
    return true;
  }

  acceptEvent(payload: unknown): boolean {
    if (!isPlayerEvent(payload)) {
      this.requestSnapshot();
      return false;
    }
    const current = this.currentState.snapshot;
    if (current === null) {
      this.requestSnapshot();
      return false;
    }
    if (
      payload.instance_id !== current.instance_id ||
      payload.session_epoch !== current.session_epoch
    ) {
      this.requestSnapshot();
      return false;
    }
    if (payload.event_id <= current.event_cursor) return true;
    if (payload.event_id !== current.event_cursor + 1) {
      this.requestSnapshot();
      return false;
    }
    this.update({
      snapshot: {
        ...current,
        revision: payload.revision,
        event_cursor: payload.event_id,
        projection: payload.projection,
      },
      message: null,
    });
    return true;
  }

  acceptReceipt(payload: unknown): boolean {
    if (!isPlayerReceipt(payload)) {
      this.requestSnapshot();
      return false;
    }
    const pendingInput = this.currentState.pendingInput;
    if (pendingInput === null || pendingInput.requestId !== payload.request_id) {
      return false;
    }
    const snapshot = this.currentState.snapshot;
    if (pendingInput.status === "uncertain" ||
        payload.instance_id !== pendingInput.instanceId || payload.session_epoch !== pendingInput.sessionEpoch ||
        snapshot?.instance_id !== pendingInput.instanceId || snapshot.session_epoch !== pendingInput.sessionEpoch) {
      if (pendingInput.status === "pending") {
        this.update({ pendingInput: { ...pendingInput, status: "uncertain" }, requiresResync: true });
        this.requestSnapshot(true);
      }
      return false;
    }
    const requiresResync =
      this.currentState.requiresResync ||
      payload.status === "stale" ||
      payload.status === "uncertain";
    this.update({
      pendingInput: null,
      lastReceipt: payload,
      requiresResync,
      draft: payload.status === "accepted" && pendingInput.draft === this.currentState.draft
        ? null : this.currentState.draft,
    });
    if (payload.status === "stale" || payload.status === "uncertain") {
      this.requestSnapshot(true);
    }
    return true;
  }

  beginInput(requestId: string, characterName: string): boolean {
    const snapshot = this.currentState.snapshot;
    const existing = this.currentState.pendingInput;
    const draft = this.currentState.draft;
    if (
      this.currentState.status !== "connected" ||
      snapshot === null ||
      this.currentState.requiresResync ||
      existing?.status === "pending" ||
      snapshot.projection.busy === true ||
      chosenCharacter(this.currentState) !== characterName ||
      draft?.characterName !== characterName || !draft.text.trim()
    ) {
      return false;
    }
    this.update({
      pendingInput: {
        requestId,
        characterName,
        instanceId: snapshot.instance_id,
        sessionEpoch: snapshot.session_epoch,
        draft,
        status: "pending",
      },
      lastReceipt: null,
      message: null,
    });
    return true;
  }

  acceptError(payload: unknown): boolean {
    if (!isPlayerError(payload)) {
      this.requestSnapshot();
      return false;
    }
    if (RESYNC_ERROR_CODES.has(payload.code)) {
      this.requestSnapshot();
    }
    this.update({ message: messageForPlayerError(payload) });
    return true;
  }

  requestSnapshot(force = false): boolean {
    if (this.currentState.snapshot === null) return false;
    if (this.snapshotRequestPending && !force) return false;
    this.snapshotRequestPending = true;
    this.dispatchSnapshotRequest();
    return true;
  }

  markConnected(): void {
    if (this.currentState.status === "reload-required") return;
    const reconnecting = this.currentState.status === "disconnected";
    this.update({ status: "connected", message: null, requiresResync: reconnecting || this.currentState.requiresResync });
    this.requestSnapshot(true);
  }

  markDisconnected(message = "Disconnected. Reconnect to load the latest game."): void {
    if (
      this.currentState.status === "reload-required" ||
      this.currentState.status === "logged-out"
    ) {
      return;
    }
    const pendingInput = this.currentState.pendingInput;
    const inputWasPending = pendingInput?.status === "pending";
    this.update({
      status: "disconnected",
      message,
      pendingInput: inputWasPending ? { ...pendingInput, status: "uncertain" } : pendingInput,
      requiresResync: this.currentState.requiresResync || inputWasPending,
    });
  }

  setStatus(status: PlayerConnectionStatus, message: string | null = null): void {
    this.update({ status, message });
  }

  requireReload(message = "This player page needs an update. Reload to continue."): void {
    this.snapshotRequestPending = false;
    const pendingInput = this.currentState.pendingInput;
    const inputWasPending = pendingInput?.status === "pending";
    this.update({
      status: "reload-required",
      message,
      pendingInput: inputWasPending ? { ...pendingInput, status: "uncertain" } : pendingInput,
      requiresResync: this.currentState.requiresResync || inputWasPending,
    });
  }

  logoutComplete(): void {
    this.snapshotRequestPending = false;
    this.snapshotRequester = null;
    this.currentState = {
      status: "logged-out",
      sessionCsrfToken: null,
      snapshot: null,
      message: null,
      lastReceipt: null,
      pendingInput: null,
      requiresResync: false,
      choice: this.currentState.choice,
      draft: null,
    };
    this.notify();
  }

  private dispatchSnapshotRequest(): void {
    const snapshot = this.currentState.snapshot;
    if (snapshot === null || this.snapshotRequester === null) return;
    this.snapshotRequester({
      schema_version: PLAYER_PROTOCOL_VERSION,
      instance_id: snapshot.instance_id,
      session_epoch: snapshot.session_epoch,
    });
  }

  private update(patch: Partial<PlayerStoreState>): void {
    this.currentState = { ...this.currentState, ...patch };
    this.notify();
  }

  private notify(): void {
    for (const listener of this.listeners) listener();
  }
}

function messageForPlayerError(error: PlayerError): string | null {
  if (RESYNC_ERROR_CODES.has(error.code)) return "The latest game changed. Checking it now...";
  if (error.code === "rate_limited") return "Please wait before checking the game again.";
  if (error.code === "snapshot_unavailable") return "The latest game is temporarily unavailable.";
  return null;
}
