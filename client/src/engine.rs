//! WebSocket link to the local recognition engine, plus starting the engine when it is not running.
use std::time::Duration;

use anyhow::{anyhow, Result};
use futures_util::{SinkExt, StreamExt};
use serde::{Deserialize, Serialize};
use tokio::sync::mpsc::{unbounded_channel, UnboundedReceiver, UnboundedSender};
use tokio_tungstenite::tungstenite::Message;

pub const DEFAULT_URL: &str = "ws://127.0.0.1:47615";

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize)]
#[serde(tag = "type", rename_all = "lowercase")]
pub enum EngineEvent {
    Ready { version: String },
    Speech,
    Partial { text: String },
    Provisional { text: String },
    Final { text: String, #[serde(default)] raw: String },
    Undo { chars: usize },
    Command { name: String },
    Stopped,
    Reloaded,
    Pong,
    Error { message: String },
    Discard,
    /// Not sent by the engine: the connection dropped.
    #[serde(skip)]
    Disconnected,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Outgoing {
    Start { context: String, profile: String, punctuation: String, spelling: String, speed: String },
    Stop,
    Reload,
    Audio(Vec<i16>),
}

impl Outgoing {
    pub fn to_message(&self) -> Message {
        match self {
            Outgoing::Start { context, profile, punctuation, spelling, speed } => Message::text(
                serde_json::json!({
                    "type": "start", "context": context, "profile": profile,
                    "punctuation": punctuation, "spelling": spelling, "speed": speed,
                })
                .to_string(),
            ),
            Outgoing::Stop => Message::text(r#"{"type":"stop"}"#),
            Outgoing::Reload => Message::text(r#"{"type":"reload"}"#),
            Outgoing::Audio(samples) => {
                Message::binary(samples.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>())
            }
        }
    }
}

pub fn parse(text: &str) -> EngineEvent {
    serde_json::from_str(text).unwrap_or_else(|e| EngineEvent::Error { message: format!("unreadable engine message: {e}") })
}

pub struct Link {
    pub tx: UnboundedSender<Outgoing>,
    pub rx: UnboundedReceiver<EngineEvent>,
}

pub async fn connect(url: &str) -> Result<Link> {
    let (ws, _) = tokio_tungstenite::connect_async(url).await?;
    let (mut sink, mut stream) = ws.split();
    let (out_tx, mut out_rx) = unbounded_channel::<Outgoing>();
    let (ev_tx, ev_rx) = unbounded_channel::<EngineEvent>();
    tokio::spawn(async move {
        while let Some(msg) = out_rx.recv().await {
            if sink.send(msg.to_message()).await.is_err() {
                break;
            }
        }
    });
    tokio::spawn(async move {
        while let Some(Ok(msg)) = stream.next().await {
            if let Message::Text(t) = msg {
                if ev_tx.send(parse(t.as_str())).is_err() {
                    return;
                }
            }
        }
        let _ = ev_tx.send(EngineEvent::Disconnected);
    });
    Ok(Link { tx: out_tx, rx: ev_rx })
}

/// Command that starts the engine: TACIRA_ENGINE_CMD, the one shipped next to this program,
/// an installed `tacira-engine`, or the dev checkout.
pub fn engine_command() -> Option<(String, Vec<String>)> {
    if let Ok(cmd) = std::env::var("TACIRA_ENGINE_CMD") {
        let mut parts = cmd.split_whitespace().map(String::from);
        return parts.next().map(|p| (p, parts.collect()));
    }
    if let Some(path) = std::env::current_exe().ok().and_then(|exe| bundled_engine(&exe)) {
        return Some((path.to_string_lossy().into(), vec![]));
    }
    if let Ok(path) = which::which("tacira-engine") {
        return Some((path.to_string_lossy().into(), vec![]));
    }
    dev_engine_binary().map(|p| (p.to_string_lossy().into(), vec![]))
}

/// Installer layout: `<app>/tacira.exe` next to `<app>/engine/tacira-engine.exe`.
pub fn bundled_engine(exe: &std::path::Path) -> Option<std::path::PathBuf> {
    let name = if cfg!(windows) { "tacira-engine.exe" } else { "tacira-engine" };
    let path = exe.parent()?.join("engine").join(name);
    path.is_file().then_some(path)
}

/// The engine inside the dev checkout's venv. Started directly: `uv run` would leave the Python
/// child running when the client kills it.
pub fn dev_engine_binary() -> Option<std::path::PathBuf> {
    let venv = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../engine/.venv");
    let bin = if cfg!(windows) { venv.join("Scripts/tacira-engine.exe") } else { venv.join("bin/tacira-engine") };
    bin.canonicalize().ok()
}

/// Connects, starting the engine first if nobody answers. Model loading can take a while.
pub async fn connect_or_start(url: &str, wait: Duration) -> Result<(Link, Option<tokio::process::Child>)> {
    if let Ok(link) = connect(url).await {
        return Ok((link, None));
    }
    let (prog, args) = engine_command().ok_or_else(|| anyhow!("engine not running and no way to start it found"))?;
    log::info!("starting engine: {prog} {}", args.join(" "));
    let data_dir = crate::settings::data_dir();
    let mut cmd = tokio::process::Command::new(prog);
    cmd.args(args)
        .env("TACIRA_CONFIG_DIR", crate::settings::config_dir())
        .env("TACIRA_DATA_DIR", &data_dir)
        .kill_on_drop(true);
    // without a console (Windows GUI app) the engine's log would vanish; it says why it failed to start
    if std::fs::create_dir_all(&data_dir).is_ok() {
        if let Ok(log) = std::fs::File::create(data_dir.join("engine.log")) {
            if let Ok(err) = log.try_clone() {
                cmd.stdout(log).stderr(err);
            }
        }
    }
    #[cfg(windows)]
    cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no black console box next to the app
    let mut child = cmd.spawn()?;
    let deadline = tokio::time::Instant::now() + wait;
    while tokio::time::Instant::now() < deadline {
        tokio::time::sleep(Duration::from_millis(500)).await;
        if let Some(status) = child.try_wait()? {
            return Err(anyhow!("engine exited during startup ({status}); is port {} free?", url.rsplit(':').next().unwrap_or("?")));
        }
        if let Ok(link) = connect(url).await {
            return Ok((link, Some(child)));
        }
    }
    Err(anyhow!("engine did not come up within {}s", wait.as_secs()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_engine_events() {
        assert_eq!(parse(r#"{"type":"ready","version":"0.1.0"}"#), EngineEvent::Ready { version: "0.1.0".into() });
        assert_eq!(parse(r#"{"type":"final","text":" Hallo.","raw":"Hallo Punkt"}"#),
                   EngineEvent::Final { text: " Hallo.".into(), raw: "Hallo Punkt".into() });
        assert_eq!(parse(r#"{"type":"undo","chars":7}"#), EngineEvent::Undo { chars: 7 });
        assert_eq!(parse(r#"{"type":"reloaded"}"#), EngineEvent::Reloaded);
        assert_eq!(parse(r#"{"type":"provisional","text":" Hallo"}"#), EngineEvent::Provisional { text: " Hallo".into() });
        assert_eq!(parse(r#"{"type":"command","name":"mic_off"}"#), EngineEvent::Command { name: "mic_off".into() });
        assert!(matches!(parse("kaputt"), EngineEvent::Error { .. }));
        assert!(matches!(parse(r#"{"type":"neu"}"#), EngineEvent::Error { .. }));
    }

    #[test]
    fn finds_engine_shipped_next_to_the_app() {
        let dir = tempfile::tempdir().unwrap();
        let exe = dir.path().join(if cfg!(windows) { "tacira.exe" } else { "tacira" });
        assert_eq!(bundled_engine(&exe), None);
        std::fs::create_dir(dir.path().join("engine")).unwrap();
        let engine = dir.path().join("engine").join(if cfg!(windows) { "tacira-engine.exe" } else { "tacira-engine" });
        std::fs::write(&engine, b"").unwrap();
        assert_eq!(bundled_engine(&exe), Some(engine));
    }

    #[test]
    fn audio_is_little_endian_pcm() {
        match Outgoing::Audio(vec![1, -2]).to_message() {
            Message::Binary(b) => assert_eq!(b.as_ref(), &[1, 0, 254, 255]),
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn start_message_carries_context() {
        let m = Outgoing::Start {
            context: "Befund:\n".into(),
            profile: "allgemein".into(),
            punctuation: "spoken".into(),
            spelling: "alt".into(),
            speed: "schnell".into(),
        }
        .to_message();
        let v: serde_json::Value = serde_json::from_str(m.to_text().unwrap()).unwrap();
        assert_eq!(v["type"], "start");
        assert_eq!(v["context"], "Befund:\n");
        assert_eq!(v["profile"], "allgemein");
        assert_eq!(v["punctuation"], "spoken");
        assert_eq!(v["spelling"], "alt");
        assert_eq!(v["speed"], "schnell");
    }
}
