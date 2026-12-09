//! The dictation list as the window shows it: filtered by the search, grouped by day, newest first.
use chrono::{DateTime, Datelike, Local, NaiveDate, TimeZone};

use crate::history::{minutes_saved, Dictation};

/// Long enough for two lines in the list.
pub const SNIPPET_CHARS: usize = 84;

#[derive(Debug, Clone, PartialEq, Default)]
pub struct ListRow {
    pub id: String,
    pub time: String,
    pub text: String,
    /// profile, shown only where it differs from the medical default
    pub tag: String,
    pub live: bool,
    /// day label above the first row of each day, else empty
    pub header: String,
    /// words and saved time, only on today's header
    pub header_note: String,
}

const MONTHS: [&str; 12] =
    ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];

fn local(t: i64) -> Option<DateTime<Local>> {
    Local.timestamp_opt(t, 0).single()
}

fn day_label(day: NaiveDate, today: NaiveDate) -> String {
    match (today - day).num_days() {
        0 => "Heute".into(),
        1 => "Gestern".into(),
        _ if day.year() == today.year() => format!("{}. {}", day.day(), MONTHS[day.month0() as usize]),
        _ => format!("{}. {} {}", day.day(), MONTHS[day.month0() as usize], day.year()),
    }
}

fn snippet(text: &str) -> String {
    let flat = text.split_whitespace().collect::<Vec<_>>().join(" ");
    if flat.is_empty() {
        return "(leer)".into();
    }
    let chars: Vec<char> = flat.chars().collect();
    if chars.len() <= SNIPPET_CHARS {
        flat
    } else {
        format!("{}…", chars[..SNIPPET_CHARS - 1].iter().collect::<String>().trim_end())
    }
}

/// "Heute, 10:42", "Gestern, 17:05", "7. Dezember, 10:42"
pub fn heading(d: &Dictation, now: i64) -> String {
    let (Some(t), Some(n)) = (local(d.started), local(now)) else { return String::new() };
    format!("{}, {}", day_label(t.date_naive(), n.date_naive()), t.format("%H:%M"))
}

pub fn words_label(words: usize) -> String {
    if words == 1 { "1 Wort".into() } else { format!("{words} Wörter") }
}

pub fn rows(items: &[Dictation], live: Option<&str>, query: &str, now: i64) -> Vec<ListRow> {
    let Some(today) = local(now).map(|t| t.date_naive()) else { return Vec::new() };
    let needle = query.trim().to_lowercase();
    let mut sorted: Vec<&Dictation> = items.iter().filter(|d| needle.is_empty() || d.text.to_lowercase().contains(&needle)).collect();
    sorted.sort_by(|a, b| b.started.cmp(&a.started));

    let today_words: usize = items.iter().filter(|d| local(d.started).map(|t| t.date_naive()) == Some(today)).map(Dictation::words).sum();
    let today_note = if today_words == 0 {
        String::new()
    } else {
        format!("{} · {:.0} min gespart", words_label(today_words), minutes_saved(today_words).max(1.0))
    };

    let mut last_day = None;
    sorted
        .into_iter()
        .map(|d| {
            let t = local(d.started);
            let day = t.map(|t| t.date_naive());
            let first = day != last_day;
            last_day = day;
            let header = if first { day.map(|day| day_label(day, today)).unwrap_or_default() } else { String::new() };
            ListRow {
                id: d.id.clone(),
                time: t.map(|t| t.format("%H:%M").to_string()).unwrap_or_default(),
                text: snippet(&d.text),
                tag: if d.profile == "allgemein" { "Allgemein".into() } else { String::new() },
                live: live == Some(d.id.as_str()),
                header_note: if first && day == Some(today) { today_note.clone() } else { String::new() },
                header,
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(y: i32, m: u32, d: u32, h: u32, min: u32) -> i64 {
        Local.with_ymd_and_hms(y, m, d, h, min, 0).single().unwrap().timestamp()
    }

    fn dict(id: &str, started: i64, profile: &str, text: &str) -> Dictation {
        Dictation { id: id.into(), started, profile: profile.into(), text: text.into() }
    }

    fn sample() -> (Vec<Dictation>, i64) {
        let now = at(2026, 12, 8, 11, 0);
        let items = vec![
            dict("a", at(2026, 12, 7, 17, 5), "medizin", "Zustand nach Appendektomie 2012."),
            dict("b", at(2026, 12, 8, 10, 42), "medizin", "Anamnese: Die Patientin klagt über Schmerzen."),
            dict("c", at(2026, 12, 8, 8, 37), "allgemein", "Hallo Jana, verschieben wir?"),
            dict("d", at(2026, 11, 30, 9, 0), "medizin", "Kontrolle der Laborwerte."),
            dict("e", at(2025, 12, 30, 9, 0), "medizin", "Altes Diktat."),
        ];
        (items, now)
    }

    #[test]
    fn grouped_by_day_newest_first_with_today_stats() {
        let (items, now) = sample();
        let r = rows(&items, Some("b"), "", now);
        let ids: Vec<&str> = r.iter().map(|r| r.id.as_str()).collect();
        assert_eq!(ids, ["b", "c", "a", "d", "e"]);
        let headers: Vec<&str> = r.iter().map(|r| r.header.as_str()).collect();
        assert_eq!(headers, ["Heute", "", "Gestern", "30. November", "30. Dezember 2025"]);
        assert_eq!(r[0].header_note, format!("10 Wörter · {:.0} min gespart", minutes_saved(10).max(1.0)));
        assert!(r[2].header_note.is_empty());
        assert_eq!(r[0].time, "10:42");
        assert!(r[0].live && !r[1].live);
    }

    #[test]
    fn profile_tag_only_for_general() {
        let (items, now) = sample();
        let r = rows(&items, None, "", now);
        assert_eq!(r[0].tag, "");
        assert_eq!(r[1].tag, "Allgemein");
    }

    #[test]
    fn search_is_case_insensitive_and_keeps_day_headers() {
        let (items, now) = sample();
        let r = rows(&items, None, "  LABOR ", now);
        assert_eq!(r.len(), 1);
        assert_eq!((r[0].id.as_str(), r[0].header.as_str()), ("d", "30. November"));
        assert!(rows(&items, None, "gibt es nicht", now).is_empty());
    }

    #[test]
    fn stats_count_all_of_today_even_when_filtered() {
        let (items, now) = sample();
        let r = rows(&items, None, "jana", now);
        assert_eq!(r[0].header, "Heute");
        assert!(r[0].header_note.starts_with("10 Wörter"));
    }

    #[test]
    fn no_note_on_a_quiet_day() {
        let now = at(2026, 12, 8, 11, 0);
        let r = rows(&[dict("x", at(2026, 12, 8, 9, 0), "medizin", "")], None, "", now);
        assert_eq!(r[0].header_note, "");
        assert_eq!(r[0].text, "(leer)");
    }

    #[test]
    fn snippet_is_flat_and_bounded() {
        let long = "Wort ".repeat(60);
        let s = snippet(&format!("Befund:\n\n{long}"));
        assert!(s.starts_with("Befund: Wort"));
        assert!(s.chars().count() <= SNIPPET_CHARS);
        assert!(s.ends_with('…'));
    }

    #[test]
    fn headings_read_like_a_date() {
        let (items, now) = sample();
        assert_eq!(heading(&items[1], now), "Heute, 10:42");
        assert_eq!(heading(&items[0], now), "Gestern, 17:05");
        assert_eq!(heading(&items[3], now), "30. November, 09:00");
        assert_eq!(words_label(1), "1 Wort");
        assert_eq!(words_label(58), "58 Wörter");
    }
}
