// Picks the assistant answer that belongs to one voice turn.
interface AnswerSelection {
  status: string;
  reason?: string;
  text?: string;
  messageId?: string;
}

function assistantText(message: VoiceMessage): string {
  const parts = Array.isArray(message && message.content) ? message.content! : [];
  return parts
    .filter((part) => part && part.type === "text" && typeof part.text === "string" && part.text.trim())
    .map((part) => part.text!.trim())
    .join("\n");
}

function normalizedPromptText(value: unknown): string {
  return String(value === undefined || value === null ? "" : value)
    .replace(/\s+/g, " ")
    .trim();
}

// Select the final assistant answer for one voice turn from a newest-first
// message page. Returns found, pending, empty, invalid, or ambiguous.
function selectTurnAnswer(messages: unknown, turn: Partial<VoiceTurn> | null | undefined): AnswerSelection {
  const items: VoiceMessage[] = Array.isArray(messages) ? messages : [];
  if (!turn || !Array.isArray(turn.baselineIds)) {
    return { status: "pending", reason: "missing baseline" };
  }
  const baseline = new Set(turn.baselineIds.map(String));
  const promptId = turn.promptId ? String(turn.promptId) : "";
  let ownIndex = -1;
  if (promptId) {
    ownIndex = items.findIndex((message) => message && message.type === "user" && String(message.id) === promptId);
    if (ownIndex >= 0 && baseline.has(promptId)) {
      return { status: "ambiguous", reason: "prompt id was already in the baseline" };
    }
  }
  if (promptId && ownIndex < 0) {
    return { status: "pending", reason: "own user message not visible yet" };
  }
  if (ownIndex < 0) {
    const newUsers: Array<{ index: number; message: VoiceMessage }> = [];
    for (let index = 0; index < items.length; index += 1) {
      const message = items[index];
      if (message && message.type === "user" && !baseline.has(String(message.id))) {
        newUsers.push({ index, message });
      }
    }
    if (newUsers.length > 1) {
      return { status: "ambiguous", reason: "more than one new user prompt" };
    }
    if (newUsers.length === 1) {
      const candidate = newUsers[0].message;
      if (normalizedPromptText(candidate.text) !== normalizedPromptText(turn.text)) {
        return { status: "ambiguous", reason: "new user prompt text does not match the voice prompt" };
      }
      ownIndex = newUsers[0].index;
    }
  }
  if (ownIndex < 0) return { status: "pending", reason: "own user message not visible yet" };

  const newer = items.slice(0, ownIndex);
  if (newer.some((message) => message && message.type === "user")) {
    return { status: "ambiguous", reason: "another user prompt arrived during the voice turn" };
  }
  const assistants = newer.filter(
    (message) =>
      message && message.type === "assistant" && !baseline.has(String(message.id)),
  );
  if (assistants.length === 0) return { status: "pending", reason: "assistant answer not visible yet" };
  for (const message of assistants) {
    if (message.finish === "tool-calls") continue;
    if (message.error || message.finish === "error" || message.finish === "content-filter" || message.finish === "unknown") {
      return { status: "invalid", reason: String(message.finish || "error") };
    }
    if (message.finish !== "stop" && message.finish !== "length") {
      return { status: "pending", reason: "assistant answer is not complete" };
    }
    const text = assistantText(message);
    if (!text) return { status: "empty", reason: "completed assistant message has no text" };
    return { status: "found", text, messageId: String(message.id || "") };
  }
  return { status: "pending", reason: "only tool-call assistant messages are visible" };
}

export { selectTurnAnswer };
