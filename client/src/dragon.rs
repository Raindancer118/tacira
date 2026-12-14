//! Import of a Dragon word list (Vokabular-Center > Export, TXT): one entry per line, optional header
//! `@Version=Plato`, spoken form after `\\` (older lists: `\`). Written forms go to the vocabulary,
//! spoken forms become replacements, so "em be" still ends up as "MB".

#[derive(Debug, Default, PartialEq)]
pub struct WordList {
    pub words: Vec<String>,
    /// (spoken, written)
    pub spoken: Vec<(String, String)>,
}

/// Dragon writes these files in the Windows code page or as UTF-16 depending on version.
pub fn decode(bytes: &[u8]) -> String {
    let utf16 = |b: &[u8], le: bool| {
        let units: Vec<u16> = b.chunks_exact(2)
            .map(|c| if le { u16::from_le_bytes([c[0], c[1]]) } else { u16::from_be_bytes([c[0], c[1]]) })
            .collect();
        String::from_utf16_lossy(&units)
    };
    match bytes {
        [0xFF, 0xFE, rest @ ..] => utf16(rest, true),
        [0xFE, 0xFF, rest @ ..] => utf16(rest, false),
        [0xEF, 0xBB, 0xBF, rest @ ..] => String::from_utf8_lossy(rest).into_owned(),
        _ => match std::str::from_utf8(bytes) {
            Ok(s) => s.to_owned(),
            Err(_) => bytes.iter().map(|&b| windows_1252(b)).collect(),
        },
    }
}

fn windows_1252(b: u8) -> char {
    const HIGH: [char; 32] = [
        '€', '\u{81}', '‚', 'ƒ', '„', '…', '†', '‡', 'ˆ', '‰', 'Š', '‹', 'Œ', '\u{8d}', 'Ž', '\u{8f}',
        '\u{90}', '‘', '’', '“', '”', '•', '–', '—', '˜', '™', 'š', '›', 'œ', '\u{9d}', 'ž', 'Ÿ',
    ];
    match b {
        0x80..=0x9F => HIGH[(b - 0x80) as usize],
        _ => b as char,
    }
}

pub fn parse(text: &str) -> WordList {
    let mut list = WordList::default();
    for line in text.lines().map(str::trim) {
        if line.is_empty() || line.starts_with("@Version") {
            continue;
        }
        let (written, spoken) = match line.split_once("\\\\").or_else(|| line.split_once('\\')) {
            Some((w, s)) => (w.trim(), Some(s.trim())),
            None => (line, None),
        };
        if written.is_empty() || list.words.iter().any(|w| w == written) {
            continue;
        }
        list.words.push(written.to_owned());
        if let Some(spoken) = spoken.filter(|s| !s.is_empty() && *s != written) {
            list.spoken.push((spoken.to_owned(), written.to_owned()));
        }
    }
    list
}

/// Appends what is new to the two list texts. Returns the new texts and how many entries were added.
pub fn merge(vocabulary: &str, replacements: &str, list: &WordList) -> (String, String, usize) {
    let known: std::collections::HashSet<&str> = vocabulary.lines().map(str::trim).collect();
    let known_spoken: std::collections::HashSet<String> = replacements.lines()
        .filter_map(|l| l.split_once("=>"))
        .map(|(wrong, _)| wrong.trim().to_lowercase())
        .collect();
    let (mut vocab, mut repl, mut added) = (vocabulary.to_owned(), replacements.to_owned(), 0);
    let push = |text: &mut String, line: &str| {
        if !text.is_empty() && !text.ends_with('\n') {
            text.push('\n');
        }
        text.push_str(line);
        text.push('\n');
    };
    for word in list.words.iter().filter(|w| !known.contains(w.as_str())) {
        push(&mut vocab, word);
        added += 1;
    }
    for (spoken, written) in list.spoken.iter().filter(|(s, _)| !known_spoken.contains(&s.to_lowercase())) {
        push(&mut repl, &format!("{spoken} => {written}"));
    }
    (vocab, repl, added)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_words_and_spoken_forms() {
        let list = parse("@Version=Plato\r\nCholezystolithiasis\r\nMB\\\\em be\r\n\r\nDr. Müller\\Doktor Müller\r\n");
        assert_eq!(list.words, ["Cholezystolithiasis", "MB", "Dr. Müller"]);
        assert_eq!(list.spoken, [("em be".into(), "MB".into()), ("Doktor Müller".into(), "Dr. Müller".into())]);
    }

    #[test]
    fn decodes_utf16_utf8_and_windows_1252() {
        let utf16: Vec<u8> = [0xFF, 0xFE].into_iter().chain("Übelkeit".encode_utf16().flat_map(u16::to_le_bytes)).collect();
        assert_eq!(decode(&utf16), "Übelkeit");
        assert_eq!(decode("\u{feff}Übelkeit".as_bytes()), "Übelkeit");
        assert_eq!(decode("Übelkeit".as_bytes()), "Übelkeit");
        assert_eq!(decode(b"\xdcbelkeit \x96 Gr\xfc\xdfe"), "Übelkeit – Grüße");
    }

    #[test]
    fn merge_skips_what_is_already_there() {
        let list = parse("Myokard\nMB\\\\em be\nSinusrhythmus\n");
        let (vocab, repl, added) = merge("# eigene Begriffe\nMyokard", "em be => MB\n", &list);
        assert_eq!(vocab, "# eigene Begriffe\nMyokard\nMB\nSinusrhythmus\n");
        assert_eq!(repl, "em be => MB\n");
        assert_eq!(added, 2);
        let (_, _, again) = merge(&vocab, &repl, &list);
        assert_eq!(again, 0);
    }
}
