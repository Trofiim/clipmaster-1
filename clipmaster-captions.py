from pathlib import Path
import re

base = Path("ClipMasterAI-Android/app/src/main")
activity_path = base / "java/com/clipmaster/ai/MainActivity.java"
trimmer_path = base / "java/com/clipmaster/ai/VideoTrimmer.java"
html_path = base / "assets/index.html"

activity = activity_path.read_text(encoding="utf-8")
trimmer = trimmer_path.read_text(encoding="utf-8")
html = html_path.read_text(encoding="utf-8")

# 1) Pass the recognized, time-coded SRT text together with each AI-selected range.
old_bridge = r'''VideoTrimmer.trimRange(
                              MainActivity.this, selectedVideo, startMs, endMs, ratio,
                              new VideoTrimmer.Callback()'''
new_bridge = r'''VideoTrimmer.trimRange(
                              MainActivity.this, selectedVideo, startMs, endMs, ratio,
                              getSubtitleTextForBurnIn(),
                              new VideoTrimmer.Callback()'''
if old_bridge in activity:
    activity = activity.replace(old_bridge, new_bridge, 1)
elif "getSubtitleTextForBurnIn()" not in activity:
    raise SystemExit("Не найден вызов VideoTrimmer.trimRange в MainActivity.")

helper = r'''
    private String getSubtitleTextForBurnIn() {
        return getSharedPreferences("ClipMasterAI", MODE_PRIVATE)
            .getString("generated_subtitles_srt", "");
    }
'''
if "getSubtitleTextForBurnIn()" not in activity:
    marker = "    public class VideoBridge {"
    if activity.count(marker) != 1:
        raise SystemExit("Не найден VideoBridge для хранения субтитров.")
    activity = activity.replace(marker, helper + "\n" + marker, 1)

# Store automatically generated SRT in native preferences before AI can select a clip.
old_result = 'String srt = VideoTranscriber.transcribe('
if old_result in activity and 'putString("generated_subtitles_srt"' not in activity:
    # Insert persistence immediately after transcribe(...) call closes.
    pattern = r'(String srt = VideoTranscriber\.transcribe\([\s\S]*?\);\s*)sendTranscriptionResult\(srt, ""\);'
    activity, n = re.subn(
        pattern,
        r'\1MainActivity.this.getSharedPreferences("ClipMasterAI", MODE_PRIVATE)\n                    .edit().putString("generated_subtitles_srt", srt).apply();\n                sendTranscriptionResult(srt, "");',
        activity, count=1
    )
    if n != 1:
        raise SystemExit("Не удалось сохранить автоматически созданные субтитры.")

# 2) Extend exact-range export with a subtitle argument, keeping the old API compatible.
if "import androidx.media3.effect.OverlayEffect;" not in trimmer:
    trimmer = trimmer.replace(
        "import androidx.media3.effect.Presentation;",
        """import androidx.media3.effect.Presentation;
          import androidx.media3.effect.CanvasOverlay;
          import androidx.media3.effect.OverlayEffect;
          import androidx.media3.effect.TextureOverlay;
          import android.graphics.Canvas;
          import android.graphics.Paint;
          import android.graphics.RectF;
          import android.graphics.Typeface;
          import android.graphics.Color;
          import android.text.TextPaint;
          import java.util.ArrayList;
          import java.util.List;
          import java.util.Arrays;"""
    )

# Add a backward-compatible overload, then route the subtitle-aware overload into a new export method.
sig = r'''    public static void trimRange(
        Context context,
        Uri uri,
        long requestedStartMs,
        long requestedEndMs,
        String ratio,
        Callback callback
    ) {'''
if sig not in trimmer:
    raise SystemExit("Не найден ожидаемый trimRange в VideoTrimmer.")

trimmer = trimmer.replace(
    sig,
    r'''    public static void trimRange(
        Context context,
        Uri uri,
        long requestedStartMs,
        long requestedEndMs,
        String ratio,
        Callback callback
    ) {
        trimRange(context, uri, requestedStartMs, requestedEndMs, ratio, "", callback);
    }

    public static void trimRange(
        Context context,
        Uri uri,
        long requestedStartMs,
        long requestedEndMs,
        String ratio,
        String subtitlesSrt,
        Callback callback
    ) {''',
    1
)

old_next = r'''            next(context, uri, folder,
                new long[]{startMs}, new long[]{endMs - startMs},
                0, 1, aspect, callback);'''
new_next = r'''            nextWithSubtitles(context, uri, folder, startMs, endMs - startMs,
                aspect, subtitlesSrt == null ? "" : subtitlesSrt, callback);'''
if old_next not in trimmer:
    raise SystemExit("Не найден запуск next() из trimRange.")

trimmer = trimmer.replace(old_next, new_next, 1)

methods = r'''
    private static final class SubtitleCue {
        final long startMs;
        final long endMs;
        final String text;
        SubtitleCue(long start, long end, String value) {
            startMs = start; endMs = end; text = value;
        }
    }

    private static long parseSrtTime(String value) {
        String normalized = value.trim().replace(',', '.');
        String[] parts = normalized.split(":");
        if (parts.length != 3) return -1;
        String[] sec = parts[2].split("\\.");
        if (sec.length != 2) return -1;
        try {
            return Long.parseLong(parts[0]) * 3600000L
                + Long.parseLong(parts[1]) * 60000L
                + Long.parseLong(sec[0]) * 1000L
                + Long.parseLong((sec[1] + "000").substring(0, 3));
        } catch (Exception e) { return -1; }
    }

    private static List<SubtitleCue> parseSubtitleCues(String srt) {
        List<SubtitleCue> cues = new ArrayList<>();
        if (srt == null || srt.trim().isEmpty()) return cues;
        String[] blocks = srt.replace("\r", "").split("\n\n+");
        for (String block : blocks) {
            String[] lines = block.split("\n");
            for (int i = 0; i < lines.length; i++) {
                String line = lines[i].trim();
                if (!line.contains("-->")) continue;
                String[] times = line.split("-->");
                if (times.length != 2) break;
                long start = parseSrtTime(times[0]);
                long end = parseSrtTime(times[1]);
                if (start < 0 || end <= start) break;
                StringBuilder caption = new StringBuilder();
                for (int j = i + 1; j < lines.length; j++) {
                    String part = lines[j].trim();
                    if (part.matches("\\d+")) continue;
                    if (!part.isEmpty()) {
                        if (caption.length() > 0) caption.append(' ');
                        caption.append(part);
                    }
                }
                if (caption.length() > 0) cues.add(new SubtitleCue(start, end, caption.toString()));
                break;
            }
        }
        return cues;
    }

    private static final class TimedSubtitleOverlay extends CanvasOverlay {
        private final List<SubtitleCue> cues;
        private final long clipStartMs;
        private final TextPaint textPaint = new TextPaint(Paint.ANTI_ALIAS_FLAG);
        private final Paint backgroundPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint shadowPaint = new Paint(Paint.ANTI_ALIAS_FLAG);

        TimedSubtitleOverlay(List<SubtitleCue> cues, long clipStartMs) {
            super(true);
            this.cues = cues;
            this.clipStartMs = clipStartMs;
            textPaint.setColor(Color.WHITE);
            textPaint.setTypeface(Typeface.create("sans-serif", Typeface.BOLD));
            textPaint.setTextAlign(Paint.Align.CENTER);
            backgroundPaint.setColor(0xB8000000);
            shadowPaint.setColor(0xFF000000);
            shadowPaint.setStyle(Paint.Style.STROKE);
            shadowPaint.setStrokeWidth(3.5f);
            shadowPaint.setTextAlign(Paint.Align.CENTER);
            shadowPaint.setTypeface(textPaint.getTypeface());
        }

        @Override
        public void onDraw(Canvas canvas, long presentationTimeUs) {
            long absoluteMs = clipStartMs + presentationTimeUs / 1000L;
            String caption = "";
            for (SubtitleCue cue : cues) {
                if (absoluteMs >= cue.startMs && absoluteMs <= cue.endMs) {
                    caption = cue.text;
                    break;
                }
            }
            if (caption.isEmpty()) return;

            int width = canvas.getWidth();
            int height = canvas.getHeight();
            float fontSize = Math.max(28f, width * 0.050f);
            textPaint.setTextSize(fontSize);
            shadowPaint.setTextSize(fontSize);
            float maxTextWidth = width * 0.84f;
            List<String> lines = new ArrayList<>();
            StringBuilder line = new StringBuilder();
            for (String word : caption.split("\\s+")) {
                String candidate = line.length() == 0 ? word : line + " " + word;
                if (textPaint.measureText(candidate) > maxTextWidth && line.length() > 0) {
                    lines.add(line.toString());
                    line.setLength(0);
                    line.append(word);
                } else {
                    if (line.length() > 0) line.append(' ');
                    line.append(word);
                }
            }
            if (line.length() > 0) lines.add(line.toString());
            if (lines.size() > 3) {
                lines = lines.subList(0, 3);
            }

            float lineHeight = fontSize * 1.22f;
            float totalHeight = lines.size() * lineHeight;
            float centerY = height * 0.80f;
            float top = centerY - totalHeight / 2f - fontSize * 0.42f;
            float bottom = centerY + totalHeight / 2f + fontSize * 0.35f;
            float left = width * 0.06f;
            float right = width * 0.94f;
            canvas.drawRoundRect(new RectF(left, top, right, bottom), 18f, 18f, backgroundPaint);
            float y = centerY - totalHeight / 2f + fontSize * 0.78f;
            for (String text : lines) {
                canvas.drawText(text, width / 2f + 2f, y + 2f, shadowPaint);
                canvas.drawText(text, width / 2f, y, textPaint);
                y += lineHeight;
            }
        }
    }

    private static void nextWithSubtitles(
        Context context, Uri uri, File folder, long startMs, long lengthMs,
        float aspect, String srt, Callback callback
    ) {
        File file = new File(folder, "clip_" + System.currentTimeMillis() + "_captioned.mp4");
        MediaItem item = new MediaItem.Builder()
            .setUri(uri)
            .setClippingConfiguration(new MediaItem.ClippingConfiguration.Builder()
                .setStartPositionMs(startMs)
                .setEndPositionMs(startMs + lengthMs)
                .build())
            .build();

        Presentation presentation = Presentation.createForAspectRatio(
            aspect, Presentation.LAYOUT_SCALE_TO_FIT_WITH_CROP);
        List<androidx.media3.common.Effect> videoEffects = new ArrayList<>();
        videoEffects.add(presentation);
        List<SubtitleCue> cues = parseSubtitleCues(srt);
        if (!cues.isEmpty()) {
            List<TextureOverlay> overlays = new ArrayList<>();
            overlays.add(new TimedSubtitleOverlay(cues, startMs));
            videoEffects.add(new OverlayEffect(overlays));
        }

        EditedMediaItem edited = new EditedMediaItem.Builder(item)
            .setEffects(new Effects(Collections.emptyList(), videoEffects))
            .build();

        Transformer transformer = new Transformer.Builder(context)
            .addListener(new Transformer.Listener() {
                @Override public void onCompleted(Composition composition, ExportResult result) {
                    try {
                        save(context, file);
                        callback.onSuccess(cues.isEmpty()
                            ? "Клип сохранён. Субтитры не найдены в распознанном тексте."
                            : "Готово! Клип сохранён с вшитыми субтитрами.");
                    } catch (Exception e) {
                        callback.onError("Ошибка сохранения клипа: " + e.getMessage());
                    }
                }
                @Override public void onError(Composition composition, ExportResult result, ExportException exception) {
                    callback.onError("Ошибка создания клипа с субтитрами: " + exception.getMessage());
                }
            }).build();
        transformer.start(edited, file.getAbsolutePath());
    }

'''
if "private static final class TimedSubtitleOverlay" not in trimmer:
    marker = "    private static void next("
    if trimmer.count(marker) != 1:
        raise SystemExit("Не найден метод next() для вставки рендерера субтитров.")
    trimmer = trimmer.replace(marker, methods + marker, 1)

# Mark the class as using Media3's unstable effect APIs.
if "import androidx.media3.common.util.UnstableApi;" not in trimmer:
    trimmer = trimmer.replace("import androidx.media3.common.MediaItem;", "import androidx.media3.common.MediaItem;\n          import androidx.media3.common.util.UnstableApi;")
if "@UnstableApi\n          public class VideoTrimmer" not in trimmer and "@UnstableApi public class VideoTrimmer" not in trimmer:
    trimmer = trimmer.replace("public class VideoTrimmer {", "@UnstableApi\n          public class VideoTrimmer {")

activity_path.write_text(activity, encoding="utf-8")
trimmer_path.write_text(trimmer, encoding="utf-8")

# Send the actual generated SRT along with each AI-selected clip.
old_call = "AndroidClipper.trimRange(start, end, document.getElementById('ratio').value);"
new_call = "AndroidClipper.trimRange(start, end, document.getElementById('ratio').value, cmSubtitleText);"
if old_call in html:
    html = html.replace(old_call, new_call, 1)
elif new_call not in html:
    raise SystemExit("Не найден JS-вызов нарезки AI-фрагмента.")
html_path.write_text(html, encoding="utf-8")

print("ClipMaster subtitle burn-in patch applied.")
