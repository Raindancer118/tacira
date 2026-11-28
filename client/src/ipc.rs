//! Single instance: the first Tacira listens on a local port; `tacira --toggle` from a desktop shortcut
//! just forwards the command there. Needed on Wayland, where apps get no global hotkeys.
use std::io::{BufRead, BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::time::Duration;

pub const PORT: u16 = 47616;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Command {
    Toggle,
    Show,
}

impl Command {
    pub fn parse(line: &str) -> Option<Self> {
        match line.trim() {
            "toggle" => Some(Self::Toggle),
            "show" => Some(Self::Show),
            _ => None,
        }
    }

    fn word(self) -> &'static str {
        match self {
            Self::Toggle => "toggle",
            Self::Show => "show",
        }
    }
}

/// Sends the command to a running instance. Ok(false) means nobody is running.
pub fn send(port: u16, cmd: Command) -> std::io::Result<bool> {
    let addr = std::net::SocketAddr::from(([127, 0, 0, 1], port));
    match TcpStream::connect_timeout(&addr, Duration::from_millis(300)) {
        Ok(mut s) => {
            writeln!(s, "tacira {}", cmd.word())?;
            Ok(true)
        }
        Err(e) if e.kind() == std::io::ErrorKind::ConnectionRefused => Ok(false),
        Err(e) if e.kind() == std::io::ErrorKind::TimedOut => Ok(false),
        Err(e) => Err(e),
    }
}

/// Listens for commands on a background thread and hands each to `on_command`.
pub fn listen(port: u16, on_command: impl Fn(Command) + Send + 'static) -> std::io::Result<()> {
    let listener = TcpListener::bind(("127.0.0.1", port))?;
    std::thread::Builder::new().name("tacira-ipc".into()).spawn(move || {
        for stream in listener.incoming().flatten() {
            let _ = stream.set_read_timeout(Some(Duration::from_secs(1)));
            let mut line = String::new();
            if BufReader::new(stream).read_line(&mut line).is_ok() {
                // the "tacira " prefix keeps random local clients on this port from toggling the mic
                if let Some(cmd) = line.strip_prefix("tacira ").and_then(Command::parse) {
                    on_command(cmd);
                }
            }
        }
    })?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use std::sync::mpsc;

    use super::*;

    #[test]
    fn nobody_running_is_reported() {
        assert!(!send(47699, Command::Toggle).unwrap());
    }

    #[test]
    fn command_reaches_listener() {
        let (tx, rx) = mpsc::channel();
        let tx = std::sync::Mutex::new(tx);
        listen(47698, move |c| tx.lock().unwrap().send(c).unwrap()).unwrap();
        assert!(send(47698, Command::Toggle).unwrap());
        assert_eq!(rx.recv_timeout(Duration::from_secs(2)).unwrap(), Command::Toggle);
        assert!(send(47698, Command::Show).unwrap());
        assert_eq!(rx.recv_timeout(Duration::from_secs(2)).unwrap(), Command::Show);
    }

    #[test]
    fn foreign_lines_are_ignored() {
        let (tx, rx) = mpsc::channel();
        let tx = std::sync::Mutex::new(tx);
        listen(47697, move |c| tx.lock().unwrap().send(c).unwrap()).unwrap();
        let mut s = TcpStream::connect(("127.0.0.1", 47697)).unwrap();
        writeln!(s, "GET / HTTP/1.1").unwrap();
        drop(s);
        assert!(rx.recv_timeout(Duration::from_millis(500)).is_err());
    }

    #[test]
    fn second_bind_fails() {
        listen(47696, |_| {}).unwrap();
        assert!(listen(47696, |_| {}).is_err());
    }
}
