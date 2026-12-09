from pathlib import Path
import re

base = Path("ClipMasterAI-Android/app/src/main")
activity_path = base / "java/com/clipmaster/ai/MainActivity.java"
trimmer_path = base / "java/com/clipmaster/ai/VideoTrimmer.java"
manifest_path = base / "AndroidManifest.xml"

activity = activity_path.read_text(encoding="utf-8")
if "private boolean choosingVideo" not in activity:
    activity = activity.replace(
        "private static final int PICK_VIDEO = 1001;",
        "private static final int PICK_VIDEO = 1001;\n              private boolean choosingVideo = true;"
    )

old_chooser = re.compile(
    r"fileCallback = callback;\s*Intent intent = new Intent\(\s*Intent\.ACTION_GET_CONTENT\s*\);\s*"
    r"intent\.setType\(\"video/\*\"\);\s*intent\.addCategory\(\s*Intent\.CATEGORY_OPENABLE\s*\);\s*"
    r"startActivityForResult\(\s*intent,\s*PICK_VIDEO\s*\);"
)
new_chooser = """fileCallback = callback;
                          choosingVideo = true;
                          String[] accepted = params.getAcceptTypes();
                          if (accepted != null && accepted.length > 0) {
                              choosingVideo = false;
                              for (String type : accepted) {
                                  if (type != null && (type.contains("video") || type.equals("*/*"))) {
                                      choosingVideo = true;
                                  }
                              }
                          }
                          try {
                              Intent intent = params.createIntent();
                              intent.addCategory(Intent.CATEGORY_OPENABLE);
                              startActivityForResult(intent, PICK_VIDEO);
                          } catch (Exception chooserError) {
                              if (fileCallback != null) {
                                  fileCallback.onReceiveValue(null);
                                  fileCallback = null;
                              }
                              sendResult("Не удалось открыть выбор файла: " + chooserError.getMessage());
                          }"""
activity, n = old_chooser.subn(new_chooser, activity, count=1)
if n != 1:
    raise SystemExit("Не удалось обновить выбор файлов Android. Сборку остановили без изменений.")

activity = activity.replace(
    "selectedVideo = result;",
    """if (result != null && choosingVideo) {
                          selectedVideo = result;
                      }
                      choosingVideo = true;""",
    1
)

bridge_methods = r'''
                  @JavascriptInterface
                  public void trimRange(double startSeconds, double endSeconds, String ratio) {
                      runOnUiThread(() -> {
                          if (selectedVideo == null) {
                              sendResult("Сначала выберите исходное видео.");
                              return;
                          }
                          if (Double.isNaN(startSeconds) || Double.isNaN(endSeconds) || endSeconds <= startSeconds) {
                              sendResult("Проверьте начало и конец фрагмента.");
                              return;
                          }
                          long startMs = Math.max(0L, Math.round(startSeconds * 1000.0));
                          long endMs = Math.max(startMs + 1000L, Math.round(endSeconds * 1000.0));
                          VideoTrimmer.trimRange(
                              MainActivity.this, selectedVideo, startMs, endMs, ratio,
                              new VideoTrimmer.Callback() {
                                  @Override public void onSuccess(String message) { sendResult(message); }
                                  @Override public void onError(String message) { sendResult("Ошибка: " + message); }
                              }
                          );
                      });
                  }

                  @JavascriptInterface
                  public void shareLatestClip(String caption) {
                      runOnUiThread(() -> {
                          String saved = MainActivity.this.getSharedPreferences("ClipMasterAI", MODE_PRIVATE)
                              .getString("last_clip_uri", null);
                          if (saved == null || saved.isEmpty()) {
                              sendResult("Сначала создай и сохрани клип.");
                              return;
                          }
                          try {
                              Uri clipUri = Uri.parse(saved);
                              Intent share = new Intent(Intent.ACTION_SEND);
                              share.setType("video/mp4");
                              share.putExtra(Intent.EXTRA_STREAM, clipUri);
                              if (caption != null && !caption.trim().isEmpty()) {
                                  share.putExtra(Intent.EXTRA_TEXT, caption.trim());
                              }
                              share.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                              share.setClipData(android.content.ClipData.newRawUri("ClipMaster video", clipUri));
                              startActivity(Intent.createChooser(share, "Выбери TikTok, Instagram или YouTube Shorts"));
                              sendResult("Открылось системное меню Android. Выбери платформу и заверши публикацию там.");
                          } catch (Exception e) {
                              sendResult("Не удалось открыть меню публикации: " + e.getMessage());
                          }
                      });
                  }

                  @JavascriptInterface
                  public void copyText(String text) {
                      runOnUiThread(() -> {
                          try {
                              android.content.ClipboardManager clipboard =
                                  (android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                              clipboard.setPrimaryClip(android.content.ClipData.newPlainText("ClipMaster", text == null ? "" : text));
                              android.widget.Toast.makeText(MainActivity.this, "Текст скопирован", android.widget.Toast.LENGTH_SHORT).show();
                          } catch (Exception e) {
                              sendResult("Не удалось скопировать текст: " + e.getMessage());
                          }
                      });
                  }

                  @JavascriptInterface
                  public void openExternal(String address) {
                      runOnUiThread(() -> {
                          try {
                              Uri target = Uri.parse(address);
                              if (!"https".equalsIgnoreCase(target.getScheme())) {
                                  sendResult("Для рекламной ссылки разрешён только HTTPS.");
                                  return;
                              }
                              startActivity(new Intent(Intent.ACTION_VIEW, target));
                          } catch (Exception e) {
                              sendResult("Не удалось открыть ссылку: " + e.getMessage());
                          }
                      });
                  }
'''
if "shareLatestClip(String caption)" not in activity:
    bridge_end = activity.rfind("\n              }\n          }")
    if bridge_end < 0:
        raise SystemExit("Не найден конец VideoBridge.")
    activity = activity[:bridge_end] + "\n" + bridge_methods + activity[bridge_end:]
activity_path.write_text(activity, encoding="utf-8")

trimmer = trimmer_path.read_text(encoding="utf-8")
if "public static void trimRange(" not in trimmer:
    insertion = "    private static void next("
    if trimmer.count(insertion) != 1:
        raise SystemExit("Не найден единственный метод next() в VideoTrimmer.")
    method = r'''
    public static void trimRange(
        Context context,
        Uri uri,
        long requestedStartMs,
        long requestedEndMs,
        String ratio,
        Callback callback
    ) {
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        try {
            retriever.setDataSource(context, uri);
            String durationText = retriever.extractMetadata(
                MediaMetadataRetriever.METADATA_KEY_DURATION
            );
            if (durationText == null) {
                callback.onError("Не удалось определить длительность исходного видео.");
                return;
            }
            long durationMs = Long.parseLong(durationText);
            if (durationMs < 1000L) {
                callback.onError("Исходное видео слишком короткое.");
                return;
            }
            long startMs = Math.max(0L, Math.min(requestedStartMs, durationMs - 1000L));
            long endMs = Math.max(startMs + 1000L, Math.min(requestedEndMs, durationMs));
            if (endMs <= startMs) {
                callback.onError("Некорректный диапазон клипа.");
                return;
            }
            float aspect;
            if ("9:16".equals(ratio)) {
                aspect = 9f / 16f;
            } else if ("1:1".equals(ratio)) {
                aspect = 1f;
            } else {
                aspect = 16f / 9f;
            }
            File folder = new File(context.getCacheDir(), "ClipMasterTemp");
            if (!folder.exists() && !folder.mkdirs()) {
                callback.onError("Не удалось подготовить временную папку.");
                return;
            }
            next(context, uri, folder,
                new long[]{startMs}, new long[]{endMs - startMs},
                0, 1, aspect, callback);
        } catch (Exception e) {
            callback.onError("Ошибка выделения фрагмента: " + e.getMessage());
        } finally {
            try { retriever.release(); } catch (Exception ignored) {}
        }
    }

'''
    trimmer = trimmer.replace(insertion, method + insertion, 1)

if 'putString("last_clip_uri"' not in trimmer:
    if trimmer.count("source.delete();") != 1:
        raise SystemExit("Не найдено место, где готовый клип сохраняется в MediaStore.")
    trimmer = trimmer.replace(
        "source.delete();",
        '''context.getSharedPreferences("ClipMasterAI", Context.MODE_PRIVATE)
                      .edit().putString("last_clip_uri", dest.toString()).apply();
                  source.delete();''',
        1
    )

trimmer = trimmer.replace('"/Clip Master AI"', '"/ClipMaster"')
trimmer = trimmer.replace('Movies/Clip Master AI', 'Movies/ClipMaster')
trimmer_path.write_text(trimmer, encoding="utf-8")

manifest = manifest_path.read_text(encoding="utf-8")
if "android.permission.INTERNET" not in manifest:
    manifest = re.sub(
        r"(<application\b)",
        '    <uses-permission android:name="android.permission.INTERNET" />\n\n    \1',
        manifest, count=1
    )
    manifest_path.write_text(manifest, encoding="utf-8")

print("ClipMaster patch OK: SRT picker, exact-range export, share sheet, internet permission.")
