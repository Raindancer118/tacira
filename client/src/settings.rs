//! User settings in ~/.config/tacira/client.toml. Unknown or broken files fall back to defaults
//! instead of keeping the app from starting.
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Target {
    /// type into whatever program has focus
    Extern,
    /// write into Tacira's own editor
    Tacira,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    pub profile: String,
    pub punctuation: String,
    pub spelling: String,
    pub speed: String,
    pub target: Target,
    pub keep_history: bool,
    pub retention_days: u32,
    pub overlay: bool,
    /// recording pill while dictating into other programs: "kompakt" (wave only) or "text"
    pub pill: String,
    pub theme: String,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            profile: "medizin".into(),
            punctuation: "auto".into(),
            spelling: "neu".into(),
            speed: "auto".into(),
            target: Target::Extern,
            keep_history: true,
            // dictations can hold patient data; keep them only briefly unless the user decides otherwise
            retention_days: 7,
            overlay: true,
            pill: "text".into(),
            theme: "system".into(),
        }
    }
}

pub const PROFILES: [&str; 2] = ["medizin", "allgemein"];
pub const PUNCTUATION: [&str; 2] = ["auto", "spoken"];
pub const SPELLING: [&str; 2] = ["neu", "alt"];
pub const SPEED: [&str; 3] = ["auto", "genau", "schnell"];
pub const PILLS: [&str; 2] = ["kompakt", "text"];
pub const THEMES: [&str; 3] = ["system", "hell", "dunkel"];

impl Settings {
    pub fn load(path: &Path) -> Self {
        let Ok(text) = std::fs::read_to_string(path) else { return Self::default() };
        match toml::from_str::<Settings>(&text) {
            Ok(s) => s.sanitized(),
            Err(e) => {
                log::warn!("{}: {e}; using defaults", path.display());
                Self::default()
            }
        }
    }

    pub fn save(&self, path: &Path) -> std::io::Result<()> {
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir)?;
        }
        let text = toml::to_string(self).map_err(std::io::Error::other)?;
        write_atomic(path, text.as_bytes())
    }

    /// What the engine gets: auto writes general text with the quick model (~0.4 s), medical text with
    /// the accurate one, where a misheard dose matters more than speed.
    pub fn engine_speed(&self) -> &str {
        match self.speed.as_str() {
            "auto" if self.profile == "allgemein" => "schnell",
            "auto" => "genau",
            s => s,
        }
    }

    fn sanitized(mut self) -> Self {
        let d = Self::default();
        if !PROFILES.contains(&self.profile.as_str()) {
            self.profile = d.profile;
        }
        if !PUNCTUATION.contains(&self.punctuation.as_str()) {
            self.punctuation = d.punctuation;
        }
        if !SPELLING.contains(&self.spelling.as_str()) {
            self.spelling = d.spelling;
        }
        if !SPEED.contains(&self.speed.as_str()) {
            self.speed = d.speed;
        }
        if !PILLS.contains(&self.pill.as_str()) {
            self.pill = d.pill;
        }
        if !THEMES.contains(&self.theme.as_str()) {
            self.theme = d.theme;
        }
        self.retention_days = self.retention_days.clamp(1, 3650);
        self
    }
}

pub fn config_dir() -> PathBuf {
    std::env::var_os("TACIRA_CONFIG_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| dirs::config_dir().unwrap_or_else(|| PathBuf::from(".")).join("tacira"))
}

pub fn data_dir() -> PathBuf {
    std::env::var_os("TACIRA_DATA_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| dirs::data_dir().unwrap_or_else(|| PathBuf::from(".")).join("tacira"))
}

pub const SNIPPETS_FILE: &str = "bausteine.txt";
pub const DEFAULT_SNIPPETS: &str = "# Gruß\nMit freundlichen Grüßen\n";

/// Creates the snippet file with an example on first start, so what the window shows is also what the
/// engine knows. Returns true if it was created.
pub fn ensure_default_snippets(config_dir: &Path) -> std::io::Result<bool> {
    let path = config_dir.join(SNIPPETS_FILE);
    if path.exists() {
        return Ok(false);
    }
    std::fs::create_dir_all(config_dir)?;
    write_atomic(&path, DEFAULT_SNIPPETS.as_bytes())?;
    Ok(true)
}

/// Write to a temp file and rename, so a crash never leaves half a file behind.
pub fn write_atomic(path: &Path, data: &[u8]) -> std::io::Result<()> {
    let tmp = path.with_extension("tmp");
    std::fs::write(&tmp, data)?;
    std::fs::rename(tmp, path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_snippets_created_once_and_never_overwritten() {
        let dir = tempfile::tempdir().unwrap();
        assert!(ensure_default_snippets(dir.path()).unwrap());
        assert_eq!(std::fs::read_to_string(dir.path().join(SNIPPETS_FILE)).unwrap(), DEFAULT_SNIPPETS);
        std::fs::write(dir.path().join(SNIPPETS_FILE), "# Eigener\nText").unwrap();
        assert!(!ensure_default_snippets(dir.path()).unwrap());
        assert_eq!(std::fs::read_to_string(dir.path().join(SNIPPETS_FILE)).unwrap(), "# Eigener\nText");
    }

    #[test]
    fn missing_file_gives_defaults() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(Settings::load(&dir.path().join("nope.toml")), Settings::default());
    }

    #[test]
    fn round_trip() {
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("sub/client.toml");
        let s = Settings {
            profile: "allgemein".into(),
            spelling: "alt".into(),
            target: Target::Tacira,
            retention_days: 30,
            ..Default::default()
        };
        s.save(&p).unwrap();
        assert_eq!(Settings::load(&p), s);
    }

    #[test]
    fn speed_auto_is_fast_for_general_and_accurate_for_medical() {
        let mut s = Settings::default();
        assert_eq!(s.speed, "auto");
        assert_eq!(s.engine_speed(), "genau");
        s.profile = "allgemein".into();
        assert_eq!(s.engine_speed(), "schnell");
        s.speed = "genau".into();
        assert_eq!(s.engine_speed(), "genau");
        s.profile = "medizin".into();
        s.speed = "schnell".into();
        assert_eq!(s.engine_speed(), "schnell");
    }

    #[test]
    fn broken_file_gives_defaults() {
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("client.toml");
        std::fs::write(&p, "profile = [kaputt").unwrap();
        assert_eq!(Settings::load(&p), Settings::default());
    }

    #[test]
    fn invalid_values_are_corrected_and_missing_keys_defaulted() {
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("client.toml");
        std::fs::write(&p, "profile = \"kochen\"\nspelling = \"mittel\"\nspeed = \"turbo\"\nretention_days = 0\n").unwrap();
        let s = Settings::load(&p);
        assert_eq!(s.profile, "medizin");
        assert_eq!(s.spelling, "neu");
        assert_eq!(s.speed, "auto");
        assert_eq!(s.retention_days, 1);
        assert!(s.keep_history);
    }

    #[test]
    fn pill_and_theme_default_and_sanitize() {
        let d = Settings::default();
        assert_eq!((d.pill.as_str(), d.theme.as_str()), ("text", "system"));
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("client.toml");
        std::fs::write(&p, "pill = \"riesig\"\ntheme = \"pink\"\n").unwrap();
        let s = Settings::load(&p);
        assert_eq!((s.pill.as_str(), s.theme.as_str()), ("text", "system"));
        std::fs::write(&p, "pill = \"kompakt\"\ntheme = \"hell\"\n").unwrap();
        let s = Settings::load(&p);
        assert_eq!((s.pill.as_str(), s.theme.as_str()), ("kompakt", "hell"));
    }
}
