export type State = "connecting" | "idle" | "listening" | "speaking" | "finishing" | "offline" | "error";

export type UiEvent =
  | { kind: "status"; state: State; message: string }
  | { kind: "partial"; text: string }
  | { kind: "typed"; text: string }
  | { kind: "removed"; chars: number };

export interface View {
  state: State;
  status: string;
  preview: string;
  previewIsPartial: boolean;
  words: number;
  canToggle: boolean;
  listening: boolean;
}

export const initialView: View = {
  state: "connecting",
  status: "Starte Spracherkennung …",
  preview: "",
  previewIsPartial: false,
  words: 0,
  canToggle: false,
  listening: false,
};

const countWords = (s: string) => s.split(/\s+/).filter((w) => /\w/.test(w)).length;

export function reduce(view: View, ev: UiEvent): View {
  switch (ev.kind) {
    case "status": {
      const listening = ev.state === "listening" || ev.state === "speaking" || ev.state === "finishing";
      return {
        ...view,
        state: ev.state,
        status: ev.message,
        listening,
        canToggle: ev.state !== "connecting" && ev.state !== "offline",
        // a preview nobody confirmed is stale once the dictation is over
        ...(ev.state === "idle" && view.previewIsPartial ? { preview: "", previewIsPartial: false } : {}),
      };
    }
    case "partial":
      return { ...view, preview: ev.text, previewIsPartial: true };
    case "typed": {
      const words = view.words + countWords(ev.text);
      return { ...view, preview: ev.text.trim(), previewIsPartial: false, words };
    }
    case "removed":
      return { ...view, preview: "Letzte Eingabe gelöscht", previewIsPartial: false };
  }
}
