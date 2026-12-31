// Dictation: record one utterance, then review it. It never speaks and never follows a stop command.
import { STATES } from "./voice_constants.ts";
import { errorText, shorten } from "./voice_text.ts";

interface DictationCore {
  adapter: VoiceAdapter;
  bindSession(session: VoiceSession, sessionId: string): void;
  finishDictation(run: number): void;
  isCurrent(run: number): boolean;
  ownerFor(run: number): VoiceOwner;
  setState(next: string, detail?: string): void;
  stop(reason: string): void;
  toast(message: string, variant?: string, title?: string): void;
  trace(event: string, value?: string): void;
}

function createDictation(core: DictationCore) {
  const { adapter, bindSession, finishDictation, isCurrent, ownerFor, setState, stop, toast, trace } = core;

  async function clearPending(run: number, session: VoiceSession): Promise<void> {
    try {
      await adapter.clearPendingDraft?.(session);
    } catch (error) {
      if (isCurrent(run)) trace("dictate-draft-clear-fail", errorText(error));
    }
  }

  // One owner for review, route checks, delivery, and the final single draft store.
  async function reviewAndDeliver(
    run: number,
    session: VoiceSession,
    initialText: string,
    fromPending: boolean,
  ): Promise<void> {
    let transcript = initialText;
    let delivered = false;
    setState(STATES.REVIEWING, "dictation");
    try {
      let reviewed: VoiceReview | undefined;
      try {
        reviewed = await adapter.reviewDictation(transcript, session);
      } catch (error) {
        if (isCurrent(run)) {
          trace("dictate-review-fail", errorText(error));
          toast(`Dictation failed: ${shorten(errorText(error), 140)}`, "error", "Voice dictation");
        }
        return;
      }
      const edited = reviewed && reviewed.action === "send" && typeof reviewed.text === "string" ? reviewed.text.trim() : "";
      if (edited) transcript = edited;
      if (!isCurrent(run)) return;
      if (edited) {
        if (!(await routeStillCurrentDictation(run, session))) return;
        try {
          await adapter.sendDictation(session, transcript);
          delivered = true;
          if (fromPending) await clearPending(run, session);
          if (isCurrent(run)) toast("Sent to the current session.", "success", "Voice dictation");
        } catch (error) {
          if (isCurrent(run)) {
            toast(`Send failed: ${shorten(errorText(error), 140)}`, "error", "Voice dictation");
          }
        }
      } else if (reviewed && (reviewed.action === "done" || reviewed.action === "inserted")) {
        delivered = true;
        if (fromPending) await clearPending(run, session);
      }
    } finally {
      if (!delivered) {
        if (fromPending) await clearPending(run, session);
        try {
          await adapter.keepDraft?.(session, transcript);
        } catch (draftError) {
          trace("dictate-draft-save-fail", errorText(draftError));
        }
      }
      finishDictation(run);
    }
  }

  async function runDictation(run: number, sessionHint?: string): Promise<void> {
    let session: VoiceSession;
    try {
      session = await adapter.ensureSession(sessionHint);
    } catch (error) {
      if (isCurrent(run)) {
        trace("dictate-session-fail", errorText(error));
        toast(`Could not create or open a session: ${shorten(errorText(error), 140)}`, "error", "Voice dictation");
      }
      finishDictation(run);
      return;
    }
    if (!isCurrent(run)) return;
    const sessionId = adapter.sessionId(session);
    if (!sessionId) {
      if (isCurrent(run)) toast("Could not create or open a session.", "error", "Voice dictation");
      finishDictation(run);
      return;
    }
    bindSession(session, sessionId);
    trace("dictate-start", sessionId);
    if (!(await routeStillCurrentDictation(run, session))) return;

    let pending: string | undefined;
    try {
      pending = await adapter.readPendingDraft?.(session);
    } catch (error) {
      if (isCurrent(run)) {
        trace("dictate-draft-fail", errorText(error));
        toast(`Draft failed: ${shorten(errorText(error), 140)}`, "error", "Voice dictation");
      }
      finishDictation(run);
      return;
    }
    if (!isCurrent(run)) return;
    if (pending !== undefined) {
      await reviewAndDeliver(run, session, pending, true);
      return;
    }

    setState(STATES.STARTING, "loading voice daemon");
    let ready = false;
    try {
      ready = await adapter.ensureDaemon();
    } catch (error) {
      if (isCurrent(run)) {
        trace("dictate-daemon-fail", errorText(error));
        toast(`Voice daemon error: ${shorten(errorText(error), 140)}`, "error", "Voice");
      }
    }
    if (!isCurrent(run)) return;
    if (!ready) {
      finishDictation(run);
      return;
    }
    setState(STATES.LISTENING, "dictating");
    let heard: VoiceHeard;
    try {
      await adapter.claimDaemon?.(ownerFor(run));
      heard = await adapter.listen(ownerFor(run), { wakeGate: false });
    } catch (error) {
      if (isCurrent(run)) {
        trace("dictate-error", errorText(error));
        toast(`Dictation failed: ${shorten(errorText(error), 140)}`, "error", "Voice dictation");
      }
      finishDictation(run);
      return;
    }
    if (!isCurrent(run)) return;
    if (!heard || heard.cancelled) {
      finishDictation(run);
      return;
    }
    if (heard.error) {
      trace("dictate-error", errorText(heard.error));
      toast(`Dictation failed: ${shorten(errorText(heard.error), 140)}`, "error", "Voice dictation");
      finishDictation(run);
      return;
    }
    if (!heard.text) {
      const why = heard.dropped || heard.reason || "no speech";
      toast(`Did not catch that (${why}).`, "warning", "Voice dictation");
      finishDictation(run);
      return;
    }
    trace("dictate", `chars=${String(heard.text).length}`);
    await reviewAndDeliver(run, session, String(heard.text), false);
  }

  async function routeStillCurrentDictation(run: number, session: VoiceSession): Promise<boolean> {
    if (typeof adapter.isRouteCurrent !== "function") return false;
    let current = false;
    try {
      current = (await adapter.isRouteCurrent(session)) === true;
    } catch (error) {
      if (isCurrent(run)) trace("route-check-fail", errorText(error));
      current = false;
    }
    if (!isCurrent(run)) return false;
    if (!current) {
      toast("The active session changed. Run /dictate again.", "warning", "Voice dictation");
      stop("route-changed");
      return false;
    }
    return true;
  }

  return { runDictation };
}

export { createDictation };
