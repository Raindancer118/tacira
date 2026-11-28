//! Window and wiring. Everything testable lives in the library; this file connects it to Slint.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use slint::ComponentHandle;
use tacira_lib::audio;
use tacira_lib::controller::{Action, Controller, State, UiEvent};
use tacira_lib::engine::{self, EngineEvent, Outgoing};
use tacira_lib::inject;
use tacira_lib::ipc::{self, Command};
use tacira_lib::view::View;
use tokio::sync::mpsc::{unbounded_channel, UnboundedSender};

slint::include_modules!();

const ENGINE_START_TIMEOUT: Duration = Duration::from_secs(240);

struct Shared {
    engine: Option<UnboundedSender<Outgoing>>,
    audio: Option<UnboundedSender<Vec<i16>>>,
    capture: Option<audio::Capture>,
    controller: Controller,
    view: View,
}

#[derive(Clone)]
struct App {
    shared: Arc<Mutex<Shared>>,
    ui: slint::Weak<AppWindow>,
}

fn mode(state: State) -> Mode {
    match state {
        State::Connecting => Mode::Connecting,
        State::Idle => Mode::Idle,
        State::Listening => Mode::Listening,
        State::Speaking => Mode::Speaking,
        State::Finishing => Mode::Finishing,
        State::Offline => Mode::Offline,
        State::Error => Mode::Error,
    }
}

fn render(ui: &AppWindow, v: &View) {
    ui.set_mode(mode(v.state));
    ui.set_status(v.status.as_str().into());
    ui.set_preview(v.preview_line().into());
    ui.set_preview_partial(v.preview_partial);
    ui.set_count(v.count_line().into());
    ui.set_can_toggle(v.can_toggle);
    ui.set_listening(v.listening);
    ui.set_button_label(v.button_label().into());
}

impl App {
    /// Applies controller output; safe from any thread.
    fn apply(&self, actions: Vec<Action>) {
        for a in actions {
            match a {
                Action::Ui(ev) => {
                    let snapshot = {
                        let mut s = self.shared.lock().unwrap();
                        s.view.apply(&ev);
                        s.view.clone()
                    };
                    let _ = self.ui.upgrade_in_event_loop(move |ui| render(&ui, &snapshot));
                }
                Action::StopMic => {
                    if let Err(e) = self.set_listening(false) {
                        log::warn!("{e}");
                    }
                }
            }
        }
    }

    fn error(&self, message: String) {
        self.apply(vec![Action::Ui(UiEvent::Status { state: State::Error, message })]);
    }

    fn set_listening(&self, on: bool) -> Result<(), String> {
        let action = {
            let mut s = self.shared.lock().unwrap();
            if on == s.capture.is_some() {
                return Ok(());
            }
            let engine = s.engine.clone().ok_or("Engine ist noch nicht verbunden")?;
            if on {
                let audio = s.audio.clone().ok_or("Audio-Weg fehlt")?;
                // the target field's existing text is unknown, so each dictation starts like a new sentence
                engine.send(Outgoing::Start { context: String::new() }).map_err(|e| e.to_string())?;
                s.capture = Some(audio::Capture::start(audio).map_err(|e| format!("Mikrofon: {e}"))?);
            } else {
                s.capture = None;
                let _ = engine.send(Outgoing::Stop);
            }
            s.controller.set_listening(on)
        };
        self.apply(vec![action]);
        Ok(())
    }

    fn toggle(&self) {
        let on = self.shared.lock().unwrap().capture.is_some();
        if let Err(e) = self.set_listening(!on) {
            self.error(e);
        }
    }
}

/// Engine connection loop: connect (or start the engine), pump events, reconnect after drops.
async fn run_engine(app: App, smoke_test: bool, exit_code: Arc<AtomicI32>) {
    let (audio_tx, mut audio_rx) = unbounded_channel::<Vec<i16>>();
    app.shared.lock().unwrap().audio = Some(audio_tx);
    let forward = app.shared.clone();
    tokio::spawn(async move {
        while let Some(chunk) = audio_rx.recv().await {
            let engine = forward.lock().unwrap().engine.clone();
            if let Some(engine) = engine {
                let _ = engine.send(Outgoing::Audio(chunk));
            }
        }
    });

    let url = std::env::var("TACIRA_ENGINE_URL").unwrap_or_else(|_| engine::DEFAULT_URL.into());
    let quit = |code: i32| {
        exit_code.store(code, Ordering::SeqCst);
        let _ = slint::invoke_from_event_loop(|| {
            let _ = slint::quit_event_loop();
        });
    };
    loop {
        app.apply(vec![Action::Ui(UiEvent::Status { state: State::Connecting, message: "Starte Spracherkennung …".into() })]);
        // the child stays alive as long as this binding; dropping it (shutdown) stops the engine
        let (mut link, _child) = match engine::connect_or_start(&url, ENGINE_START_TIMEOUT).await {
            Ok(v) => v,
            Err(e) => {
                log::error!("engine: {e}");
                app.apply(vec![Action::Ui(UiEvent::Status { state: State::Offline, message: format!("Engine nicht erreichbar: {e}") })]);
                if smoke_test {
                    eprintln!("SMOKE FAIL: {e}");
                    quit(1);
                    return;
                }
                tokio::time::sleep(Duration::from_secs(5)).await;
                continue;
            }
        };
        app.shared.lock().unwrap().engine = Some(link.tx.clone());
        while let Some(ev) = link.rx.recv().await {
            if smoke_test {
                if let EngineEvent::Ready { version } = &ev {
                    println!("SMOKE OK engine {version}");
                    quit(0);
                }
            }
            let disconnected = ev == EngineEvent::Disconnected;
            let actions = app.shared.lock().unwrap().controller.on_event(ev);
            app.apply(actions);
            if disconnected {
                break;
            }
        }
        app.shared.lock().unwrap().engine = None;
        tokio::time::sleep(Duration::from_secs(1)).await;
    }
}

/// Ctrl+Alt+D where the desktop allows global hotkeys (Windows, X11). Wayland refuses; `tacira --toggle` covers it.
fn register_hotkey() -> Option<global_hotkey::GlobalHotKeyManager> {
    use global_hotkey::hotkey::{Code, HotKey, Modifiers};
    if std::env::var_os("WAYLAND_DISPLAY").is_some() && cfg!(target_os = "linux") {
        log::info!("Wayland: no global hotkey, bind `tacira --toggle` in the compositor");
        return None;
    }
    let manager = global_hotkey::GlobalHotKeyManager::new().map_err(|e| log::warn!("hotkeys: {e}")).ok()?;
    match manager.register(HotKey::new(Some(Modifiers::CONTROL | Modifiers::ALT), Code::KeyD)) {
        Ok(()) => Some(manager),
        Err(e) => {
            log::warn!("Ctrl+Alt+D not available: {e}");
            None
        }
    }
}

fn main() -> anyhow::Result<()> {
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info")).init();
    let args: Vec<String> = std::env::args().collect();
    let smoke_test = args.iter().any(|a| a == "--smoke-test");
    let wants_toggle = args.iter().any(|a| a == "--toggle");

    if !smoke_test {
        let cmd = if wants_toggle { Command::Toggle } else { Command::Show };
        if ipc::send(ipc::PORT, cmd)? {
            return Ok(()); // handed over to the running instance
        }
    }

    let runtime = tokio::runtime::Builder::new_multi_thread().enable_all().build()?;
    let ui = AppWindow::new()?;
    ui.set_version(env!("CARGO_PKG_VERSION").into());

    let injector = inject::detect().map_err(|e| log::error!("{e}")).ok();
    if let Some(i) = &injector {
        log::info!("typing via {}", i.name());
    }
    let app = App {
        shared: Arc::new(Mutex::new(Shared {
            engine: None,
            audio: None,
            capture: None,
            controller: Controller::new(injector),
            view: View::default(),
        })),
        ui: ui.as_weak(),
    };
    render(&ui, &app.shared.lock().unwrap().view);

    let a = app.clone();
    ui.on_toggle(move || a.toggle());
    let weak = ui.as_weak();
    ui.on_drag(move || {
        use slint::winit_030::WinitWindowAccessor;
        if let Some(ui) = weak.upgrade() {
            ui.window().with_winit_window(|w| {
                let _ = w.drag_window();
            });
        }
    });
    ui.on_quit(|| {
        let _ = slint::quit_event_loop();
    });

    if !smoke_test {
        let a = app.clone();
        ipc::listen(ipc::PORT, move |cmd| match cmd {
            Command::Toggle => a.toggle(),
            Command::Show => {
                let _ = a.ui.upgrade_in_event_loop(|ui| {
                    let _ = ui.show();
                });
            }
        })?;
    }

    let hotkeys = register_hotkey();
    ui.set_shortcut(if hotkeys.is_some() { "Strg Alt D".into() } else { "".into() });
    let hotkey_timer = slint::Timer::default();
    if hotkeys.is_some() {
        let a = app.clone();
        hotkey_timer.start(slint::TimerMode::Repeated, Duration::from_millis(40), move || {
            while let Ok(ev) = global_hotkey::GlobalHotKeyEvent::receiver().try_recv() {
                if ev.state == global_hotkey::HotKeyState::Pressed {
                    a.toggle();
                }
            }
        });
    }

    let exit_code = Arc::new(AtomicI32::new(0));
    runtime.spawn(run_engine(app.clone(), smoke_test, exit_code.clone()));
    ui.run()?;

    // stop the microphone, then drop all tasks so the engine child is killed with them
    app.shared.lock().unwrap().capture = None;
    runtime.shutdown_timeout(Duration::from_secs(2));
    drop(hotkeys);
    std::process::exit(exit_code.load(Ordering::SeqCst));
}
