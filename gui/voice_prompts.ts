// Spoken form choices and prompt wording in French and English.
import { shorten } from "./voice_text.ts";

interface FormChoiceSet {
  field: VoiceFormField;
  options: VoiceOption[];
  speech: string;
}

function formChoices(form: VoiceForm | null | undefined, language: string): FormChoiceSet | null {
  const french = String(language || "").toLowerCase().startsWith("fr");
  const fields = Array.isArray(form && form.fields)
    ? form!.fields!.filter((field) => field && !field.hidden)
    : [];
  if (fields.length !== 1) return null;
  const field = fields[0];
  if (field.type === "string" && Array.isArray(field.options) && field.options.length > 0) {
    return {
      field,
      options: field.options.map((option) => ({
        label: option.label,
        value: option.value,
        aliases: option.description ? [option.description] : [],
      })),
      speech: `Question: ${shorten(
        form!.title || field.title || (french ? "choisissez une option" : "choose an option"),
        240,
      )}. Options: ${field.options.map((option) => option.label).join(", ")}.`,
    };
  }
  if (field.type === "boolean") {
    return {
      field,
      options: french
        ? [
            { label: "Oui", value: true, aliases: ["yes", "oui", "true", "correct", "ok"] },
            { label: "Non", value: false, aliases: ["no", "non", "false", "incorrect"] },
          ]
        : [
            { label: "Yes", value: true, aliases: ["yes", "oui", "true", "correct", "ok"] },
            { label: "No", value: false, aliases: ["no", "non", "false", "incorrect"] },
          ],
      speech: `Question: ${shorten(
        form!.title || field.title || field.description || (french ? "confirmer" : "confirm"),
        260,
      )}. ${french ? "Oui ou non ?" : "Yes or no?"}`,
    };
  }
  if (
    field.type === "multiselect" &&
    Array.isArray(field.options) &&
    field.options.length > 0 &&
    field.maxItems === 1
  ) {
    return {
      field,
      options: field.options.map((option) => ({
        label: option.label,
        value: [option.value],
        aliases: option.description ? [option.description] : [],
      })),
      speech: `Question: ${shorten(
        form!.title || field.title || (french ? "choisissez une option" : "choose an option"),
        240,
      )}. Options: ${field.options.map((option) => option.label).join(", ")}.`,
    };
  }
  return null;
}

const MAX_REQUEST_CHARS = 300;
const MAX_SCOPE_CHARS = 200;
const MAX_METADATA_CHARS = 200;

// The speech engine drops or garbles shell symbols: a listener heard "alpha | beta" as "alpha beta" and
// "alpha ; beta" as "alpha beta" with a pause. Name every symbol instead, so each one is heard as a
// word, and refuse approval for any character outside this list that speech might not voice.
// Verified with Whisper in both languages and kept for Phonon. The French voice swallowed "arobase", so `@` has
// frSafe false: a French request that holds it is deny only, while its name is still said aloud.
const SYMBOL_NAMES: Record<string, { fr: string; en: string; frSafe?: boolean }> = {
  "!": { fr: "point d'exclamation", en: "exclamation" },
  '"': { fr: "guillemet", en: "quote" },
  "#": { fr: "dièse", en: "hash" },
  $: { fr: "dollar", en: "dollar" },
  "%": { fr: "pour cent", en: "percent" },
  "&": { fr: "et commercial", en: "ampersand" },
  "'": { fr: "apostrophe", en: "apostrophe" },
  "(": { fr: "parenthèse ouvrante", en: "open parenthesis" },
  ")": { fr: "parenthèse fermante", en: "close parenthesis" },
  "*": { fr: "étoile", en: "star" },
  "+": { fr: "plus", en: "plus" },
  ",": { fr: "virgule", en: "comma" },
  "-": { fr: "trait d'union", en: "dash" },
  ".": { fr: "point", en: "dot" },
  "/": { fr: "slash", en: "slash" },
  ":": { fr: "deux-points", en: "colon" },
  ";": { fr: "point-virgule", en: "semicolon" },
  "<": { fr: "inférieur à", en: "less than" },
  "=": { fr: "égal", en: "equals" },
  ">": { fr: "supérieur à", en: "greater than" },
  "?": { fr: "point d'interrogation", en: "question mark" },
  "@": { fr: "arobase", en: "at sign", frSafe: false },
  "[": { fr: "crochet ouvrant", en: "open bracket" },
  "\\": { fr: "barre oblique inversée", en: "backslash" },
  "]": { fr: "crochet fermant", en: "close bracket" },
  "^": { fr: "accent circonflexe", en: "caret" },
  _: { fr: "souligné", en: "underscore" },
  "`": { fr: "accent grave", en: "backtick" },
  "{": { fr: "accolade ouvrante", en: "open brace" },
  "|": { fr: "pipe", en: "pipe" },
  "}": { fr: "accolade fermée", en: "close brace" },
  "~": { fr: "tilde", en: "tilde" },
};

// Latin letters and digits, spaces, and the accented French letters the engine was heard to voice
// plainly in both languages. Another script, or a symbol such as a circled digit, fails closed.
const PLAIN_CHARS = /[A-Za-z0-9À-ÖØ-öø-ÿŒœ ]/;

// Spoken form of a permission text, and false when it holds a character speech might not voice.
function spellPermission(text: string, french: boolean): { spoken: string; safe: boolean } {
  let spoken = "";
  let safe = true;
  for (const character of text) {
    const named = Object.prototype.hasOwnProperty.call(SYMBOL_NAMES, character) ? SYMBOL_NAMES[character] : null;
    if (named) {
      spoken += ` ${french ? named.fr : named.en} `;
      safe = safe && (!french || named.frSafe !== false);
    } else if (PLAIN_CHARS.test(character)) {
      spoken += character;
    } else {
      safe = false;
      spoken += ` ${french ? "symbole" : "symbol"} `;
    }
  }
  return { spoken, safe };
}

// The spoken form of a permission request, and whether it holds everything the request says.
function permissionRequest(data: VoicePermission, language: string): { speech: string; whole: boolean } {
  const french = language === "fr";
  const texts = promptStrings(language);
  const end = (text: string) => (/[.!?,;:]$/.test(text) ? text : `${text}.`);
  const fits = (text: string, max: number) => text.length <= max && !/[\r\n]/.test(text);
  // Every symbol is named, even when the request cannot be approved. A character with no name, or a
  // text that is too long or has several lines, is said only in shortened raw form and is deny only.
  const spell = (text: string, max: number): { spoken: string; whole: boolean } => {
    if (!text || !fits(text, max)) return { spoken: end(shorten(text, max)), whole: false };
    const result = spellPermission(text, french);
    const spoken = result.spoken.replace(/\s+/g, " ").trim();
    const whole = result.safe && spoken.length > 0;
    // An unsafe symbol is still named aloud, then the question says it could not read all of it.
    return { spoken: spoken.length > 0 ? end(spoken) : end(shorten(text, max)), whole };
  };

  const resources = Array.isArray(data.resources) ? data.resources.join(", ") : "";
  const target = [data.action, resources].filter(Boolean).join(french ? " sur " : " on ");
  const what = [data.message, target].filter(Boolean).join(". ").trim();
  const request = spell(what || (french ? "une action" : "an action"), MAX_REQUEST_CHARS);
  const speechParts = [`${texts.permission}: ${request.spoken}`];
  let whole = Boolean(what) && request.whole;

  if (Array.isArray(data.save) && data.save.length > 0) {
    const scope = data.save.join(", ").trim();
    const covers = spell(scope, MAX_SCOPE_CHARS);
    whole = whole && Boolean(scope) && covers.whole;
    speechParts.push(`${texts.alwaysCovers}: ${covers.spoken}`);
  }
  // The request metadata can carry content the screen shows and the request text does not name,
  // such as a diff or changed files. Short plain fields are read aloud. Anything long, multiline,
  // nested or malformed is not read, and the question then allows Deny only.
  const metadata = data.metadata;
  if (metadata !== undefined && metadata !== null) {
    const details: string[] = [];
    let unread = typeof metadata !== "object" || Array.isArray(metadata);
    if (!unread) {
      // A value the request text already names (the fetched URL, the edited file path) is not
      // repeated. Equality only: "src" is a different detail from "src/a.ts".
      const named = new Set<string>(
        [...(Array.isArray(data.resources) ? data.resources : []), String(data.message || "")]
          .map((item) => String(item).trim())
          .filter(Boolean),
      );
      for (const [key, value] of Object.entries(metadata)) {
        if (value === null || value === undefined || value === "") continue;
        const simple = typeof value === "string" || typeof value === "number" || typeof value === "boolean";
        const text = simple ? String(value).trim() : "";
        if (text && named.has(text)) continue;
        const detail = `${key}: ${text}`;
        if (!simple || !text || !fits(detail, MAX_METADATA_CHARS)) {
          unread = true;
          continue;
        }
        const spoken = spell(detail, MAX_METADATA_CHARS);
        details.push(end(spoken.spoken));
        whole = whole && spoken.whole;
      }
    }
    if (details.length > 0) speechParts.push(`${texts.details}: ${details.join(" ")}`);
    if (unread) {
      whole = false;
      speechParts.push(texts.detailsScreen);
    }
  }
  return { speech: speechParts.join(" "), whole };
}

function promptStrings(language: string) {
  if (language === "fr") {
    return {
      alwaysCovers: "Toujours autoriser couvre",
      details: "Détails",
      detailsScreen: "Plus de détails à l'écran.",
      denyOnly: "Je n'ai pas pu tout lire. Dites refuser, ou répondez à l'écran.",
      permission: "Autorisation demandée",
      question: "Question",
      options: "Options",
      allowOnce: "Autoriser une fois",
      always: "Toujours autoriser",
      deny: "Refuser",
      selected: (label: string) => `Sélectionné: ${label}. Dites oui pour confirmer ou non pour annuler.`,
      unsure: (heard: string) => `J'ai entendu: ${heard}. Dites oui pour envoyer.`,
      screen: "Veuillez répondre à l'écran.",
      permissionDetail: "répondez à l'autorisation",
      questionDetail: "répondez à la question",
      confirmDetail: "confirmez votre choix",
    };
  }
  return {
    alwaysCovers: "Always allow covers",
    details: "Details",
    detailsScreen: "More details on screen.",
    denyOnly: "I could not read all of it. Say deny, or answer on screen.",
    permission: "Permission requested",
    question: "Question",
    options: "Options",
    allowOnce: "Allow once",
    always: "Always allow",
    deny: "Deny",
    selected: (label: string) => `Selected: ${label}. Say yes to confirm or no to cancel.`,
    unsure: (heard: string) => `I heard: ${heard}. Say yes to send.`,
    screen: "Please answer on screen.",
    permissionDetail: "answer the permission",
    questionDetail: "answer the question",
    confirmDetail: "confirm your choice",
  };
}

export { formChoices, permissionRequest, promptStrings };
