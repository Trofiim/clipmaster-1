from pathlib import Path
import re
base = Path('ClipMasterAI-Android/app/src/main')
ap = base / 'java/com/clipmaster/ai/MainActivity.java'
hp = base / 'assets/index.html'
a = ap.read_text(encoding='utf-8')
h = hp.read_text(encoding='utf-8')
for imp in ['import java.io.BufferedReader;', 'import java.io.InputStreamReader;', 'import java.io.OutputStream;', 'import java.nio.charset.StandardCharsets;']:
    if imp not in a:
        a = a.replace('import android.net.Uri;', 'import android.net.Uri;\n' + imp, 1)
helper = r'''
    private void sendAiAnalysis(String json) {
        final String safe = org.json.JSONObject.quote(json == null ? "{}" : json);
        web.post(() -> web.evaluateJavascript("window.onAiAnalysisResult && window.onAiAnalysisResult(" + safe + ")", null));
    }
    private String readAiBody(HttpURLConnection c) throws Exception {
        InputStream stream = c.getResponseCode() >= 400 ? c.getErrorStream() : c.getInputStream();
        if (stream == null) return "";
        StringBuilder out = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8))) {
            String line; while ((line = reader.readLine()) != null) out.append(line);
        }
        return out.toString();
    }
    private void analyzeSubtitlesWithHorde(String subtitles, int seconds, int count) {
        videoDownloadExecutor.execute(() -> {
            HttpURLConnection connection = null;
            try {
                String source = subtitles == null ? "" : subtitles.trim();
                if (source.length() < 30) throw new IllegalArgumentException("Файл субтитров пустой или слишком короткий.");
                if (source.length() > 12000) source = source.substring(0, 12000);
                String prompt = "Ты редактор коротких вертикальных видео. По субтитрам найди до " + Math.max(1, Math.min(10, count)) +
                    " наиболее интересных фрагментов длительностью около " + Math.max(5, Math.min(120, seconds)) +
                    " секунд. Используй только существующие таймкоды субтитров. Верни строго JSON-массив без Markdown: " +
                    "[{\"start_seconds\":12,\"end_seconds\":27,\"title\":\"Короткий заголовок\",\"reason\":\"Почему интересно\"}]. " +
                    "Время в секундах от начала видео; end_seconds больше start_seconds. Если моментов нет, верни [].\nСУБТИТРЫ:\n" + source;
                org.json.JSONObject payload = new org.json.JSONObject();
                payload.put("prompt", prompt);
                payload.put("params", new org.json.JSONObject().put("max_length", 450).put("max_context_length", 4096).put("temperature", 0.25));
                payload.put("allow_downgrade", true);
                connection = (HttpURLConnection) new URL("https://aihorde.net/api/v2/generate/text/async").openConnection();
                connection.setRequestMethod("POST"); connection.setConnectTimeout(20000); connection.setReadTimeout(30000); connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                connection.setRequestProperty("apikey", "0000000000");
                connection.setRequestProperty("Client-Agent", "ClipMasterAI:1.0:android-app");
                try (OutputStream out = connection.getOutputStream()) { out.write(payload.toString().getBytes(StandardCharsets.UTF_8)); }
                int code = connection.getResponseCode(); String submitted = readAiBody(connection); connection.disconnect(); connection = null;
                if (code != 202 && (code < 200 || code >= 300)) throw new IllegalStateException("AI Horde ответил HTTP " + code + ": " + submitted);
                String id = new org.json.JSONObject(submitted).optString("id", "");
                if (id.isEmpty()) throw new IllegalStateException("AI Horde не вернул номер задания.");
                String answer = "";
                for (int attempt = 0; attempt < 160; attempt++) {
                    Thread.sleep(2500L);
                    connection = (HttpURLConnection) new URL("https://aihorde.net/api/v2/generate/text/status/" + id).openConnection();
                    connection.setConnectTimeout(15000); connection.setReadTimeout(20000);
                    connection.setRequestProperty("Client-Agent", "ClipMasterAI:1.0:android-app");
                    code = connection.getResponseCode(); String statusBody = readAiBody(connection); connection.disconnect(); connection = null;
                    if (code < 200 || code >= 300) throw new IllegalStateException("Ошибка проверки AI Horde: HTTP " + code);
                    org.json.JSONObject status = new org.json.JSONObject(statusBody);
                    if (status.optBoolean("faulted", false)) throw new IllegalStateException("AI Horde не смог выполнить запрос. Попробуй позже.");
                    if (status.optBoolean("done", false)) {
                        org.json.JSONArray generations = status.optJSONArray("generations");
                        if (generations != null && generations.length() > 0) answer = generations.getJSONObject(0).optString("text", "");
                        break;
                    }
                }
                if (answer.trim().isEmpty()) throw new IllegalStateException("AI Horde пока не ответил. Возможно, очередь перегружена.");
                sendAiAnalysis(new org.json.JSONObject().put("ok", true).put("text", answer).toString());
            } catch (Exception e) {
                try { sendAiAnalysis(new org.json.JSONObject().put("ok", false).put("message", e.getMessage() == null ? "Ошибка AI." : e.getMessage()).toString()); }
                catch (Exception ignored) { sendAiAnalysis("{\"ok\":false,\"message\":\"Ошибка AI\"}"); }
            } finally { if (connection != null) connection.disconnect(); }
        });
    }
'''
if 'private void analyzeSubtitlesWithHorde(' not in a:
    marker = '    public class VideoBridge {'
    if a.count(marker) != 1: raise SystemExit('MainActivity VideoBridge anchor missing')
    a = a.replace(marker, helper + '\n' + marker, 1)
bridge = r'''
                  @JavascriptInterface
                  public void analyzeSubtitles(String subtitles, int seconds, int count) {
                      MainActivity.this.analyzeSubtitlesWithHorde(subtitles, seconds, count);
                  }
'''
if 'public void analyzeSubtitles(String subtitles' not in a:
    end = a.rfind('\n    }\n}')
    if end < 0: raise SystemExit('VideoBridge closing anchor missing')
    a = a[:end] + '\n' + bridge + a[end:]
ap.write_text(a, encoding='utf-8')
panel = '''
          <section style="margin-top:20px;padding:15px;background:#23242b;border:1px solid #44454d;border-radius:16px">
            <h2>AI-анализ субтитров</h2>
            <label for="subtitleFile">Файл субтитров SRT или VTT</label>
            <input type="file" id="subtitleFile" accept=".srt,.vtt,.txt,text/plain">
            <p style="font-size:13px;color:#b7b7c1">AI анализирует текст с таймкодами. Само видео на сервер не отправляется.</p>
            <button type="button" id="analyzeSubtitles">Найти интересные моменты с AI</button>
            <div id="aiStatus" style="margin-top:10px;font-size:13px;color:#b9aaff">Бесплатная очередь AI Horde; ожидание может занять несколько минут.</div>
            <div id="aiResults"></div>
          </section>
'''
if 'id="subtitleFile"' not in h:
    anchor = '<button onclick="startCutting()">Начать нарезку</button>'
    if h.count(anchor) != 1: raise SystemExit('HTML cutting button anchor missing')
    h = h.replace(anchor, panel + '\n' + anchor, 1)
js = r'''
let cmSubtitleText = '';
let cmSubtitleMax = 0;
document.getElementById('subtitleFile').addEventListener('change', function() {
  const file = this.files && this.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = function() {
    cmSubtitleText = String(reader.result || '');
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
    document.getElementById('aiStatus').textContent = cmSubtitleMax > 0 ? 'Субтитры загружены. Длительность: ' + Math.round(cmSubtitleMax) + ' сек.' : 'Не найдены таймкоды SRT/VTT.';
  };
  reader.readAsText(file);
});
function cmBuildFallbackMoments() {
  const cueRegex = /(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*[\r\n]+([\s\S]*?)(?=\r?\n\r?\n|\r?\n\d+\s*\r?\n|$)/g;
  const cues = [];
  let match;
  while ((match = cueRegex.exec(cmSubtitleText)) !== null) {
    const start = Number(match[1])*3600 + Number(match[2])*60 + Number(match[3]) + Number(match[4])/1000;
    const end = Number(match[5])*3600 + Number(match[6])*60 + Number(match[7]) + Number(match[8])/1000;
    const text = String(match[9] || '').replace(/\s+/g,' ').trim();
    if (end > start && text) cues.push({start:start,end:end,text:text});
  }
  if (!cues.length) return [];
  const wanted = Math.max(8, Math.min(120, parseInt(document.getElementById('seconds').value,10) || 15));
  const maxCount = Math.max(1, Math.min(10, parseInt(document.getElementById('count').value,10) || 5));
  const terms = ['почему','важно','ошибка','секрет','никогда','самый','самая','потому','деньги','проблем','результат','неожидан','вопрос','ответ','однако','главное','запомните','представьте','впервые','лучше','хуже','вывод','итог','на самом деле','но ','если ','как сделать','что делать','это значит'];
  const candidates = [];
  const duration = Math.max(cmSubtitleMax, cues[cues.length-1].end);
  const step = Math.max(3, wanted * 0.45);
  for (let start=0; start < duration; start += step) {
    const end = Math.min(duration, start + wanted);
    if (end-start < Math.min(6,wanted*0.55)) continue;
    const chosen = cues.filter(c => c.end > start && c.start < end);
    if (!chosen.length) continue;
    const text = chosen.map(c=>c.text).join(' ');
    const lower = text.toLowerCase();
    let score = Math.min(text.length, 500) / 80;
    terms.forEach(term => { let pos=-1; while((pos=lower.indexOf(term,pos+1))>=0) score += term.length>6 ? 1.8 : 0.8; });
    if (/[!?]/.test(text)) score += 1.2;
    if (chosen.length >= 3) score += 0.7;
    candidates.push({start_seconds:Math.max(0,start),end_seconds:end,title:'Фрагмент '+(candidates.length+1),reason:'Автоматический подбор по содержанию и плотности речи.',score:score});
  }
  candidates.sort((a,b)=>b.score-a.score);
  const picked=[];
  for (const candidate of candidates) {
    if (picked.every(p=>candidate.end_seconds<=p.start_seconds || candidate.start_seconds>=p.end_seconds)) picked.push(candidate);
    if (picked.length>=maxCount) break;
  }
  picked.sort((a,b)=>a.start_seconds-b.start_seconds);
  return picked;
}

window.onAiAnalysisResult = function(raw) {
  let response; try { response = JSON.parse(raw); } catch(e) { document.getElementById('aiStatus').textContent = 'Ошибка чтения ответа AI.'; return; }
  if (!response.ok) { document.getElementById('aiStatus').textContent = 'Ошибка AI: ' + (response.message || 'повтори позже'); return; }
  let answer = String(response.text || '').trim().replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
  let items;
  try {
    const first = answer.indexOf('['), last = answer.lastIndexOf(']');
    if (first >= 0 && last > first) answer = answer.slice(first,last+1);
    items = JSON.parse(answer);
  } catch(e) {
    items = cmBuildFallbackMoments();
    if (!items.length) {
      document.getElementById('aiStatus').textContent = 'AI не вернул список моментов, а в субтитрах не удалось найти фрагменты.';
      document.getElementById('aiResults').textContent = answer.slice(0,1200);
      return;
    }
    document.getElementById('aiStatus').textContent = 'AI вернул неподходящий формат. Ниже — автоматический подбор по субтитрам на телефоне.';
  }
  const results = document.getElementById('aiResults'); results.innerHTML = '';
  const valid = (Array.isArray(items) ? items : []).filter(x => Number.isFinite(Number(x.start_seconds)) && Number.isFinite(Number(x.end_seconds)) && Number(x.start_seconds) >= 0 && Number(x.end_seconds) > Number(x.start_seconds) && Number(x.end_seconds) <= cmSubtitleMax + 1 && Number(x.end_seconds)-Number(x.start_seconds) <= 180).slice(0,10);
  if (!valid.length) { document.getElementById('aiStatus').textContent = 'Нет корректных моментов. Попробуй повторить анализ.'; return; }
  document.getElementById('aiStatus').textContent = 'Найдено моментов: ' + valid.length + '. Выбери фрагмент для нарезки.';
  valid.forEach(function(x, i) {
    const start = Number(x.start_seconds), end = Number(x.end_seconds);
    const card = document.createElement('div'); card.style.cssText = 'margin-top:12px;padding:12px;background:#292a31;border-radius:12px';
    const title = document.createElement('strong'); title.textContent = (i+1) + '. ' + String(x.title || 'Интересный момент');
    const time = document.createElement('p'); time.textContent = start.toFixed(1) + '–' + end.toFixed(1) + ' сек.';
    const reason = document.createElement('p'); reason.textContent = String(x.reason || '');
    const button = document.createElement('button'); button.textContent = 'Нарезать этот фрагмент';
    button.onclick = function() { if (!videoSelected) { document.getElementById('status').textContent = 'Сначала выбери исходное видео.'; return; } AndroidClipper.trimRange(start, end, document.getElementById('ratio').value); };
    card.append(title, time, reason, button); results.appendChild(card);
  });
};
document.getElementById('analyzeSubtitles').addEventListener('click', function() {
  if (!videoSelected) { document.getElementById('aiStatus').textContent = 'Сначала выбери исходное видео.'; return; }
  if (!cmSubtitleText || cmSubtitleMax <= 0) { document.getElementById('aiStatus').textContent = 'Сначала загрузи файл SRT/VTT с таймкодами.'; return; }
  document.getElementById('aiStatus').textContent = 'Отправляю субтитры в бесплатную AI-очередь. Ожидание может занять несколько минут...';
  document.getElementById('aiResults').innerHTML = '';
  AndroidClipper.analyzeSubtitles(cmSubtitleText, parseInt(document.getElementById('seconds').value,10), parseInt(document.getElementById('count').value,10));
});
'''
if 'window.onAiAnalysisResult = function(raw)' not in h:
    h = h.replace('</script>', js + '\n</script>', 1)
hp.write_text(h, encoding='utf-8')
print('AI subtitle analysis patch applied')
