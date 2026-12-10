from pathlib import Path
import re

p = Path("ClipMasterAI-Android/app/src/main/java/com/clipmaster/ai/VideoTrimmer.java")
s = p.read_text(encoding="utf-8")

# Parse both SRT (HH:MM:SS,mmm) and VTT (MM:SS.mmm) without fragile regex escaping.
start = s.find("    private static long parseSrtTime(String value) {")
end = s.find("\n    private static List<SubtitleCue> parseSubtitleCues", start)
if start < 0 or end < 0:
    raise SystemExit("Не найден parseSrtTime.")
time_parser = r'''
    private static long parseSrtTime(String value) {
        return parseSubtitleTimestamp(value);
    }

    private static long parseSrtTimeFlexible(String value) {
        return parseSubtitleTimestamp(value);
    }

    private static long parseSubtitleTimestamp(String value) {
        try {
            String normalized = value.trim().replace(',', '.');
            int dot = normalized.lastIndexOf('.');
            if (dot < 0) return -1;
            String clock = normalized.substring(0, dot);
            String millisText = normalized.substring(dot + 1);
            while (millisText.length() < 3) millisText += "0";
            if (millisText.length() > 3) millisText = millisText.substring(0, 3);
            long millis = Long.parseLong(millisText);
            String[] parts = clock.split(":");
            if (parts.length == 2) {
                return Long.parseLong(parts[0]) * 60000L
                    + Long.parseLong(parts[1]) * 1000L + millis;
            }
            if (parts.length == 3) {
                return Long.parseLong(parts[0]) * 3600000L
                    + Long.parseLong(parts[1]) * 60000L
                    + Long.parseLong(parts[2]) * 1000L + millis;
            }
        } catch (Exception ignored) {}
        return -1;
    }
'''
s = s[:start] + time_parser + s[end:]

# Be tolerant of SRT cue numbering and VTT header/metadata lines.
s = s.replace(
    'String normalized = source.replace("\\\\r", "");',
    'String normalized = source.replace("\\\\r", "").replaceFirst("(?s)^\\\\uFEFF?WEBVTT[^\\\\n]*\\\\n", "");'
)

# Keep the entire horizontal image in the 9:16 frame (letterbox/pillarbox, never crop).
s = s.replace(
    "Presentation.LAYOUT_SCALE_TO_FIT_WITH_CROP",
    "Presentation.LAYOUT_SCALE_TO_FIT"
)

p.write_text(s, encoding="utf-8")
print("Fixed SRT/VTT timestamp parsing and retained no-crop vertical fit.")
