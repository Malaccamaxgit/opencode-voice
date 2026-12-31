// Shared pass-through voice adapter functions for both shells.
// No host API, no state: the shell supplies the client and generateText.
import type { VoiceClient } from "./voice_client.ts";
import { ownerFields, speechRewritePrompt } from "./voice_text.ts";

type GenerateText = (session: VoiceSession, prompt: string, traceTokensOnEmpty?: boolean) => Promise<string>;

function createVoiceAdapter(client: VoiceClient, generateText: GenerateText) {
  return {
    sessionId: (session: VoiceSession) => (session && session.id ? session.id : ""),
    shouldAutoSend: () => client.shouldAutoSend(),
    shouldRewriteSpeech: () => client.shouldRewriteSpeech(),
    rewriteSpeech: (session: VoiceSession, text: string) => generateText(session, speechRewritePrompt(text), true),
    setup: {
      readConfig: () => client.readConfig(3000),
      saveConfig: (patch: Partial<VoiceConfig>) => client.saveConfig(patch),
      saveStartupConfig: (patch: Partial<VoiceConfig>) => client.saveStartupConfig(patch),
      saveConfigTransaction: (live: Partial<VoiceConfig>, startup: Partial<VoiceConfig>) =>
        client.saveConfigTransaction(live, startup),
      readDevices: () => client.readDevices(),
      readVoices: () => client.readVoices(),
      readEngines: () => client.readEngines(),
      readHealth: () => client.healthCheck(3000),
      generate: (session: VoiceSession, prompt: string) => generateText(session, prompt, false),
    },
    shouldStopForLock: () => client.shouldStopForLock(),
    voiceModeTimeoutMinutes: () => client.voiceModeTimeoutMinutes(),
    beep: (owner: VoiceOwner) => client.beep(ownerFields(owner)),
    listen: (owner: VoiceOwner, options?: VoiceListenOptions) => client.listen(ownerFields(owner), options),
    speak: (
      text: string,
      language: string | undefined,
      owner: VoiceOwner,
      watchStop?: boolean,
      overrides?: Partial<VoiceConfig>,
    ) => client.speak(text, language, ownerFields(owner), watchStop, overrides),
    match: (mode: "option" | "confirm" | "exact", transcript: string, options: VoiceOption[] | null) =>
      client.match(mode, transcript, options),
    beginTurn: (session: VoiceSession, turn: VoiceTurn) => client.beginTurn(session, turn),
    fetchAnswer: (session: VoiceSession, turn: VoiceTurn) => client.fetchAnswer(session, turn),
    reconcileTurn: (session: VoiceSession, turn: VoiceTurn) => client.reconcileTurn(session, turn),
    claimDaemon: (owner: VoiceOwner) => client.claim(ownerFields(owner)),
    hushDaemon: (owner: VoiceOwner) => client.hush(ownerFields(owner)).catch(() => {}),
    releaseDaemon: (owner: VoiceOwner) => client.release(ownerFields(owner)).catch(() => {}),
  };
}

export { createVoiceAdapter };
