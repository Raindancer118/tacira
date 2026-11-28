pub mod audio;
pub mod controller;
pub mod engine;
pub mod inject;

use std::sync::Mutex;
use std::time::Duration;

use tauri::{AppHandle, Emitter, Manager};
use tokio::sync::mpsc::{unbounded_channel, UnboundedSender};

use controller::{Action, Controller, State, UiEvent};
use engine::{EngineEvent, Outgoing};

const SHORTCUT: &str = "ctrl+alt+d";
const ENGINE_START_TIMEOUT: Duration = Duration::from_secs(240);

#[derive(Default)]
struct Shared {
    engine: Option<UnboundedSender<Outgoing>>,
    audio: Option<UnboundedSender<Vec<i16>>>,
    capture: Option<audio::Capture>,
    controller: Option<Controller>,
}

type AppState = Mutex<Shared>;

fn emit(app: &AppHandle, ev: UiEvent) {
    let _ = app.emit("tacira", ev);
}

fn apply(app: &AppHandle, actions: Vec<Action>) {
    for a in actions {
        match a {
            Action::Ui(ev) => emit(app, ev),
            Action::StopMic => {
                if let Err(e) = set_listening(app, false) {
                    log::warn!("{e}");
                }
            }
        }
    }
}

fn set_listening(app: &AppHandle, on: bool) -> Result<bool, String> {
    let state = app.state::<AppState>();
    let mut s = state.lock().unwrap();
    if on == s.capture.is_some() {
        return Ok(on);
    }
    let engine = s.engine.clone().ok_or("Engine ist noch nicht verbunden")?;
    let action = if on {
        let audio = s.audio.clone().ok_or("Audio-Weg fehlt")?;
        // the target field's existing text is unknown, so each dictation starts like a new sentence
        engine.send(Outgoing::Start { context: String::new() }).map_err(|e| e.to_string())?;
        s.capture = Some(audio::Capture::start(audio).map_err(|e| format!("Mikrofon: {e}"))?);
        s.controller.as_mut().map(|c| c.set_listening(true))
    } else {
        s.capture = None;
        let _ = engine.send(Outgoing::Stop);
        s.controller.as_mut().map(|c| c.set_listening(false))
    };
    drop(s);
    if let Some(a) = action {
        apply(app, vec![a]);
    }
    Ok(on)
}

fn toggle_listening(app: &AppHandle) -> Result<bool, String> {
    let on = app.state::<AppState>().lock().unwrap().capture.is_some();
    set_listening(app, !on)
}

#[tauri::command]
fn toggle(app: AppHandle) -> Result<bool, String> {
    toggle_listening(&app)
}

/// Engine connection loop: connect (or start the engine), pump events, reconnect after drops.
async fn run_engine(app: AppHandle, smoke_test: bool) {
    let (audio_tx, mut audio_rx) = unbounded_channel::<Vec<i16>>();
    app.state::<AppState>().lock().unwrap().audio = Some(audio_tx);
    let forward_app = app.clone();
    tokio::spawn(async move {
        while let Some(chunk) = audio_rx.recv().await {
            let engine = forward_app.state::<AppState>().lock().unwrap().engine.clone();
            if let Some(engine) = engine {
                let _ = engine.send(Outgoing::Audio(chunk));
            }
        }
    });

    let url = std::env::var("TACIRA_ENGINE_URL").unwrap_or_else(|_| engine::DEFAULT_URL.into());
    loop {
        emit(&app, UiEvent::Status { state: State::Connecting, message: "Starte Spracherkennung …".into() });
        let (mut link, _child) = match engine::connect_or_start(&url, ENGINE_START_TIMEOUT).await {
            Ok(v) => v,
            Err(e) => {
                log::error!("engine: {e}");
                emit(&app, UiEvent::Status { state: State::Offline, message: format!("Engine nicht erreichbar: {e}") });
                if smoke_test {
                    eprintln!("SMOKE FAIL: {e}");
                    app.exit(1);
                    return;
                }
                tokio::time::sleep(Duration::from_secs(5)).await;
                continue;
            }
        };
        app.state::<AppState>().lock().unwrap().engine = Some(link.tx.clone());
        while let Some(ev) = link.rx.recv().await {
            let disconnected = ev == EngineEvent::Disconnected;
            if smoke_test {
                if let EngineEvent::Ready { version } = &ev {
                    println!("SMOKE OK engine {version}");
                    app.exit(0);
                    return;
                }
            }
            let actions = {
                let state = app.state::<AppState>();
                let mut s = state.lock().unwrap();
                s.controller.as_mut().map(|c| c.on_event(ev)).unwrap_or_default()
            };
            apply(&app, actions);
            if disconnected {
                break;
            }
        }
        app.state::<AppState>().lock().unwrap().engine = None;
        tokio::time::sleep(Duration::from_secs(1)).await;
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info")).init();
    let smoke_test = std::env::args().any(|a| a == "--smoke-test");

    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, args, _| {
            // `tacira --toggle` from a desktop shortcut (Wayland has no global hotkeys for apps)
            if args.iter().any(|a| a == "--toggle") {
                if let Err(e) = toggle_listening(app) {
                    emit(app, UiEvent::Status { state: State::Error, message: e });
                }
            }
        }))
        .manage(AppState::default())
        .setup(move |app| {
            let injector = match inject::detect() {
                Ok(i) => {
                    log::info!("typing via {}", i.name());
                    Some(i)
                }
                Err(e) => {
                    log::error!("{e}");
                    None
                }
            };
            app.state::<AppState>().lock().unwrap().controller = Some(Controller::new(injector));
            register_shortcut(app.handle());
            tauri::async_runtime::spawn(run_engine(app.handle().clone(), smoke_test));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![toggle])
        .run(tauri::generate_context!())
        .expect("error while running tacira");
}

fn register_shortcut(app: &AppHandle) {
    use tauri_plugin_global_shortcut::{Builder, ShortcutState};
    let plugin = Builder::new().with_shortcuts([SHORTCUT]).map(|b| {
        b.with_handler(|app, _shortcut, event| {
            if event.state == ShortcutState::Pressed {
                if let Err(e) = toggle_listening(app) {
                    emit(app, UiEvent::Status { state: State::Error, message: e });
                }
            }
        })
        .build()
    });
    let result = plugin.map_err(|e| e.to_string()).and_then(|p| app.plugin(p).map_err(|e| e.to_string()));
    match result {
        Ok(()) => log::info!("global shortcut {SHORTCUT}"),
        // Wayland compositors refuse global grabs; `tacira --toggle` covers that case
        Err(e) => log::warn!("global shortcut unavailable ({e}); bind `tacira --toggle` instead"),
    }
}
