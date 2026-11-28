import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { initialView, reduce, type UiEvent, type View } from "./ui";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const dot = $("dot"), status = $("status"), preview = $("preview"), count = $("count");
const button = $<HTMLButtonElement>("toggle");

let view: View = initialView;

function render() {
  dot.dataset.state = view.state;
  status.textContent = view.status;
  preview.textContent = view.preview;
  preview.classList.toggle("partial", view.previewIsPartial);
  button.disabled = !view.canToggle;
  button.textContent = view.listening ? "Diktat beenden" : "Diktat starten";
  button.classList.toggle("active", view.listening);
  count.textContent = view.words ? `${view.words} Wörter diktiert` : "";
}

listen<UiEvent>("tacira", (e) => {
  view = reduce(view, e.payload);
  render();
});

button.addEventListener("click", async () => {
  try {
    await invoke("toggle");
  } catch (err) {
    view = reduce(view, { kind: "status", state: "error", message: String(err) });
    render();
  }
});

render();
