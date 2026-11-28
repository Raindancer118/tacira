//! Types text into whatever window has focus, the way a keyboard would. Works with any program,
//! including practice software that offers no interface.
use anyhow::{anyhow, Result};

pub trait Injector: Send {
    fn type_text(&mut self, text: &str) -> Result<()>;
    fn backspace(&mut self, count: usize) -> Result<()>;
    fn name(&self) -> &'static str;
}

/// wtype arguments for a text: newlines become Return key presses, a leading dash must not look like a flag.
pub fn wtype_args(text: &str) -> Vec<String> {
    let mut args = Vec::new();
    for (i, line) in text.split('\n').enumerate() {
        if i > 0 {
            args.extend(["-k".into(), "Return".into()]);
        }
        let mut rest = line;
        while let Some(stripped) = rest.strip_prefix('-') {
            args.extend(["-k".into(), "minus".into()]);
            rest = stripped;
        }
        if !rest.is_empty() {
            args.push(rest.into());
        }
    }
    args
}

pub fn backspace_args(tool: &str, count: usize) -> Vec<String> {
    match tool {
        "wtype" => (0..count).flat_map(|_| ["-k".to_string(), "BackSpace".to_string()]).collect(),
        _ => vec!["key".into(), "--repeat".into(), count.to_string(), "BackSpace".into()],
    }
}

struct CommandInjector {
    tool: &'static str,
}

impl CommandInjector {
    fn run(&self, args: Vec<String>) -> Result<()> {
        if args.is_empty() {
            return Ok(());
        }
        let status = std::process::Command::new(self.tool).args(&args).status()?;
        if status.success() { Ok(()) } else { Err(anyhow!("{} failed with {status}", self.tool)) }
    }
}

impl Injector for CommandInjector {
    fn type_text(&mut self, text: &str) -> Result<()> {
        match self.tool {
            "wtype" => self.run(wtype_args(text)),
            _ => self.run(vec!["type".into(), "--clearmodifiers".into(), "--delay".into(), "4".into(), "--".into(), text.into()]),
        }
    }

    fn backspace(&mut self, count: usize) -> Result<()> {
        if count == 0 {
            return Ok(());
        }
        self.run(backspace_args(self.tool, count))
    }

    fn name(&self) -> &'static str {
        self.tool
    }
}

#[cfg(not(target_os = "linux"))]
struct EnigoInjector(enigo::Enigo);

#[cfg(not(target_os = "linux"))]
impl Injector for EnigoInjector {
    fn type_text(&mut self, text: &str) -> Result<()> {
        use enigo::Keyboard;
        Ok(self.0.text(text)?)
    }

    fn backspace(&mut self, count: usize) -> Result<()> {
        use enigo::{Direction, Key, Keyboard};
        for _ in 0..count {
            self.0.key(Key::Backspace, Direction::Click)?;
        }
        Ok(())
    }

    fn name(&self) -> &'static str {
        "enigo"
    }
}

/// Picks what works on this desktop. On Wayland only a virtual keyboard (wtype) may type into other windows.
pub fn detect() -> Result<Box<dyn Injector>> {
    #[cfg(target_os = "linux")]
    {
        if std::env::var_os("WAYLAND_DISPLAY").is_some() {
            return if which::which("wtype").is_ok() {
                Ok(Box::new(CommandInjector { tool: "wtype" }))
            } else {
                Err(anyhow!("Wayland needs wtype to type text (pacman -S wtype / apt install wtype)"))
            };
        }
        if which::which("xdotool").is_ok() {
            return Ok(Box::new(CommandInjector { tool: "xdotool" }));
        }
        Err(anyhow!("no way to type text found: install xdotool (X11) or wtype (Wayland)"))
    }
    #[cfg(not(target_os = "linux"))]
    {
        Ok(Box::new(EnigoInjector(enigo::Enigo::new(&enigo::Settings::default())?)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[test]
    fn plain_text() {
        assert_eq!(wtype_args(" Hallo Welt."), s(&[" Hallo Welt."]));
    }

    #[test]
    fn newlines_become_return() {
        assert_eq!(wtype_args("Befund:\n\nunauffällig"), s(&["Befund:", "-k", "Return", "-k", "Return", "unauffällig"]));
    }

    #[test]
    fn leading_dash_is_not_a_flag() {
        assert_eq!(wtype_args("-5 mg"), s(&["-k", "minus", "5 mg"]));
        assert_eq!(wtype_args("a\n- b"), s(&["a", "-k", "Return", "-k", "minus", " b"]));
    }

    #[test]
    fn backspaces() {
        assert_eq!(backspace_args("wtype", 2), s(&["-k", "BackSpace", "-k", "BackSpace"]));
        assert_eq!(backspace_args("xdotool", 3), s(&["key", "--repeat", "3", "BackSpace"]));
    }
}
