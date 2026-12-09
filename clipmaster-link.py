from pathlib import Path
import re

base = Path("ClipMasterAI-Android/app/src/main")
activity_path = base / "java/com/clipmaster/ai/MainActivity.java"
html_path = base / "assets/index.html"
manifest_path = base / "AndroidManifest.xml"
activity = activity_path.read_text(encoding="utf-8")
html = html_path.read_text(encoding="utf-8")

for imp in [
    "import java.io.File;", "import java.io.FileOutputStream;", "import java.io.InputStream;",
    "import java.net.HttpURLConnection;", "import java.net.URL;", "import java.util.Locale;",
    "import java.util.concurrent.ExecutorService;", "import java.util.concurrent.Executors;"
]:
    if imp not in activity:
        activity = activity.replace("import android.net.Uri;", "import android.net.Uri;\n" + imp, 1)

field = "private boolean choosingVideo = true;"
if "videoDownloadExecutor" not in activity:
    if field not in activity: raise SystemExit("MainActivity field anchor missing")
    activity = activity.replace(field, field + "\n    private final ExecutorService videoDownloadExecutor = Executors.newSingleThreadExecutor();", 1)

helpers = r'''
    private void sendLinkResult(String message, boolean success) {
        final String safe = org.json.JSONObject.quote(message == null ? "" : message);
        web.post(() -> web.evaluateJavascript(
            "window.onVideoLinkResult && window.onVideoLinkResult(" + safe + "," + success + ")", null));
    }
    private void downloadVideoFromUrl(String address) {
        videoDownloadExecutor.execute(() -> {
            HttpURLConnection conn = null;
            File temp = null;
            File output = null;
            try {
                String value = address == null ? "" : address.trim();
                Uri parsed = Uri.parse(value);
                if (!"https".equalsIgnoreCase(parsed.getScheme()) || parsed.getHost() == null)
                    throw new IllegalArgumentException("Для загрузки нужна прямая HTTPS-ссылка на видео.");
                String host = parsed.getHost().toLowerCase(Locale.US);
                if (host.equals("youtube.com") || host.endsWith(".youtube.com") ||
                    host.equals("youtu.be") || host.endsWith(".youtube-nocookie.com"))
                    throw new IllegalArgumentException("YouTube открывается отдельно. Для нарезки нужен оригинальный видеофайл или прямая MP4-ссылка.");
                URL url = new URL(value);
                int status = -1;
                for (int i = 0; i < 5; i++) {
                    if (!"https".equalsIgnoreCase(url.getProtocol()))
                        throw new IllegalArgumentException("Перенаправление на HTTP запрещено.");
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setInstanceFollowRedirects(false);
                    conn.setConnectTimeout(20000);
                    conn.setReadTimeout(30000);
                    conn.setRequestProperty("User-Agent", "ClipMasterAI Android");
                    status = conn.getResponseCode();
                    if (status >= 300 && status < 400) {
                        String location = conn.getHeaderField("Location");
                        conn.disconnect();
                        conn = null;
                        if (location == null) throw new IllegalArgumentException("Нет адреса перенаправления.");
                        url = new URL(url, location);
                        continue;
                    }
                    break;
                }
                if (conn == null || status < 200 || status >= 300)
                    throw new IllegalArgumentException("Сервер не отдал видео. HTTP " + status);
                String type = conn.getContentType();
                String path = url.getPath() == null ? "" : url.getPath().toLowerCase(Locale.US);
                boolean extOk = path.endsWith(".mp4") || path.endsWith(".mov") ||
                    path.endsWith(".m4v") || path.endsWith(".webm");
                if ((type == null || !type.toLowerCase(Locale.US).startsWith("video/")) && !extOk)
                    throw new IllegalArgumentException("Нужна прямая ссылка на файл MP4/MOV/WebM.");
                long max = 500L * 1024L * 1024L;
                if (conn.getContentLengthLong() > max)
                    throw new IllegalArgumentException("Видео больше 500 МБ. Выбери файл на телефоне.");
                String ext = path.endsWith(".mov") ? ".mov" : path.endsWith(".webm") ? ".webm" : ".mp4";
                File dir = new File(getCacheDir(), "ClipMasterLinks");
                if (!dir.exists() && !dir.mkdirs()) throw new IllegalStateException("Не удалось создать временную папку.");
                String name = "link_" + System.currentTimeMillis();
                temp = new File(dir, name + ".part");
                output = new File(dir, name + ext);
                long total = 0;
                byte[] buffer = new byte[65536];
                try (InputStream in = conn.getInputStream(); FileOutputStream out = new FileOutputStream(temp)) {
                    int n;
                    while ((n = in.read(buffer)) != -1) {
                        total += n;
                        if (total > max) throw new IllegalArgumentException("Превышен лимит загрузки 500 МБ.");
                        out.write(buffer, 0, n);
                    }
                }
                if (total < 1024 || !temp.renameTo(output))
                    throw new IllegalStateException("Не удалось сохранить загруженное видео.");
                File ready = output;
                runOnUiThread(() -> {
                    selectedVideo = Uri.fromFile(ready);
                    sendLinkResult("Видео загружено (" + (ready.length() / 1048576) + " МБ). Можно начинать нарезку.", true);
                });
            } catch (Exception e) {
                if (temp != null) temp.delete();
                if (output != null) output.delete();
                sendLinkResult("Ошибка загрузки: " + e.getMessage(), false);
            } finally {
                if (conn != null) conn.disconnect();
            }
        });
    }
'''
if "private void downloadVideoFromUrl(String address)" not in activity:
    marker = "    public class VideoBridge {"
    if activity.count(marker) != 1: raise SystemExit("VideoBridge anchor missing")
    activity = activity.replace(marker, helpers + "\n" + marker, 1)

bridge = r'''
                  @JavascriptInterface
                  public void downloadVideoFromUrl(String address) {
                      MainActivity.this.downloadVideoFromUrl(address);
                  }
'''
if "public void downloadVideoFromUrl(String address)" not in activity:
    end = activity.rfind("\n              }\n          }")
    if end < 0: raise SystemExit("VideoBridge end missing")
    activity = activity[:end] + "\n" + bridge + activity[end:]
activity_path.write_text(activity, encoding="utf-8")

css = """
.link-panel{margin-top:14px;padding:14px;background:#23242b;border:1px solid #393a45;border-radius:16px}
.link-panel p{font-size:13px;line-height:1.45;color:#b8b8c5}
"""
if ".link-panel{" not in html:
    html = html.replace("</style>", css + "\n</style>", 1)
panel = """
          <section class="link-panel">
            <label for="videoLink">Или добавь видео по ссылке</label>
            <input id="videoLink" type="url" inputmode="url" placeholder="https://.../video.mp4 или ссылка YouTube">
            <button type="button" id="loadVideoLink">Загрузить / открыть ссылку</button>
            <p id="linkStatus">MP4/MOV/WebM загрузится на телефон. YouTube откроется для просмотра; скачивание YouTube-видео не выполняется.</p>
          </section>
"""
if 'id="videoLink"' not in html:
    anchor = '<input type="file" id="video" accept="video/*">'
    if html.count(anchor) != 1: raise SystemExit("Video picker anchor missing")
    html = html.replace(anchor, anchor + "\n" + panel, 1)

js = r'''
function clipMasterYouTubeId(value) {
  try {
    const u = new URL(value);
    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    if (host === "youtu.be") return u.pathname.split("/").filter(Boolean)[0] || "";
    if (host === "youtube.com" || host === "m.youtube.com") {
      if (u.pathname === "/watch") return u.searchParams.get("v") || "";
      const parts = u.pathname.split("/").filter(Boolean);
      if (["shorts","embed","live"].includes(parts[0]) && parts[1]) return parts[1];
    }
  } catch (e) {}
  return "";
}
window.onVideoLinkResult = function(message, ok) {
  document.getElementById("linkStatus").textContent = message;
  videoSelected = !!ok;
  if (ok) document.getElementById("status").textContent = "Видео получено по ссылке. Можно нарезать.";
};
document.getElementById("loadVideoLink").addEventListener("click", function() {
  const value = document.getElementById("videoLink").value.trim();
  if (!value) {
    document.getElementById("linkStatus").textContent = "Вставь ссылку.";
    return;
  }
  let u;
  try { u = new URL(value); } catch (e) {
    document.getElementById("linkStatus").textContent = "Проверь формат ссылки.";
    return;
  }
  if (u.protocol !== "https:") {
    document.getElementById("linkStatus").textContent = "Разрешены только HTTPS-ссылки.";
    return;
  }
  const id = clipMasterYouTubeId(value);
  if (id) {
    const watch = "https://www.youtube.com/watch?v=" + encodeURIComponent(id);
    if (window.AndroidClipper && typeof AndroidClipper.openExternal === "function") AndroidClipper.openExternal(watch);
    else window.open(watch, "_blank");
    document.getElementById("linkStatus").textContent =
      "YouTube-ссылка распознана и открыта. Для создания клипов выбери оригинальный файл на телефоне или прямую MP4/MOV-ссылку. YouTube API не разрешает скачивание видео без письменного разрешения.";
    return;
  }
  if (!window.AndroidClipper || typeof AndroidClipper.downloadVideoFromUrl !== "function") {
    document.getElementById("linkStatus").textContent = "Загрузка по прямой ссылке доступна после установки обновлённого APK.";
    return;
  }
  document.getElementById("linkStatus").textContent = "Загружаю видео на телефон (лимит 500 МБ)...";
  AndroidClipper.downloadVideoFromUrl(value);
});
'''
if "function clipMasterYouTubeId" not in html:
    html = html.replace("</script>", js + "\n</script>", 1)
html_path.write_text(html, encoding="utf-8")

manifest = manifest_path.read_text(encoding="utf-8")
if "android.permission.INTERNET" not in manifest:
    manifest = re.sub(r"(<application\b)", '    <uses-permission android:name="android.permission.INTERNET" />\n\n    \1', manifest, count=1)
    manifest_path.write_text(manifest, encoding="utf-8")
print("ClipMaster link import patch applied.")
