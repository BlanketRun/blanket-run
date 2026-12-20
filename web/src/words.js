// Every word that stands for a value. Plain words, as you would say them at a shelter door.

export const ITEM_KINDS = ["blanket", "jacket", "sleeping_bag", "family_kit"];

const ITEMS = {
  blanket: ["blanket", "blankets"],
  jacket: ["jacket", "jackets"],
  sleeping_bag: ["sleeping bag", "sleeping bags"],
  family_kit: ["family kit", "family kits"],
};

export const itemName = (kind, count = 2) => ITEMS[kind]?.[count === 1 ? 0 : 1] ?? kind;

/** "25 blankets and 10 jackets" */
export function itemsText(items) {
  const parts = ITEM_KINDS.filter((kind) => items[kind] > 0).map((kind) => `${items[kind]} ${itemName(kind, items[kind])}`);
  if (parts.length < 2) return parts[0] ?? "nothing";
  return `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
}

export const URGENCIES = ["low", "medium", "high", "critical"];
export const URGENCY_WORD = { low: "Can wait", medium: "Needed", high: "Urgent", critical: "Critical" };

export const ROLE_WORD = {
  coordinator: "Coordinator",
  organiser: "Organiser",
  volunteer: "Volunteer",
  donor: "Donor",
};

/** What each role does, as the person would say it. */
export const ROLE_ABOUT = {
  volunteer: ["I can carry a bundle", "Pick up blankets and take them to a shelter."],
  coordinator: ["I run a shelter", "Say what is missing tonight, and see who is bringing it."],
  organiser: ["I collect donations", "Log what you have at your drop point."],
  donor: ["I gave something", "See where blankets are needed tonight."],
};

/** "9:40 pm" if it is close, then "tomorrow 11:00 am", or "19 Dec, 7:00 am" */
export function timeText(iso, now = new Date()) {
  const time = new Date(iso);
  const clock = time.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true });
  // At ten in the evening nobody says "tomorrow 12:30 am".
  if (Math.abs(time - now) < 12 * 3_600_000) return clock;
  const days = Math.round((startOfDay(time) - startOfDay(now)) / 86_400_000);
  if (days === 0) return clock;
  if (days === 1) return `tomorrow ${clock}`;
  if (days === -1) return `yesterday ${clock}`;
  return `${time.toLocaleDateString("en-IN", { day: "numeric", month: "short" })}, ${clock}`;
}

const startOfDay = (time) => new Date(time.getFullYear(), time.getMonth(), time.getDate()).getTime();

/** 1102 -> "18:22" */
export function minutesText(seconds) {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

export function kmText(km) {
  return km < 1 ? `${Math.max(50, Math.round(km * 20) * 50)} m` : `${km.toFixed(1)} km`;
}

/** Why a run had to leave a shelter. Every `reroutedFrom.because` and `NEED_…` end reason the API
 * can send needs its own words here: a lowered shelter is not full, and it has not closed. */
export const WHY_LEFT = {
  FILLED: "is full now",
  CLOSED: "needs nothing more",
  LOWERED: "needs fewer of these now",
};
