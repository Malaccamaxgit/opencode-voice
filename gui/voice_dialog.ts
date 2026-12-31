// Asks one permission or form question by voice: announce, listen, match, confirm, reply.
// Anything unclear stays on screen. The core passes in every function that touches its state.
import { STATES } from "./voice_constants.ts";
import { formChoices, permissionRequest, promptStrings } from "./voice_prompts.ts";
import { errorText, shorten } from "./voice_text.ts";

interface PromptDialogCore {
  adapter: VoiceAdapter;
  isVoice(run: number): boolean;
  movedAway(error: unknown): boolean;
  ownerFor(run: number): VoiceOwner;
  promptLanguage(): string;
  rememberLanguage(value: string | undefined): void;
  setPreview(value: string): void;
  setState(next: string, detail?: string): void;
  stopByCommand(run: number): Promise<void>;
  routeStillCurrent(run: number, session: VoiceSession): Promise<boolean>;
  toast(message: string, variant?: string, title?: string): void;
  trace(event: string, value?: string): void;
}

type OptionOutcome = { outcome: "resolved"; option: VoiceOption } | { outcome: "screen" };
type Confirmation = "yes" | "no" | "stop";

function createPromptDialog(core: PromptDialogCore) {
  const {
    adapter,
    isVoice,
    movedAway,
    ownerFor,
    promptLanguage,
    rememberLanguage,
    setPreview,
    setState,
    stopByCommand,
    routeStillCurrent,
    toast,
    trace,
  } = core;

  /** Null when nothing was said, or when the run ended. */
  async function say(run: number, session: VoiceSession, speech: string, language: string): Promise<VoiceSpoken | null> {
    if (!isVoice(run)) return null;
    const spokenLanguage = language === "fr" ? "fr" : "en";
    setState(STATES.SPEAKING, "prompt");
    try {
      // The daemon may have exited while the session was working.
      if (!(await adapter.ensureDaemon())) return null;
      if (!isVoice(run) || !(await routeStillCurrent(run, session))) return null;
      const spoken = await adapter.speak(speech, spokenLanguage, ownerFor(run));
      if (!isVoice(run)) return null;
      if (spoken && spoken.error) throw new Error(spoken.error);
      if (spoken && spoken.output_warning) {
        toast(`Audio output: ${shorten(spoken.output_warning, 140)}`, "warning", "Voice");
      }
      return spoken || {};
    } catch (error) {
      if (isVoice(run) && !movedAway(error)) trace("prompt-speak-fail", errorText(error));
      return null;
    }
  }

  async function hear(run: number, session: VoiceSession, listeningDetail: string): Promise<VoiceHeard | null> {
    if (!isVoice(run)) return null;
    setState(STATES.LISTENING, listeningDetail || "answer the prompt");
    try {
      const heard = await adapter.listen(ownerFor(run), { wakeGate: false });
      if (!isVoice(run)) return null;
      if (!heard || heard.cancelled) {
        if (heard && heard.taken_over) movedAway({ code: "not_owner" });
        return null;
      }
      if (heard.error) {
        trace("prompt-listen-error", errorText(heard.error));
        return null;
      }
      if (heard.text) {
        rememberLanguage(heard.language);
        // A bare "stop" still means deny in a permission dialog. Only an explicit phrase exits.
        if (heard.command === "stop" && heard.command_explicit === true) {
          await stopByCommand(run);
          return null;
        }
        setPreview(heard.text);
        trace("prompt-answer-heard", `chars=${heard.text.length} language=${heard.language || ""}`);
        return heard;
      }
      return null;
    } catch (error) {
      if (isVoice(run) && !movedAway(error)) trace("prompt-listen-fail", errorText(error));
      return null;
    }
  }

  async function announceScreenFallback(run: number, session: VoiceSession): Promise<string> {
    if (!isVoice(run)) return "screen";
    const language = promptLanguage();
    try {
      const spoken = await adapter.speak(promptStrings(language).screen, language, ownerFor(run));
      if (spoken && spoken.error) trace("fallback-speak-error", spoken.error);
    } catch (error) {
      if (isVoice(run)) trace("fallback-speak-fail", errorText(error));
    }
    return "screen";
  }

  async function leaveOnScreen(run: number, session: VoiceSession): Promise<string> {
    await announceScreenFallback(run, session);
    if (isVoice(run)) setState(STATES.PAUSED, "answer on screen or press the key to exit");
    return "screen";
  }

  async function heardYes(run: number, session: VoiceSession, speech: string, language: string): Promise<Confirmation> {
    const spoken = await say(run, session, speech, language);
    if (!spoken || spoken.verbatim !== true || !isVoice(run)) return "no";
    const confirmation = await hear(run, session, promptStrings(language).confirmDetail);
    if (!confirmation || !isVoice(run)) return "no";
    if (confirmation.command === "stop") return "stop";
    if (confirmation.uncertain !== false) return "no";
    try {
      const reply = await adapter.match("confirm", String(confirmation.text || ""), null);
      return Boolean(reply) && reply.answer === "yes" && isVoice(run) ? "yes" : "no";
    } catch (error) {
      if (isVoice(run)) trace("confirm-fail", errorText(error));
      return "no";
    }
  }

  // Reads back the full uncertain transcript. Only a certain yes after verbatim speech sends it.
  async function confirmTranscript(transcript: string, run: number, session: VoiceSession): Promise<boolean> {
    const language = promptLanguage();
    return (await heardYes(run, session, promptStrings(language).unsure(transcript), language)) === "yes";
  }

  async function chooseFromOptions(
    options: VoiceOption[],
    speech: string,
    kindLabel: string,
    run: number,
    session: VoiceSession,
    language: string,
    // Offered instead when the voice did not read the whole request.
    partial: { whole: boolean; options: VoiceOption[]; speech: string } | null = null,
    stopDeny: VoiceOption | null = null,
  ): Promise<OptionOutcome> {
    const texts = promptStrings(language);
    const detail = kindLabel === "question" ? texts.questionDetail : kindLabel === "permission" ? texts.permissionDetail : kindLabel;
    const spoken = await say(run, session, speech, language);
    if (!spoken) return { outcome: "screen" };
    // Only an explicit true from the daemon counts as read in full.
    if (partial && !(partial.whole && spoken.verbatim === true)) {
      trace("permission-not-read-in-full", "");
      options = partial.options;
      const fallback = await say(run, session, partial.speech, language);
      if (!fallback || fallback.verbatim !== true) return { outcome: "screen" };
    } else if (!partial && spoken.verbatim !== true) {
      return { outcome: "screen" };
    }
    const transcript = await hear(run, session, detail);
    if (!transcript || !isVoice(run)) return { outcome: "screen" };
    if (transcript.command === "stop") {
      return stopDeny ? { outcome: "resolved", option: stopDeny } : { outcome: "screen" };
    }
    if (transcript.uncertain !== false) return { outcome: "screen" };
    let match: VoiceOption | null | undefined = null;
    try {
      const reply = await adapter.match("option", String(transcript.text || ""), options);
      match = reply ? reply.matched : null;
    } catch (error) {
      if (isVoice(run)) trace("match-fail", errorText(error));
    }
    if (!match || !isVoice(run)) return { outcome: "screen" };
    const confirmation = await heardYes(run, session, texts.selected(match.label), language);
    if (confirmation === "stop" && stopDeny) return { outcome: "resolved", option: stopDeny };
    if (confirmation !== "yes") return { outcome: "screen" };
    return { outcome: "resolved", option: match };
  }

  async function handlePermission(data: VoicePermission, session: VoiceSession, run: number): Promise<string> {
    const language = promptLanguage();
    const texts = promptStrings(language);
    const decisions: VoiceOption[] = [
      {
        label: texts.allowOnce,
        value: "once",
        aliases: ["allow", "yes", "approve", "accept", "autoriser", "oui"],
      },
    ];
    if (Array.isArray(data.save) && data.save.length > 0) {
      decisions.push({
        label: texts.always,
        value: "always",
        aliases: ["always allow", "every time", "toujours", "chaque fois"],
      });
    }
    const deny: VoiceOption = {
      label: texts.deny,
      value: "reject",
      aliases: ["deny", "no", "reject", "cancel", "refuser", "non", "annuler"],
    };
    decisions.push(deny);
    const request = permissionRequest(data, language);
    const speech = `${request.speech} ${texts.options}: ${decisions.map((item) => item.label).join(", ")}.`;
    // Nobody may approve by voice what the voice did not read. Deny stays possible.
    const result = await chooseFromOptions(
      decisions,
      speech,
      "permission",
      run,
      session,
      language,
      {
        whole: request.whole,
        options: [deny],
        speech: texts.denyOnly,
      },
      deny,
    );
    if (!isVoice(run)) return "stopped";
    if (result.outcome !== "resolved") return leaveOnScreen(run, session);
    if (!(await routeStillCurrent(run, session))) return "stopped";
    try {
      await adapter.replyPermission(session, data, result.option.value as VoiceDecision);
      if (!isVoice(run)) return "stopped";
      trace("permission-replied", `${data.id} -> ${result.option.value}`);
      toast(`Permission: ${result.option.label}`, "success", "Voice");
      setState(STATES.THINKING, "permission answered");
      return "resolved";
    } catch (error) {
      if (!isVoice(run)) return "stopped";
      trace("permission-reply-fail", errorText(error));
      toast(`Could not answer permission: ${shorten(errorText(error), 140)}`, "error", "Voice");
      return leaveOnScreen(run, session);
    }
  }

  async function handleForm(form: VoiceForm, session: VoiceSession, run: number): Promise<string> {
    const language = promptLanguage();
    const spec = formChoices(form, language);
    if (!spec) return leaveOnScreen(run, session);
    const result = await chooseFromOptions(spec.options, spec.speech, "question", run, session, language);
    if (!isVoice(run)) return "stopped";
    if (result.outcome !== "resolved") return leaveOnScreen(run, session);
    if (!(await routeStillCurrent(run, session))) return "stopped";
    try {
      await adapter.replyForm(session, form, spec.field.key, result.option.value);
      if (!isVoice(run)) return "stopped";
      trace("form-replied", String(form.id || ""));
      toast(`Answered: ${result.option.label}`, "success", "Voice");
      setState(STATES.THINKING, "question answered");
      return "resolved";
    } catch (error) {
      if (!isVoice(run)) return "stopped";
      trace("form-reply-fail", errorText(error));
      toast(`Could not answer question: ${shorten(errorText(error), 140)}`, "error", "Voice");
      return leaveOnScreen(run, session);
    }
  }

  return { confirmTranscript, handlePermission, handleForm };
}

export { createPromptDialog };
