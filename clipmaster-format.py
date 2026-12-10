from pathlib import Path
import re

p = Path("ClipMasterAI-Android/app/src/main/java/com/clipmaster/ai/VideoTrimmer.java")
s = p.read_text(encoding="utf-8")

old = "Presentation.LAYOUT_SCALE_TO_FIT_WITH_CROP"
if old not in s:
    if "Presentation.LAYOUT_SCALE_TO_FIT" not in s:
        raise SystemExit("Не найден режим кадрирования Presentation.")
else:
    s = s.replace(old, "Presentation.LAYOUT_SCALE_TO_FIT")
    
# Replace SRT parser with a tolerant parser for SRT and WebVTT cue time formats.
start = s.find("    private static List<SubtitleCue> parseSubtitleCues(String srt) {")
end = s.find("\n    private static final class TimedSubtitleOverlay", start)
if start < 0 or end < 0:
    raise SystemExit("Не найден участок парсера субтитров.")
parser = r'''
    private static List<SubtitleCue> parseSubtitleCues(String source) {
        List<SubtitleCue> cues = new ArrayList<>();
        if (source == null || source.trim().isEmpty()) return cues;

        String normalized = source.replace("\r", "");
        java.util.regex.Pattern pattern = java.util.regex.Pattern.compile(
            "(?m)(\\d{1,2}:\\d{2}:\\d{2}[,.]\\d{3}|\\d{2}:\\d{2}[,.]\\d{3})\\s*-->\\s*" +
            "(\\d{1,2}:\\d{2}:\\d{2}[,.]\\d{3}|\\d{2}:\\d{2}[,.]\\d{3})[^\\n]*\\n" +
            "([\\s\\S]*?)(?=\\n\\s*\\n|\\n\\d+\\s*\\n|\\n\\d{1,2}:\\d{2}:\\d{2}[,.]\\d{3}\\s*-->|\\n\\d{2}:\\d{2}[,.]\\d{3}\\s*-->|$)"
        );
        java.util.regex.Matcher matcher = pattern.matcher(normalized);
        while (matcher.find()) {
            long start = parseSrtTimeFlexible(matcher.group(1));
            long end = parseSrtTimeFlexible(matcher.group(2));
            String caption = matcher.group(3)
                .replaceAll("<[^>]+>", "")
                .replaceAll("\\s+", " ")
                .trim();
            if (start >= 0 && end > start && !caption.isEmpty()) {
                cues.add(new SubtitleCue(start, end, caption));
            }
        }
        return cues;
    }

    private static long parseSrtTimeFlexible(String value) {
        String normalized = value.trim().replace(',', '.');
        String[] parts = normalized.split(":");
        try {
            if (parts.length == 2) {
                String[] sec = parts[1].split("\\\\.");
                if (sec.length != 2) return -1;
                return Long.parseLong(parts[0]) * 60000L
                    + Long.parseLong(sec[0]) * 1000L
                    + Long.parseLong((sec[1] + "000").substring(0, 3));
            }
            if (parts.length == 3) return parseSrtTime(normalized);
        } catch (Exception ignored) {}
        return -1;
    }
'''
s = s[:start] + parser + s[end:]

# Make the captions clearly readable over the lower portion of the 9:16 canvas.
s = s.replace("float centerY = height * 0.80f;", "float centerY = height * 0.78f;")
s = s.replace("float fontSize = Math.max(28f, width * 0.050f);", "float fontSize = Math.max(30f, width * 0.055f);")

p.write_text(s, encoding="utf-8")
print("Changed 9:16 layout to FIT (no crop) and hardened timed subtitle parsing.")
