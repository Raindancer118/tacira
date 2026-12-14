//! Client <-> real engine: streams the engine's test recording like a microphone and checks what gets typed.
//! Needs the engine checkout and models; run with TACIRA_E2E=1 (only the Windows package job does).
use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::Result;
use tacira_lib::controller::Controller;
use tacira_lib::engine::{self, EngineEvent, Outgoing};
use tacira_lib::inject::Injector;

#[derive(Clone, Default)]
struct Recorder(Arc<Mutex<String>>);

impl Injector for Recorder {
    fn type_text(&mut self, text: &str) -> Result<()> {
        self.0.lock().unwrap().push_str(text);
        Ok(())
    }
    fn backspace(&mut self, count: usize) -> Result<()> {
        let mut s = self.0.lock().unwrap();
        for _ in 0..count {
            s.pop();
        }
        Ok(())
    }
    fn name(&self) -> &'static str {
        "recorder"
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn dictation_through_real_engine() -> Result<()> {
    if std::env::var("TACIRA_E2E").is_err() {
        eprintln!("skipped: set TACIRA_E2E=1");
        return Ok(());
    }
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../engine").canonicalize()?;
    let port = 8799;
    // TACIRA_ENGINE_BIN: test a packaged engine (Windows build) instead of the dev venv
    let bin = std::env::var_os("TACIRA_ENGINE_BIN")
        .map(std::path::PathBuf::from)
        .or_else(engine::dev_engine_binary)
        .expect("run `uv sync` in engine/ first");
    let _engine = tokio::process::Command::new(bin)
        .args(["--port", &port.to_string(), "--recognizer", "parakeet"])
        .kill_on_drop(true)
        .spawn()?;
    let url = format!("ws://127.0.0.1:{port}");
    let mut link = None;
    for _ in 0..240 {
        tokio::time::sleep(Duration::from_millis(500)).await;
        if let Ok(l) = engine::connect(&url).await {
            link = Some(l);
            break;
        }
    }
    let mut link = link.expect("engine did not start");
    assert!(matches!(link.rx.recv().await, Some(EngineEvent::Ready { .. })));

    let rec = Recorder::default();
    let mut controller = Controller::new(Some(Box::new(rec.clone())));
    controller.set_listening(true);
    link.tx.send(Outgoing::Start {
        context: String::new(),
        profile: "medizin".into(),
        punctuation: "auto".into(),
        spelling: "neu".into(),
        speed: "genau".into(),
    })?;

    let mut wav = hound::WavReader::open(root.join("tests/fixtures/diktat.wav"))?;
    let samples: Vec<i16> = wav.samples::<i16>().collect::<Result<_, _>>()?;
    let sender = link.tx.clone();
    tokio::spawn(async move {
        for chunk in samples.chunks(1600) {
            let _ = sender.send(Outgoing::Audio(chunk.to_vec()));
            tokio::time::sleep(Duration::from_millis(100)).await; // real time, like a microphone
        }
        let _ = sender.send(Outgoing::Stop);
    });

    let mut saw_partial = false;
    while let Some(ev) = tokio::time::timeout(Duration::from_secs(60), link.rx.recv()).await? {
        saw_partial |= matches!(ev, EngineEvent::Partial { .. });
        let stopped = ev == EngineEvent::Stopped;
        controller.on_event(ev);
        if stopped {
            break;
        }
    }
    let typed = rec.0.lock().unwrap().clone();
    println!("{typed:?}");
    assert!(saw_partial, "live preview must arrive while speaking");
    // Exact wording differs between machines (int8 kernels per CPU): one run on a Windows runner heard
    // "stellt mit" and "Cholezystolithiasis Ockt". What must hold everywhere: speech arrives as text,
    // spoken punctuation becomes a sign, the term gets corrected and the undo command works.
    assert!(typed.starts_with("Der Patient stellt"), "{typed}");
    assert!(typed.contains("thorakalen Schmerzen"), "{typed}");
    assert!(typed.contains("Diagnose: Verdacht auf Cholezystolithiasis"), "{typed}");
    assert!(!typed.contains("Pantoprazol"), "'Streich das' must remove the last sentence: {typed}");
    Ok(())
}
