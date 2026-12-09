package com.clipmaster.ai;

import android.content.Context;
import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.AudioFormat;
import android.net.Uri;
import android.os.Build;

import org.vosk.Model;
import org.vosk.Recognizer;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

public final class VideoTranscriber {
    private static final String MODEL_NAME = "vosk-model-small-ru-0.22";
    private static final String MODEL_URL =
        "https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip";

    public interface Progress {
        void onProgress(String message);
    }

    private static final class Word {
        final double start;
        final double end;
        final String text;

        Word(double start, double end, String text) {
            this.start = start;
            this.end = end;
            this.text = text;
        }
    }

    private VideoTranscriber() {}

    public static String transcribe(Context context, Uri source, Progress progress) throws Exception {
        File modelDirectory = ensureModel(context, progress);
        notifyProgress(progress, "Подготавливаю русскую модель распознавания...");
        Model model = null;
        Recognizer recognizer = null;
        try {
            model = new Model(modelDirectory.getAbsolutePath());
            recognizer = new Recognizer(model, 16000.0f);
            recognizer.setWords(true);
            List<Word> words = decodeAudio(context, source, recognizer, progress);
            String subtitles = createSrt(words);
            if (subtitles.trim().isEmpty()) {
                throw new IllegalStateException("Речь в видео не распознана. Возможно, нет звука или он слишком тихий.");
            }
            return subtitles;
        } finally {
            if (recognizer != null) {
                try { recognizer.close(); } catch (Exception ignored) {}
            }
            if (model != null) {
                try { model.close(); } catch (Exception ignored) {}
            }
        }
    }

    private static File ensureModel(Context context, Progress progress) throws Exception {
        File target = new File(context.getFilesDir(), MODEL_NAME);
        if (new File(target, "am/final.mdl").isFile() &&
            new File(target, "conf/model.conf").isFile()) {
            return target;
        }

        File zip = new File(context.getFilesDir(), MODEL_NAME + ".zip");
        File tempDirectory = new File(context.getFilesDir(), MODEL_NAME + ".extracting");
        notifyProgress(progress, "Первый запуск: загружаю русскую модель (примерно 45 МБ)...");
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(MODEL_URL).openConnection();
            connection.setInstanceFollowRedirects(true);
            connection.setConnectTimeout(25000);
            connection.setReadTimeout(60000);
            connection.setRequestProperty("User-Agent", "ClipMasterAI Android");
            int code = connection.getResponseCode();
            if (code < 200 || code >= 300) {
                throw new IllegalStateException("Не удалось скачать модель распознавания. HTTP " + code);
            }
            long total = connection.getContentLengthLong();
            long received = 0;
            try (InputStream input = new BufferedInputStream(connection.getInputStream());
                 FileOutputStream fileOutput = new FileOutputStream(zip)) {
                byte[] buffer = new byte[65536];
                int count;
                int lastPercent = -1;
                while ((count = input.read(buffer)) != -1) {
                    received += count;
                    if (received > 80L * 1024L * 1024L) {
                        throw new IllegalStateException("Размер модели превысил ожидаемый лимит.");
                    }
                    fileOutput.write(buffer, 0, count);
                    int percent = total > 0 ? (int) (received * 100L / total) : (int) (received / (1024L * 1024L));
                    if (percent != lastPercent && (percent % 5 == 0 || total <= 0)) {
                        notifyProgress(progress, "Загружаю модель речи: " + (total > 0 ? percent + "%" : percent + " МБ"));
                        lastPercent = percent;
                    }
                }
            }
        } finally {
            if (connection != null) connection.disconnect();
        }

        deleteRecursively(tempDirectory);
        if (!tempDirectory.mkdirs()) {
            throw new IllegalStateException("Не удалось подготовить папку модели.");
        }
        String rootPath = tempDirectory.getCanonicalPath() + File.separator;
        try (ZipInputStream input = new ZipInputStream(new BufferedInputStream(new FileInputStream(zip)))) {
            ZipEntry entry;
            byte[] buffer = new byte[65536];
            while ((entry = input.getNextEntry()) != null) {
                String relative = entry.getName().replace('\\', '/');
                String prefix = MODEL_NAME + "/";
                if (relative.startsWith(prefix)) relative = relative.substring(prefix.length());
                if (relative.isEmpty()) continue;
                File output = new File(tempDirectory, relative);
                String canonical = output.getCanonicalPath();
                if (!canonical.startsWith(rootPath)) {
                    throw new IllegalStateException("Некорректный архив модели.");
                }
                if (entry.isDirectory()) {
                    output.mkdirs();
                } else {
                    File parent = output.getParentFile();
                    if (parent != null && !parent.exists() && !parent.mkdirs()) {
                        throw new IllegalStateException("Не удалось распаковать модель.");
                    }
                    try (BufferedOutputStream stream = new BufferedOutputStream(new FileOutputStream(output))) {
                        int n;
                        while ((n = input.read(buffer)) != -1) stream.write(buffer, 0, n);
                    }
                }
                input.closeEntry();
            }
        }
        if (!new File(tempDirectory, "am/final.mdl").isFile() ||
            !new File(tempDirectory, "conf/model.conf").isFile()) {
            throw new IllegalStateException("Архив русской модели повреждён или имеет неизвестную структуру.");
        }
        deleteRecursively(target);
        if (!tempDirectory.renameTo(target)) {
            throw new IllegalStateException("Не удалось установить модель распознавания.");
        }
        zip.delete();
        notifyProgress(progress, "Русская модель готова. Начинаю распознавание звука...");
        return target;
    }

    private static List<Word> decodeAudio(
        Context context,
        Uri source,
        Recognizer recognizer,
        Progress progress
    ) throws Exception {
        MediaExtractor extractor = new MediaExtractor();
        MediaCodec decoder = null;
        List<Word> words = new ArrayList<>();
        PcmFeeder feeder = null;
        long durationUs = 0;
        long lastProgressUs = -1;
        try {
            if ("file".equalsIgnoreCase(source.getScheme())) {
                extractor.setDataSource(source.getPath());
            } else {
                extractor.setDataSource(context, source, null);
            }

            int audioTrack = -1;
            MediaFormat audioFormat = null;
            for (int i = 0; i < extractor.getTrackCount(); i++) {
                MediaFormat candidate = extractor.getTrackFormat(i);
                String mime = candidate.getString(MediaFormat.KEY_MIME);
                if (mime != null && mime.startsWith("audio/")) {
                    audioTrack = i;
                    audioFormat = candidate;
                    break;
                }
            }
            if (audioTrack < 0 || audioFormat == null) {
                throw new IllegalStateException("В выбранном видео не найдена аудиодорожка.");
            }

            if (audioFormat.containsKey(MediaFormat.KEY_DURATION)) {
                durationUs = audioFormat.getLong(MediaFormat.KEY_DURATION);
            }
            extractor.selectTrack(audioTrack);
            String mime = audioFormat.getString(MediaFormat.KEY_MIME);
            decoder = MediaCodec.createDecoderByType(mime);
            decoder.configure(audioFormat, null, null, 0);
            decoder.start();

            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            boolean inputDone = false;
            boolean outputDone = false;
            int sampleRate = audioFormat.containsKey(MediaFormat.KEY_SAMPLE_RATE)
                ? audioFormat.getInteger(MediaFormat.KEY_SAMPLE_RATE) : 44100;
            int channels = audioFormat.containsKey(MediaFormat.KEY_CHANNEL_COUNT)
                ? audioFormat.getInteger(MediaFormat.KEY_CHANNEL_COUNT) : 1;
            int pcmEncoding = AudioFormat.ENCODING_PCM_16BIT;

            while (!outputDone) {
                if (!inputDone) {
                    int inputIndex = decoder.dequeueInputBuffer(10000);
                    if (inputIndex >= 0) {
                        ByteBuffer inputBuffer = decoder.getInputBuffer(inputIndex);
                        if (inputBuffer == null) {
                            decoder.queueInputBuffer(inputIndex, 0, 0, 0, 0);
                        } else {
                            inputBuffer.clear();
                            int sampleSize = extractor.readSampleData(inputBuffer, 0);
                            if (sampleSize < 0) {
                                decoder.queueInputBuffer(inputIndex, 0, 0, 0,
                                    MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                                inputDone = true;
                            } else {
                                long presentationTime = extractor.getSampleTime();
                                decoder.queueInputBuffer(inputIndex, 0, sampleSize, presentationTime, 0);
                                extractor.advance();
                            }
                        }
                    }
                }

                int outputIndex = decoder.dequeueOutputBuffer(info, 10000);
                if (outputIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    MediaFormat decoded = decoder.getOutputFormat();
                    if (decoded.containsKey(MediaFormat.KEY_SAMPLE_RATE)) {
                        sampleRate = decoded.getInteger(MediaFormat.KEY_SAMPLE_RATE);
                    }
                    if (decoded.containsKey(MediaFormat.KEY_CHANNEL_COUNT)) {
                        channels = decoded.getInteger(MediaFormat.KEY_CHANNEL_COUNT);
                    }
                    if (decoded.containsKey(MediaFormat.KEY_PCM_ENCODING)) {
                        pcmEncoding = decoded.getInteger(MediaFormat.KEY_PCM_ENCODING);
                    }
                    feeder = new PcmFeeder(recognizer, words, sampleRate);
                } else if (outputIndex >= 0) {
                    if (info.size > 0 && (info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0) {
                        if (feeder == null) feeder = new PcmFeeder(recognizer, words, sampleRate);
                        ByteBuffer output = decoder.getOutputBuffer(outputIndex);
                        if (output != null) {
                            consumePcm(output, info, channels, pcmEncoding, feeder);
                        }
                        if (durationUs > 0 && info.presentationTimeUs >= 0 &&
                            (lastProgressUs < 0 || info.presentationTimeUs - lastProgressUs > 5000000L)) {
                            int percent = (int) Math.min(99L, info.presentationTimeUs * 100L / durationUs);
                            notifyProgress(progress, "Распознаю речь: " + percent + "%");
                            lastProgressUs = info.presentationTimeUs;
                        }
                    }
                    if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                        outputDone = true;
                    }
                    decoder.releaseOutputBuffer(outputIndex, false);
                }
            }
            if (feeder != null) feeder.finish();
            collectWords(recognizer.getFinalResult(), words);
            notifyProgress(progress, "Преобразую распознанную речь в субтитры...");
            return words;
        } finally {
            if (decoder != null) {
                try { decoder.stop(); } catch (Exception ignored) {}
                try { decoder.release(); } catch (Exception ignored) {}
            }
            try { extractor.release(); } catch (Exception ignored) {}
        }
    }

    private static void consumePcm(
        ByteBuffer source,
        MediaCodec.BufferInfo info,
        int channels,
        int encoding,
        PcmFeeder feeder
    ) {
        ByteBuffer pcm = source.duplicate().order(ByteOrder.LITTLE_ENDIAN);
        pcm.position(info.offset);
        pcm.limit(info.offset + info.size);
        int safeChannels = Math.max(1, channels);
        int bytesPerSample = encoding == AudioFormat.ENCODING_PCM_FLOAT ? 4 :
            (encoding == AudioFormat.ENCODING_PCM_8BIT ? 1 : 2);
        int frameBytes = bytesPerSample * safeChannels;
        while (pcm.remaining() >= frameBytes) {
            float sum = 0f;
            for (int channel = 0; channel < safeChannels; channel++) {
                float value;
                if (encoding == AudioFormat.ENCODING_PCM_FLOAT) {
                    value = pcm.getFloat();
                } else if (encoding == AudioFormat.ENCODING_PCM_8BIT) {
                    value = ((pcm.get() & 0xff) - 128) / 128.0f;
                } else {
                    value = pcm.getShort() / 32768.0f;
                }
                sum += value;
            }
            feeder.accept(sum / safeChannels);
        }
    }

    private static final class PcmFeeder {
        private final Recognizer recognizer;
        private final List<Word> words;
        private final int inputRate;
        private final ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        private double nextOutputPosition = 0.0;
        private long inputIndex = 0;
        private float previous = 0f;
        private boolean hasPrevious = false;

        PcmFeeder(Recognizer recognizer, List<Word> words, int inputRate) {
            this.recognizer = recognizer;
            this.words = words;
            this.inputRate = Math.max(8000, inputRate);
        }

        void accept(float current) {
            double step = inputRate / 16000.0;
            while (nextOutputPosition <= inputIndex) {
                float sample;
                if (!hasPrevious || inputIndex == 0) {
                    sample = current;
                } else {
                    double fraction = nextOutputPosition - (inputIndex - 1);
                    fraction = Math.max(0.0, Math.min(1.0, fraction));
                    sample = (float) (previous + (current - previous) * fraction);
                }
                int value = Math.max(Short.MIN_VALUE,
                    Math.min(Short.MAX_VALUE, Math.round(sample * 32767.0f)));
                buffer.write(value & 0xff);
                buffer.write((value >> 8) & 0xff);
                nextOutputPosition += step;
            }
            previous = current;
            hasPrevious = true;
            inputIndex++;
            if (buffer.size() >= 32768) flush();
        }

        void finish() {
            flush();
        }

        private void flush() {
            if (buffer.size() == 0) return;
            byte[] data = buffer.toByteArray();
            buffer.reset();
            if (recognizer.acceptWaveForm(data, data.length)) {
                collectWords(recognizer.getResult(), words);
            }
        }
    }

    private static void collectWords(String json, List<Word> output) {
        try {
            JSONObject result = new JSONObject(json);
            JSONArray array = result.optJSONArray("result");
            if (array == null) return;
            for (int i = 0; i < array.length(); i++) {
                JSONObject item = array.getJSONObject(i);
                String text = item.optString("word", "").trim();
                double start = item.optDouble("start", -1);
                double end = item.optDouble("end", -1);
                if (!text.isEmpty() && start >= 0 && end > start) {
                    output.add(new Word(start, end, text));
                }
            }
        } catch (Exception ignored) {}
    }

    private static String createSrt(List<Word> words) {
        if (words.isEmpty()) return "";
        StringBuilder srt = new StringBuilder();
        List<Word> cue = new ArrayList<>();
        int cueNumber = 1;
        for (Word word : words) {
            if (!cue.isEmpty()) {
                Word first = cue.get(0);
                Word last = cue.get(cue.size() - 1);
                boolean pause = word.start - last.end > 0.85;
                boolean tooMany = cue.size() >= 8;
                boolean tooLong = word.end - first.start > 4.5;
                if (pause || tooMany || tooLong) {
                    cueNumber = appendCue(srt, cueNumber, cue);
                    cue.clear();
                }
            }
            cue.add(word);
        }
        appendCue(srt, cueNumber, cue);
        return srt.toString();
    }

    private static int appendCue(StringBuilder output, int number, List<Word> cue) {
        if (cue.isEmpty()) return number;
        Word first = cue.get(0);
        Word last = cue.get(cue.size() - 1);
        StringBuilder text = new StringBuilder();
        for (Word word : cue) {
            if (text.length() > 0) text.append(' ');
            text.append(word.text);
        }
        output.append(number++).append('\n');
        output.append(formatTime(first.start)).append(" --> ").append(formatTime(last.end)).append('\n');
        output.append(text).append("\n\n");
        return number;
    }

    private static String formatTime(double seconds) {
        long millis = Math.max(0L, Math.round(seconds * 1000.0));
        long hours = millis / 3600000L;
        long minutes = (millis % 3600000L) / 60000L;
        long secs = (millis % 60000L) / 1000L;
        long ms = millis % 1000L;
        return String.format(Locale.US, "%02d:%02d:%02d,%03d", hours, minutes, secs, ms);
    }

    private static void notifyProgress(Progress progress, String message) {
        if (progress != null) progress.onProgress(message);
    }

    private static void deleteRecursively(File file) {
        if (file == null || !file.exists()) return;
        if (file.isDirectory()) {
            File[] children = file.listFiles();
            if (children != null) {
                for (File child : children) deleteRecursively(child);
            }
        }
        file.delete();
    }
}
