// Contracts between the voice core, the daemon client and both shells. Types only.
// Ambient on purpose: the Desktop loader never has to resolve a type import.

/** Identifies one voice run of one window. */
interface VoiceOwner {
  clientId: string;
  generation: number;
}

/** What both hosts have in a session. The core only passes it back to the adapter. */
interface VoiceSession {
  id: string;
  /** Desktop only: the server that owns the session. */
  serverId?: string;
  /** Desktop only: its workspace folder. */
  directory?: string;
}

/** The fields read from a caught value. A caught value can be anything, so all are optional. */
type VoiceError = { message?: string; code?: string; status?: number } | null | undefined;

type VoiceVariant = "info" | "success" | "warning" | "error";

type VoiceDecision = "once" | "always" | "reject";

/** An answer to one form field. */
type VoiceValue = string | boolean | string[];

/** A permission request, as far as voice reads it. */
interface VoicePermission {
  id?: string;
  sessionID?: string;
  action?: string;
  message?: string;
  resources?: readonly string[];
  save?: readonly string[];
  /** Extra request details from opencode. Never traced by value. */
  metadata?: Readonly<Record<string, unknown>>;
}

interface VoiceFormField {
  key: string;
  type: string;
  title?: string;
  description?: string;
  hidden?: boolean;
  maxItems?: number;
  options?: ReadonlyArray<{ label: string; value: string; description?: string }>;
}

interface VoiceForm {
  id?: string;
  sessionID?: string;
  title?: string;
  fields?: readonly VoiceFormField[];
}

/** A session message, as far as answer selection reads it. */
interface VoiceMessage {
  id?: string;
  type?: string;
  text?: string;
  finish?: string;
  error?: unknown;
  content?: ReadonlyArray<{ type?: string; text?: string }>;
}

/** GET /config. The daemon keeps unknown keys in config.json, but this reply does not return them. */
interface VoiceConfig {
  [key: string]: unknown;
  inputDevice?: string;
  outputDevice?: string;
  audioSetup?: "auto" | "headphones" | "speakers";
  wakeWordEnabled?: boolean;
  wakeWord?: string;
  languages?: string[];
  spokenLanguages?: string[];
  sttEngine?: string;
  ttsEngine?: string;
  speed?: number;
  autoSend?: boolean;
  speechRewrite?: boolean;
  stopWhileSpeaking?: boolean;
  stopOnLock?: boolean;
  beepOnStart?: boolean;
  voiceModeTimeoutMinutes?: number;
  silenceMs?: number;
}

interface VoiceConfigReply {
  config?: VoiceConfig;
  restart_required?: boolean;
}

/** GET /health. */
interface VoiceHealth {
  ok: boolean;
  protocol: number;
  ready: boolean;
  version?: string;
  stt_model?: string;
  stt_device?: string;
  stt_compute?: string;
  stt_warning?: string | null;
  stt_error?: string | null;
  stt_engine?: string;
  stt_language_id?: string;
  stt_engines?: string[];
  tts_engine?: string | null;
  tts_device?: string;
  tts_warning?: string | null;
  tts_error?: string | null;
  tts_ready?: boolean;
  owner_state?: string;
  active_owner?: VoiceOwner | null;
  last_input_device?: string;
  last_output_device?: string;
  last_output_fallback?: boolean;
  workstation_locked?: boolean | null;
  last_error?: string | null;
  log_path?: string;
  log_bytes?: number;
}

interface VoiceDevice {
  name: string;
  hostApi?: string;
  default?: boolean;
}

/** GET /devices. */
interface VoiceDevices {
  inputs?: VoiceDevice[];
  outputs?: VoiceDevice[];
  effectiveSetup?: "headphones" | "speakers";
}

/** GET /voices. */
interface VoiceCatalogue {
  engine?: string;
  voicesByLanguage?: Record<
    string,
    Array<{ value: string; label: string; name?: string; gender?: "female" | "male"; wakeAliases?: string[] }>
  >;
  configKeysByLanguage?: Record<string, string>;
  defaults?: Record<string, string>;
}

/** One engine choice in GET /engines. */
interface EngineOption {
  id: string;
  label: string;
  licence: string;
  installed: boolean;
  languages?: string[];
  ask: Record<string, string>;
  help: Record<string, string>;
  recap: Record<string, string>;
  option: Record<string, string>;
  aliases: Record<string, string[]>;
}

/** One catalogue setting in GET /engines. */
interface EngineSetting {
  key: string;
  component: string;
  engine: string;
  default: string;
  startupOnly: boolean;
  language: string | null;
  choices: Array<{ value: string; label: Record<string, string> }>;
  label: Record<string, string>;
  hint: Record<string, string>;
}

/** GET /engines. Static catalogue data with no model wait, path, or hash. */
interface EngineCatalogue {
  stt: { active: string; configured: string; engines: EngineOption[] };
  tts: { active: string; configured: string; engines: EngineOption[] };
  settings: EngineSetting[];
}

/** POST /listen result. */
interface VoiceHeard {
  text?: string;
  language?: string;
  /** "stop" when the whole utterance is a stop command. */
  command?: string;
  command_explicit?: boolean;
  /** The recognizer guessed at least one word. */
  uncertain?: boolean;
  cancelled?: boolean;
  taken_over?: boolean;
  dropped?: string | null;
  /** True when the wake phrase matched and the next utterance is the command. */
  wake?: boolean;
  reason?: string;
  error?: string;
  /** A native inference worker was lost or timed out. Do not retry automatically. */
  fatal?: boolean;
  listen_ms?: number;
  transcribe_ms?: number;
  input_device?: string;
  overflows?: number;
}

/** How one listen differs from an ordinary one. */
interface VoiceListenOptions {
  /** False hears the user without the wake phrase. Used for answers and dictation. */
  wakeGate?: boolean;
  /** How long to wait for speech before a no-speech result. 5000 to 60000. */
  startTimeoutMs?: number;
  /** Trial settings for this request only. Never saved. */
  overrides?: Partial<VoiceConfig>;
}

type SetupLanguage = "fr" | "en";
type SetupStepId = "sound" | "main" | "voice" | "pace" | "activation" | "sending" | "extras";
type SetupPatch = Partial<VoiceConfig>;

type SetupReply =
  | { kind: "navigate"; to: "repeat" | "back" | "skip" | "help" | "cancel" | "finish" }
  | { kind: "yes" }
  | { kind: "no"; patch: SetupPatch }
  | { kind: "patch"; patch: SetupPatch }
  | { kind: "choice"; option: VoiceOption }
  | { kind: "answer"; text: string }
  | { kind: "unclear" };

/** What a shell gives setup. An absent adapter.setup means the command reports it is unavailable. */
interface VoiceSetupHost {
  readConfig(): Promise<VoiceConfig>;
  saveConfig(patch: Partial<VoiceConfig>): Promise<VoiceConfig>;
  saveStartupConfig?(patch: Partial<VoiceConfig>): Promise<VoiceConfig>;
  saveConfigTransaction?(live: Partial<VoiceConfig>, startup: Partial<VoiceConfig>): Promise<VoiceConfigReply>;
  readDevices(): Promise<VoiceDevices>;
  readVoices(): Promise<VoiceCatalogue>;
  readEngines?(): Promise<EngineCatalogue>;
  readHealth?(): Promise<VoiceHealth | null>;
  /** One stateless call to the session model. */
  generate?(session: VoiceSession, prompt: string): Promise<string>;
}

/** POST /beep result. */
interface VoiceBeep {
  played?: boolean;
  skipped?: boolean;
  beep_ms?: number;
  output_device?: string;
  output_fallback?: boolean;
  output_warning?: string;
  error?: string;
}

/** POST /speak result. */
interface VoiceSpoken {
  engine?: string;
  chunks?: number;
  spoken_chunks?: number;
  speak_ms?: number;
  interrupted?: boolean;
  truncated?: boolean;
  /** True when the voice read the whole text and nothing was cut or replaced. */
  verbatim?: boolean;
  output_device?: string;
  output_fallback?: boolean;
  output_warning?: string;
  error?: string;
  /** A native inference worker was lost or timed out. Do not replay the answer. */
  fatal?: boolean;
  /** "stop" when a stop command ended this answer. */
  command?: string;
  command_explicit?: boolean;
  command_language?: string;
}

interface VoiceOption {
  label: string;
  value: VoiceValue;
  aliases: string[];
}

interface VoiceTurn {
  startedAt: number;
  text: string;
  promptId: string;
  baselineIds: string[] | null;
  sent: boolean;
  reconciledAnswer?: string;
  answerIssue?: { status: string; reason: string };
}

/** A session event reduced by normalizeEvent. */
interface VoiceEvent {
  kind: "permission" | "form" | "succeeded" | "failed" | "interrupted" | "idle";
  sessionID?: string;
  data?: VoicePermission;
  form?: VoiceForm;
  error?: unknown;
  reason?: string;
}

interface VoiceOperation {
  kind: "voice" | "dictation" | "setup";
  run: number;
  sessionId: string;
  session: VoiceSession | null;
}

interface VoiceReview {
  /** "send" sends text. "inserted" means the host composer has it. Anything else keeps a draft. */
  action: string;
  text?: string;
}

/** What a shell gives the core. */
interface VoiceAdapter {
  clientId: string;
  ensureSession(sessionHint?: string): Promise<VoiceSession>;
  sessionId(session: VoiceSession): string;
  ensureDaemon(): Promise<boolean>;
  shouldAutoSend(session: VoiceSession): Promise<boolean>;
  shouldRewriteSpeech?(session: VoiceSession): Promise<boolean>;
  /** Rewrites a final answer for speech with the session model. Never used for questions. */
  rewriteSpeech?(session: VoiceSession, text: string): Promise<string>;
  /** Host services for guided voice setup. Absent means the command reports it is unavailable. */
  setup?: VoiceSetupHost;
  voiceModeTimeoutMinutes?(session: VoiceSession): Promise<number>;
  shouldStopForLock?(): Promise<boolean>;
  beep?(owner: VoiceOwner): Promise<VoiceBeep>;
  listen(owner: VoiceOwner, options?: VoiceListenOptions): Promise<VoiceHeard>;
  /** `watchStop` keeps the microphone open for a stop command. Only for answers, never for questions. */
  speak(
    text: string,
    language: string | undefined,
    owner: VoiceOwner,
    watchStop?: boolean,
    overrides?: Partial<VoiceConfig>,
  ): Promise<VoiceSpoken>;
  match(
    mode: "option" | "confirm" | "exact",
    transcript: string,
    options: VoiceOption[] | null,
  ): Promise<{ matched?: VoiceOption | null; answer?: string | null }>;
  replyPermission(session: VoiceSession, data: VoicePermission, decision: VoiceDecision): Promise<void>;
  replyForm(session: VoiceSession, form: VoiceForm, fieldKey: string, value: VoiceValue): Promise<void>;
  sendPrompt(session: VoiceSession, text: string, turn: VoiceTurn): Promise<{ promptId?: string }>;
  fetchAnswer(session: VoiceSession, turn: VoiceTurn): Promise<string>;
  isSessionBusy(session: VoiceSession): Promise<boolean>;
  reviewTranscript(text: string, session: VoiceSession): Promise<VoiceReview | undefined>;
  reviewDictation(text: string, session: VoiceSession): Promise<VoiceReview | undefined>;
  sendDictation(session: VoiceSession, text: string): Promise<void>;
  beginTurn?(session: VoiceSession, turn: VoiceTurn): Promise<void>;
  reconcileTurn?(session: VoiceSession, turn: VoiceTurn): Promise<unknown>;
  pendingPrompts?(session: VoiceSession): Promise<unknown[]>;
  /** True only while the host window shows this approval request to the user. */
  isPermissionPending?(session: VoiceSession, data: VoicePermission): Promise<boolean>;
  isRouteCurrent?(session: VoiceSession): Promise<boolean>;
  keepDraft?(session: VoiceSession, text: string): Promise<void>;
  readPendingDraft?(session: VoiceSession): Promise<string | undefined>;
  clearPendingDraft?(session: VoiceSession): Promise<void>;
  claimDaemon?(owner: VoiceOwner): Promise<unknown>;
  hushDaemon?(owner: VoiceOwner): Promise<unknown>;
  releaseDaemon?(owner: VoiceOwner): Promise<unknown>;
  primaryLanguage?(): string;
  toast?(message: string, variant: string, title: string): void;
  trace?(event: string, value: string): void;
  onState?(state: string, detail: string): void;
  onPreview?(preview: string): void;
}

/** What a shell gives the shared daemon client. */
interface VoiceClientHost {
  base?: string;
  /** Resolves with the decoded JSON body. Rejects with a VoiceError. */
  request(method: "GET" | "POST", path: string, body: unknown, timeoutMs?: number): Promise<unknown>;
  readToken?(refresh: boolean): unknown;
  spawnDaemon?(): unknown;
  sleep?(ms: number): Promise<unknown>;
  now?(): number;
  listMessages?(session: VoiceSession, cursor: string): Promise<{ data?: unknown; next?: string } | null | undefined>;
  toast?(message: string, variant: VoiceVariant, title: string): void;
  trace?(event: string, detail: string): void;
  isStopped?(): boolean;
  isBusy?(): boolean;
  setStatus?(state: string, detail: string): void;
  isSessionWorking?(session: VoiceSession): boolean | Promise<boolean>;
}
