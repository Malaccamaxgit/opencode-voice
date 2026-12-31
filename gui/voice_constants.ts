// Constants and the health contract shared by the core, the client and both shells.
const DEFAULT_PORT = 8765;
const DAEMON_PROTOCOL = 7;
const DEFAULT_VOICE_MODE_TIMEOUT_MINUTES = 15;
const MAX_VOICE_MODE_TIMEOUT_MINUTES = 240;

const STATES = Object.freeze({
  OFF: "off",
  STARTING: "starting",
  LISTENING: "listening",
  REVIEWING: "reviewing",
  THINKING: "thinking",
  SPEAKING: "speaking",
  PAUSED: "paused",
  ERROR: "error",
});

function isVoiceHealth(value: unknown): value is VoiceHealth {
  return Boolean(
    value &&
      (value as VoiceHealth).ok === true &&
      (value as VoiceHealth).protocol === DAEMON_PROTOCOL &&
      typeof (value as VoiceHealth).ready === "boolean",
  );
}

export {
  DAEMON_PROTOCOL,
  DEFAULT_PORT,
  DEFAULT_VOICE_MODE_TIMEOUT_MINUTES,
  MAX_VOICE_MODE_TIMEOUT_MINUTES,
  STATES,
  isVoiceHealth,
};
