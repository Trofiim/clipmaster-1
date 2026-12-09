from pathlib import Path
import re

base = Path("ClipMasterAI-Android/app/src/main")
activity_path = base / "java/com/clipmaster/ai/MainActivity.java"
html_path = base / "assets/index.html"
gradle_path = Path("ClipMasterAI-Android/app/build.gradle")
settings_path = Path("ClipMasterAI-Android/settings.gradle")

activity = activity_path.read_text(encoding="utf-8")
html = html_path.read_text(encoding="utf-8")

if not gradle_path.exists():
    raise SystemExit("Не найден app/build.gradle внутри распакованного проекта.")
if not settings_path.exists():
    raise SystemExit("Не найден settings.gradle внутри распакованного проекта.")

# Add the offline Russian speech engine libraries.
gradle = gradle_path.read_text(encoding="utf-8")
if "com.alphacephei:vosk-android" not in gradle:
    gradle += """
dependencies {
    implementation 'net.java.dev.jna:jna:5.18.1@aar'
    implementation 'com.alphacephei:vosk-android:0.3.75@aar'
}
"""
    gradle_path.write_text(gradle, encoding="utf-8")

# Make sure the Vosk Android AAR can be resolved from Maven Central.
settings = settings_path.read_text(encoding="utf-8")
if "mavenCentral()" not in settings:
    match = re.search(
        r"dependencyResolutionManagement\s*\{[\s\S]*?repositories\s*\{",
        settings
    )
    if match:
        insert_at = match.end()
        settings = settings[:insert_at] + "\n        mavenCentral()" + settings[insert_at:]
    else:
        match = re.search(r"(^|\n)\s*repositories\s*\{", settings)
        if not match:
            raise SystemExit("Не найден блок repositories в settings.gradle.")
        insert_at = match.end()
        settings = settings[:insert_at] + "\n        mavenCentral()" + settings[insert_at:]
    settings_path.write_text(settings, encoding="utf-8")

# Connect the native on-device transcription engine to the existing WebView bridge.
helpers = r'''
    private void sendTranscriptionProgress(String message) {
        final String safe = org.json.JSONObject.quote(message == null ? "" : message);
        web.post(() -> web.evaluateJavascript(
            "window.onTranscriptionProgress && window.onTranscriptionProgress(" + safe + ")", null));
    }

    private void sendTranscriptionResult(String subtitles, String error) {
        final String safeSubtitles = org.json.JSONObject.quote(subtitles == null ? "" : subtitles);
        final String safeError = org.json.JSONObject.quote(error == null ? "" : error);
        web.post(() -> web.evaluateJavascript(
            "window.onTranscriptionResult && window.onTranscriptionResult(" +
            safeSubtitles + "," + safeError + ")", null));
    }

    private void startVideoTranscription() {
        final Uri source = selectedVideo;
        if (source == null) {
            sendTranscriptionProgress("Сначала выбери исходное видео.");
            return;
        }
        videoDownloadExecutor.execute(() -> {
            try {
                String srt = VideoTranscriber.transcribe(
                    MainActivity.this,
                    source,
                    message -> sendTranscriptionProgress(message)
                );
                sendTranscriptionResult(srt, "");
            } catch (Exception e) {
                String message = e.getMessage() == null ? "Не удалось распознать речь." : e.getMessage();
                sendTranscriptionResult("", message);
            }
        });
    }
'''
if "private void startVideoTranscription()" not in activity:
    marker = "    public class VideoBridge {"
    if activity.count(marker) != 1:
        raise SystemExit("Не найден класс VideoBridge для подключения распознавания речи.")
    activity = activity.replace(marker, helpers + "\n" + marker, 1)

bridge_method = r'''
                  @JavascriptInterface
                  public void transcribeVideo() {
                      MainActivity.this.startVideoTranscription();
                  }
'''
if "public void transcribeVideo()" not in activity:
    bridge_end = activity.rfind("\n    }\n}")
    if bridge_end < 0:
        raise SystemExit("Не найден конец VideoBridge для добавления transcribeVideo().")
    activity = activity[:bridge_end] + "\n" + bridge_method + activity[bridge_end:]
activity_path.write_text(activity, encoding="utf-8")

# Add a one-tap automatic transcription option to the existing subtitle panel.
input_anchor = '<input type="file" id="subtitleFile" accept=".srt,.vtt,.txt,text/plain">'
auto_panel = r'''
            <button type="button" id="autoTranscribe">Создать субтитры автоматически из видео</button>
            <div id="transcribeStatus" style="margin-top:8px;font-size:13px;color:#b9aaff">
              Не нужны готовые файлы субтитров. При первом запуске загрузится русская модель (~45 МБ).
            </div>
'''
if 'id="autoTranscribe"' not in html:
    if html.count(input_anchor) != 1:
        raise SystemExit("Не найдено поле загрузки SRT/VTT в index.html.")
    html = html.replace(input_anchor, input_anchor + "\n" + auto_panel, 1)

transcription_js = r'''
window.onTranscriptionProgress = function(message) {
  document.getElementById('transcribeStatus').textContent = String(message || '');
};
window.onTranscriptionResult = function(srt, error) {
  if (error) {
    document.getElementById('transcribeStatus').textContent = 'Ошибка распознавания: ' + error;
    return;
  }
  cmSubtitleText = String(srt || '');
  cmSubtitleMax = 0;
  let m;
  const longTime = /(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})/g;
  while ((m = longTime.exec(cmSubtitleText)) !== null) {
    const t = Number(m[5])*3600 + Number(m[6])*60 + Number(m[7]) + Number(m[8])/1000;
    if (t > cmSubtitleMax) cmSubtitleMax = t;
  }
  const shortTime = /(\d{2}):(\d{2})[.](\d{3})\s*-->\s*(\d{2}):(\d{2})[.](\d{3})/g;
  while ((m = shortTime.exec(cmSubtitleText)) !== null) {
    const t = Number(m[4])*60 + Number(m[5]) + Number(m[6])/1000;
    if (t > cmSubtitleMax) cmSubtitleMax = t;
  }
  if (cmSubtitleMax <= 0) {
    document.getElementById('transcribeStatus').textContent = 'Речь не распознана. Попробуй другое видео или проверь наличие звука.';
    return;
  }
  document.getElementById('transcribeStatus').textContent =
    'Готово! Созданы субтитры (' + Math.round(cmSubtitleMax) + ' сек.). Теперь нажми «Найти интересные моменты с AI».';
  document.getElementById('aiStatus').textContent = 'Автоматические субтитры готовы. Можно запускать AI-анализ.';
};
document.getElementById('autoTranscribe').addEventListener('click', function() {
  if (!videoSelected) {
    document.getElementById('transcribeStatus').textContent = 'Сначала выбери исходное видео.';
    return;
  }
  document.getElementById('transcribeStatus').textContent =
    'Запускаю распознавание. При первом использовании загружается модель около 45 МБ; оставь интернет включённым.';
  if (!window.AndroidClipper || typeof AndroidClipper.transcribeVideo !== 'function') {
    document.getElementById('transcribeStatus').textContent = 'Функция появится после установки обновлённого APK.';
    return;
  }
  AndroidClipper.transcribeVideo();
});
'''
if "window.onTranscriptionResult = function(srt, error)" not in html:
    if "</script>" not in html:
        raise SystemExit("Не найден конец скрипта в index.html.")
    html = html.replace("</script>", transcription_js + "\n</script>", 1)

html_path.write_text(html, encoding="utf-8")
print("ClipMaster offline Russian speech-to-text integration patch applied.")
