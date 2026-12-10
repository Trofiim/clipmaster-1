from pathlib import Path
p=Path("ClipMasterAI-Android/app/src/main/java/com/clipmaster/ai/MainActivity.java")
s=p.read_text(encoding="utf-8")
old="public void trimRange(double startSeconds, double endSeconds, String ratio)"
new="public void trimRange(double startSeconds, double endSeconds, String ratio, String subtitlesSrt)"
if old in s:
    s=s.replace(old,new,1)
elif new not in s:
    raise SystemExit("Не найден trimRange bridge signature.")
s=s.replace("getSubtitleTextForBurnIn(),","(subtitlesSrt == null ? \"\" : subtitlesSrt),",1)
p.write_text(s,encoding="utf-8")
print("AI subtitle text is now passed into native clip export.")
