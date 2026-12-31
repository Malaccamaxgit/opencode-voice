// OpenCode session events reduced to the kinds a voice turn uses.
/** A host event before reduction. Every field is checked before use. */
interface RawEvent {
  kind?: unknown;
  type?: unknown;
  data?: (VoicePermission & VoiceForm & { form?: VoiceForm; error?: unknown; reason?: string }) | null;
}

function normalizeEvent(raw: unknown): VoiceEvent | null {
  if (!raw || typeof raw !== "object") return null;
  if ((raw as RawEvent).kind) return raw as VoiceEvent;
  const type = String((raw as RawEvent).type || "");
  const data: NonNullable<RawEvent["data"]> =
    (raw as RawEvent).data && typeof (raw as RawEvent).data === "object" ? (raw as RawEvent).data! : {};
  if (type === "permission.asked") {
    return { kind: "permission", sessionID: data.sessionID || "", data };
  }
  if (type === "form.created") {
    const form = data.form && typeof data.form === "object" ? data.form : data;
    return { kind: "form", sessionID: form.sessionID || data.sessionID || "", form };
  }
  if (type === "session.execution.succeeded") {
    return { kind: "succeeded", sessionID: data.sessionID || "" };
  }
  if (type === "session.execution.failed") {
    return { kind: "failed", sessionID: data.sessionID || "", error: data.error };
  }
  if (type === "session.execution.interrupted") {
    return { kind: "interrupted", sessionID: data.sessionID || "", reason: data.reason || "" };
  }
  if (type === "session.idle") {
    return { kind: "idle", sessionID: data.sessionID || "" };
  }
  return null;
}

export { normalizeEvent };
