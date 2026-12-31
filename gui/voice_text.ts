// Small text helpers. The only copy: the core, the client and both shells import them.
function errorText(error: unknown): string {
  if (!error) return "unknown error";
  if (typeof error === "string") return error;
  if ((error as Error).message) return String((error as Error).message);
  try {
    return JSON.stringify(error).slice(0, 300);
  } catch {
    return String(error).slice(0, 300);
  }
}

function oneLine(value: unknown, limit = 300): string {
  return String(value === undefined || value === null ? "" : value)
    .replace(/[\r\n\t]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, limit);
}

function shorten(value: unknown, max: number): string {
  const text = String(value === undefined || value === null ? "" : value).replace(/\s+/g, " ").trim();
  return text.length <= max ? text : text.slice(0, Math.max(0, max - 1)) + "\u2026";
}

const SPEECH_REWRITE_TRIGGER_RE =
  /```|~~~|`[^`\n]+`|(?:^|[\s"'`])[A-Za-z]:[\\/]|(?:^|[\s"'`])\\\\[^\\/\s]+[\\/]|(?:^|[\s"'`])(?:\.{1,2}|~)[\\/]/;

function needsSpeechRewrite(text: unknown): boolean {
  return SPEECH_REWRITE_TRIGGER_RE.test(String(text === undefined || text === null ? "" : text));
}

function speechRewritePrompt(text: string): string {
  return [
    "Rewrite the text below for a text-to-speech voice.",
    "Keep the same language as the original text.",
    "Keep every fact, name, number, warning and conclusion. Do not add or remove information.",
    "Expand file paths into natural spoken words. For example, D:\\Downloads\\Document.txt becomes",
    '"le fichier Document.txt qui se trouve dans le répertoire Downloads sur le disque D" in French,',
    'or "the file Document.txt in the Downloads folder on drive D" in English.',
    "Explain what a short code snippet does in a few words when its meaning is clear. Never read code punctuation or symbols aloud. For a long code block, say only \"code à l'écran\" or \"code on screen\".",
    "Remove Markdown headings, bullets, tables and formatting. Say \"un lien\" or \"a link\" for a URL.",
    "Write short, natural sentences. Keep it under 1000 characters.",
    "Return only the rewritten text to speak, with no preamble, quotes or Markdown.",
    "",
    "TEXT:",
    text,
  ].join("\n");
}

// The owner fields the daemon expects, or an empty object.
function ownerFields(owner: VoiceOwner | null | undefined): VoiceOwner | Record<string, never> {
  if (!owner || typeof owner !== "object") return {};
  return { clientId: String(owner.clientId || ""), generation: Number(owner.generation) || 0 };
}

export { errorText, needsSpeechRewrite, oneLine, ownerFields, shorten, speechRewritePrompt };
