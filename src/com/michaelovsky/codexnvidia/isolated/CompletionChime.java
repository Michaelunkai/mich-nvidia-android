package com.michaelovsky.codexnvidia.isolated;

import android.content.Context;
import android.content.SharedPreferences;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.util.Log;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class CompletionChime {
    static final int CHIME_DURATION_MS = 3000;
    static final int CHIME_SAMPLE_RATE = 24000;
    private static final int MAX_REMEMBERED_TURNS = 256;
    private static final String PREFERENCES = "nvidia-completion-chime";
    private static final String SEEN_TURNS = "seen-turns";
    private static final Object LOCK = new Object();
    private static final ExecutorService PLAYBACK = Executors.newSingleThreadExecutor();

    private CompletionChime() { }

    public static boolean signal(Context context, String turnId) {
        if (context == null) return false;
        final String normalized = normalize(turnId);
        if (normalized.isEmpty()) return false;
        final Context application = context.getApplicationContext();
        synchronized (LOCK) {
            SharedPreferences preferences = application.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE);
            LinkedHashSet<String> seen = decode(preferences.getString(SEEN_TURNS, ""));
            if (seen.contains(normalized)) return false;
            seen.add(normalized);
            while (seen.size() > MAX_REMEMBERED_TURNS) {
                seen.remove(seen.iterator().next());
            }
            preferences.edit().putString(SEEN_TURNS, encode(seen)).apply();
        }
        PLAYBACK.execute(new Runnable() {
            @Override public void run() { playOne(normalized); }
        });
        return true;
    }

    private static String normalize(String value) {
        String normalized = value == null ? "" : value.trim().replaceAll("[^A-Za-z0-9._:-]", "_");
        return normalized.length() > 128 ? normalized.substring(0, 128) : normalized;
    }

    private static LinkedHashSet<String> decode(String encoded) {
        LinkedHashSet<String> values = new LinkedHashSet<String>();
        if (encoded == null || encoded.isEmpty()) return values;
        for (String value : encoded.split("\\n")) if (!value.isEmpty()) values.add(value);
        return values;
    }

    private static String encode(Set<String> values) {
        StringBuilder output = new StringBuilder();
        for (String value : new ArrayList<String>(values)) {
            if (output.length() > 0) output.append('\n');
            output.append(value);
        }
        return output.toString();
    }

    private static void playOne(String turnId) {
        AudioTrack track = null;
        try {
            short[] samples = buildSamples();
            AudioAttributes attributes = new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build();
            AudioFormat format = new AudioFormat.Builder()
                    .setSampleRate(CHIME_SAMPLE_RATE)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build();
            track = new AudioTrack(
                    attributes,
                    format,
                    samples.length * 2,
                    AudioTrack.MODE_STATIC,
                    AudioManager.AUDIO_SESSION_ID_GENERATE);
            if (track.write(samples, 0, samples.length) != samples.length) return;
            track.setVolume(0.68f);
            track.play();
            Log.i("NvidiaCompletionChime", "play-start " + turnId);
            Thread.sleep(CHIME_DURATION_MS + 180L);
            Log.i("NvidiaCompletionChime", "play-finished " + turnId);
        } catch (Exception ignored) {
        } finally {
            if (track != null) {
                try { track.stop(); } catch (Exception ignored) { }
                track.release();
            }
        }
    }

    static short[] buildSamples() {
        int totalSamples = CHIME_SAMPLE_RATE * CHIME_DURATION_MS / 1000;
        short[] output = new short[totalSamples];
        double[] starts = {0.00, 0.48, 0.96, 1.50, 2.04};
        double[] ends = {0.39, 0.87, 1.36, 1.90, 3.00};
        double[] frequencies = {392.00, 587.33, 783.99, 987.77, 1318.51};
        for (int index = 0; index < output.length; index++) {
            double time = index / (double) CHIME_SAMPLE_RATE;
            double sample = 0.0;
            for (int note = 0; note < frequencies.length; note++) {
                if (time < starts[note] || time >= ends[note]) continue;
                double local = time - starts[note];
                double remaining = ends[note] - time;
                double envelope = Math.min(1.0, local / 0.018) * Math.min(1.0, remaining / 0.10);
                double fundamental = Math.sin(2.0 * Math.PI * frequencies[note] * local);
                double shimmer = Math.sin(2.0 * Math.PI * frequencies[note] * 2.5 * local) * 0.18;
                sample += (fundamental + shimmer) * envelope * 0.23;
            }
            sample = Math.max(-1.0, Math.min(1.0, sample));
            output[index] = (short) Math.round(sample * Short.MAX_VALUE);
        }
        return output;
    }
}
