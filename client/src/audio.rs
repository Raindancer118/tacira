//! Microphone capture, downmixed and resampled to the engine format: 16 kHz mono i16 in ~100 ms chunks.
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread::JoinHandle;

use anyhow::{anyhow, Context, Result};
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use tokio::sync::mpsc::UnboundedSender;

pub const TARGET_RATE: u32 = 16_000;
pub const CHUNK: usize = 1_600;

/// Linear-interpolating resampler with a one-pole low-pass in front, enough for speech recognition.
pub struct Resampler {
    step: f64,
    channels: usize,
    pending: Vec<f32>,
    pos: f64,
    lp: f32,
    alpha: f32,
}

impl Resampler {
    pub fn new(in_rate: u32, channels: usize) -> Self {
        // cutoff a bit under the target Nyquist (8 kHz) to keep aliasing out of the speech band
        let cutoff = 7_000.0_f32.min(in_rate as f32 / 2.0);
        let dt = 1.0 / in_rate as f32;
        let rc = 1.0 / (2.0 * std::f32::consts::PI * cutoff);
        let alpha = if in_rate > TARGET_RATE { dt / (rc + dt) } else { 1.0 };
        Self { step: in_rate as f64 / TARGET_RATE as f64, channels: channels.max(1), pending: Vec::new(), pos: 0.0, lp: 0.0, alpha }
    }

    pub fn process(&mut self, interleaved: &[f32]) -> Vec<i16> {
        for frame in interleaved.chunks(self.channels) {
            let mono = frame.iter().sum::<f32>() / frame.len() as f32;
            self.lp += self.alpha * (mono - self.lp);
            self.pending.push(self.lp);
        }
        let mut out = Vec::with_capacity((self.pending.len() as f64 / self.step) as usize + 1);
        while self.pos + 1.0 < self.pending.len() as f64 {
            let i = self.pos as usize;
            let frac = (self.pos - i as f64) as f32;
            let s = self.pending[i] * (1.0 - frac) + self.pending[i + 1] * frac;
            out.push((s.clamp(-1.0, 1.0) * 32767.0) as i16);
            self.pos += self.step;
        }
        let used = self.pos as usize;
        self.pending.drain(..used.min(self.pending.len()));
        self.pos -= used as f64;
        out
    }
}

/// Collects resampled audio and hands it on in fixed chunks.
pub struct Chunker {
    buf: Vec<i16>,
}

impl Chunker {
    pub fn new() -> Self {
        Self { buf: Vec::with_capacity(CHUNK * 2) }
    }

    pub fn push(&mut self, samples: &[i16]) -> Vec<Vec<i16>> {
        self.buf.extend_from_slice(samples);
        let mut out = Vec::new();
        while self.buf.len() >= CHUNK {
            out.push(self.buf.drain(..CHUNK).collect());
        }
        out
    }

    pub fn rest(&mut self) -> Vec<i16> {
        std::mem::take(&mut self.buf)
    }
}

/// Loudness of `parts` equal slices of a chunk, 0..1 on a dB scale from about a whisper (-55 dBFS)
/// to clear speech close to the microphone (-15 dBFS).
pub fn levels(chunk: &[i16], parts: usize) -> Vec<f32> {
    const FLOOR: f32 = -55.0;
    const TOP: f32 = -15.0;
    let size = chunk.len().div_ceil(parts.max(1)).max(1);
    chunk
        .chunks(size)
        .map(|part| {
            let rms = (part.iter().map(|s| (*s as f32 / 32768.0).powi(2)).sum::<f32>() / part.len() as f32).sqrt();
            if rms <= 0.0 { 0.0 } else { ((20.0 * rms.log10() - FLOOR) / (TOP - FLOOR)).clamp(0.0, 1.0) }
        })
        .collect()
}

/// The last `n` levels, oldest first: the bars of the recording wave.
pub struct Meter {
    bars: std::collections::VecDeque<f32>,
    n: usize,
}

impl Meter {
    pub fn new(n: usize) -> Self {
        Self { bars: std::iter::repeat_n(0.0, n).collect(), n }
    }

    pub fn push(&mut self, levels: &[f32]) {
        for l in levels {
            self.bars.push_back(*l);
        }
        while self.bars.len() > self.n {
            self.bars.pop_front();
        }
    }

    pub fn clear(&mut self) {
        self.bars = std::iter::repeat_n(0.0, self.n).collect();
    }

    pub fn bars(&self) -> Vec<f32> {
        self.bars.iter().copied().collect()
    }
}

/// A running microphone stream. cpal streams are not Send, so it lives on its own thread.
pub struct Capture {
    stop: Arc<AtomicBool>,
    thread: Option<JoinHandle<()>>,
}

impl Capture {
    pub fn start(tx: UnboundedSender<Vec<i16>>) -> Result<Self> {
        let stop = Arc::new(AtomicBool::new(false));
        let (ready_tx, ready_rx) = std::sync::mpsc::channel::<Result<String>>();
        let flag = stop.clone();
        let thread = std::thread::Builder::new().name("tacira-mic".into()).spawn(move || {
            let stream = match open_stream(tx) {
                Ok((stream, name)) => {
                    let _ = ready_tx.send(Ok(name));
                    stream
                }
                Err(e) => {
                    let _ = ready_tx.send(Err(e));
                    return;
                }
            };
            while !flag.load(Ordering::Relaxed) {
                std::thread::sleep(std::time::Duration::from_millis(20));
            }
            drop(stream);
        })?;
        let name = ready_rx.recv().map_err(|_| anyhow!("microphone thread died"))??;
        log::info!("microphone: {name}");
        Ok(Self { stop, thread: Some(thread) })
    }
}

impl Drop for Capture {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
    }
}

fn open_stream(tx: UnboundedSender<Vec<i16>>) -> Result<(cpal::Stream, String)> {
    let host = cpal::default_host();
    let device = host.default_input_device().context("no microphone found")?;
    let name = device.description().map(|d| d.to_string()).unwrap_or_else(|_| "default".into());
    let supported = device.default_input_config().context("microphone has no usable format")?;
    let config: cpal::StreamConfig = supported.config();
    let mut resampler = Resampler::new(config.sample_rate, config.channels as usize);
    let mut chunker = Chunker::new();
    let mut deliver = move |data: &[f32]| {
        for chunk in chunker.push(&resampler.process(data)) {
            let _ = tx.send(chunk);
        }
    };
    let err = |e| log::error!("microphone error: {e}");
    let stream = match supported.sample_format() {
        cpal::SampleFormat::F32 => device.build_input_stream(config, move |d: &[f32], _: &_| deliver(d), err, None)?,
        cpal::SampleFormat::I16 => device.build_input_stream(
            config,
            move |d: &[i16], _: &_| deliver(&d.iter().map(|s| *s as f32 / 32768.0).collect::<Vec<_>>()),
            err,
            None,
        )?,
        cpal::SampleFormat::U16 => device.build_input_stream(
            config,
            move |d: &[u16], _: &_| deliver(&d.iter().map(|s| (*s as f32 - 32768.0) / 32768.0).collect::<Vec<_>>()),
            err,
            None,
        )?,
        other => return Err(anyhow!("unsupported microphone sample format {other:?}")),
    };
    stream.play()?;
    Ok((stream, name))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sine(rate: u32, secs: f32, freq: f32) -> Vec<f32> {
        (0..(rate as f32 * secs) as usize)
            .map(|i| (2.0 * std::f32::consts::PI * freq * i as f32 / rate as f32).sin() * 0.5)
            .collect()
    }

    #[test]
    fn resamples_48k_to_16k_length() {
        let mut r = Resampler::new(48_000, 1);
        let out = r.process(&sine(48_000, 1.0, 440.0));
        assert!((out.len() as i64 - 16_000).abs() <= 2, "{}", out.len());
    }

    #[test]
    fn chunked_input_gives_same_length_as_one_block() {
        let input = sine(44_100, 1.0, 300.0);
        let whole = Resampler::new(44_100, 1).process(&input).len();
        let mut r = Resampler::new(44_100, 1);
        let parts: usize = input.chunks(441).map(|c| r.process(c).len()).sum();
        assert!((whole as i64 - parts as i64).abs() <= 1);
    }

    #[test]
    fn stereo_is_downmixed() {
        let mut r = Resampler::new(16_000, 2);
        let out = r.process(&[0.5, -0.5].repeat(1000));
        assert!(out.iter().all(|s| s.abs() < 10));
    }

    #[test]
    fn speech_band_survives_high_noise_is_damped() {
        let rms = |v: &[i16]| (v.iter().map(|s| (*s as f64).powi(2)).sum::<f64>() / v.len() as f64).sqrt();
        let low = rms(&Resampler::new(48_000, 1).process(&sine(48_000, 0.5, 300.0)));
        let high = rms(&Resampler::new(48_000, 1).process(&sine(48_000, 0.5, 15_000.0)));
        assert!(low > 10_000.0, "{low}");
        assert!(high < low / 2.0, "{high} vs {low}");
    }

    fn tone(amp: f32, n: usize) -> Vec<i16> {
        (0..n).map(|i| ((i as f32 * 0.3).sin() * amp * 32767.0) as i16).collect()
    }

    #[test]
    fn level_is_zero_for_silence_and_high_for_speech() {
        assert_eq!(levels(&[0; CHUNK], 4), vec![0.0; 4]);
        let loud = levels(&tone(0.5, CHUNK), 4);
        assert!(loud.iter().all(|l| *l > 0.9), "{loud:?}");
        let quiet = levels(&tone(0.01, CHUNK), 1)[0];
        assert!(quiet > 0.0 && quiet < 0.6, "{quiet}");
    }

    #[test]
    fn meter_keeps_the_newest_bars() {
        let mut m = Meter::new(3);
        assert_eq!(m.bars(), vec![0.0; 3]);
        m.push(&[0.1, 0.2]);
        m.push(&[0.3, 0.4]);
        assert_eq!(m.bars(), vec![0.2, 0.3, 0.4]);
        m.clear();
        assert_eq!(m.bars(), vec![0.0; 3]);
    }

    #[test]
    fn chunker_emits_fixed_chunks() {
        let mut c = Chunker::new();
        assert!(c.push(&[0; 1000]).is_empty());
        let out = c.push(&[0; 2500]);
        assert_eq!(out.len(), 2);
        assert!(out.iter().all(|c| c.len() == CHUNK));
        assert_eq!(c.rest().len(), 300);
    }
}
