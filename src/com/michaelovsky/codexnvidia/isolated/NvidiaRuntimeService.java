package com.michaelovsky.codexnvidia.isolated;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.IBinder;
import android.os.SystemClock;

import java.net.HttpURLConnection;
import java.net.URL;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import org.json.JSONArray;
import org.json.JSONObject;

public final class NvidiaRuntimeService extends Service {
    public static final String ACTION_RESTORE_RUNTIME = "com.michaelovsky.codexnvidia.isolated.RESTORE_RUNTIME";
    public static final String EXTRA_FORCE_RUNTIME_START = "forceRuntimeStart";
    private static final String CHANNEL_ID = "nvidia-autonomy-runtime";
    private static final int NOTIFICATION_ID = 550;
    private static final String TERMUX_PACKAGE = "com.termux";
    private static final String TERMUX_SERVICE = "com.termux.app.RunCommandService";
    private static final String START_SCRIPT = "/data/data/com.termux/files/home/nvidia-isolated-app/nvidia-isolated-start.sh";
    private static final String PROJECT_ROOT = "/data/data/com.termux/files/home/nvidia-isolated-app";
    private static final String COMPLETION_URL = "http://127.0.0.1:18769/completion-events?after=";
    private static final String RPC_HEALTH_URL = "http://127.0.0.1:5901/codex-api/rpc";
    private static final byte[] RPC_HEALTH_BODY = ("{\"method\":\"thread/list\",\"params\":{"
            + "\"archived\":false,\"limit\":1,\"sortKey\":\"updated_at\",\"modelProviders\":[]}}")
            .getBytes(StandardCharsets.UTF_8);
    private static final String PREFERENCES = "nvidia-runtime-watchdog";
    private static final String COMPLETION_CURSOR = "completion-cursor";
    private static final String[] HEALTH_URLS = {
            "http://127.0.0.1:18769/vault-health",
            "http://127.0.0.1:5901/codex-api/meta/methods"
    };

    private ScheduledExecutorService healthExecutor;
    private ScheduledExecutorService completionExecutor;
    private int consecutiveFailures;
    private long lastRestartAt;
    private long restartCooldownMs = 30000L;
    private long serviceStartedAtMs;
    private String lastNotificationText = "";
    private final AtomicBoolean runtimeStartQueued = new AtomicBoolean(false);
    private volatile long lastRuntimeDispatchAt;

    @Override public void onCreate() {
        super.onCreate();
        createChannel();
        startForeground(NOTIFICATION_ID, buildNotification("MichNvidiaAndroid runtime protected"));
        serviceStartedAtMs = System.currentTimeMillis();
        healthExecutor = Executors.newSingleThreadScheduledExecutor();
        completionExecutor = Executors.newSingleThreadScheduledExecutor();
        scheduleRuntimeStart();
        healthExecutor.scheduleWithFixedDelay(new Runnable() {
            @Override public void run() { checkRuntime(); }
        }, 0L, 12L, TimeUnit.SECONDS);
        completionExecutor.scheduleWithFixedDelay(new Runnable() {
            @Override public void run() { checkCompletionEvents(); }
        }, 2L, 4L, TimeUnit.SECONDS);
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && (ACTION_RESTORE_RUNTIME.equals(intent.getAction())
                || intent.getBooleanExtra(EXTRA_FORCE_RUNTIME_START, false))) {
            scheduleRuntimeStart();
        }
        return START_STICKY;
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public void onDestroy() {
        if (healthExecutor != null) healthExecutor.shutdownNow();
        if (completionExecutor != null) completionExecutor.shutdownNow();
        super.onDestroy();
    }

    private void createChannel() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationChannel channel = new NotificationChannel(
                CHANNEL_ID,
                "MichNvidiaAndroid runtime",
                NotificationManager.IMPORTANCE_LOW);
        channel.setDescription("Keeps MichNvidiaAndroid sessions and NVIDIA provider routing available");
        channel.setShowBadge(false);
        channel.setSound(null, null);
        channel.enableVibration(false);
        NotificationManager manager = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (manager != null) manager.createNotificationChannel(channel);
    }

    private Notification buildNotification(String text) {
        Intent open = new Intent(this, MainActivity.class);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 23) flags |= PendingIntent.FLAG_IMMUTABLE;
        PendingIntent pending = PendingIntent.getActivity(this, 0, open, flags);
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);
        return builder
                .setSmallIcon(com.michaelovsky.codexnvidia.isolated.R.drawable.ic_nvidia_isolated)
                .setContentTitle("MichNvidiaAndroid")
                .setContentText(text)
                .setContentIntent(pending)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setCategory(Notification.CATEGORY_SERVICE)
                .setPriority(Notification.PRIORITY_LOW)
                .build();
    }

    private void checkRuntime() {
        boolean healthy = true;
        for (String url : HEALTH_URLS) {
            if (!probe(url)) { healthy = false; break; }
        }
        if (healthy && !probeRpc()) healthy = false;
        if (healthy) {
            consecutiveFailures = 0;
            restartCooldownMs = 30000L;
            updateNotification("NVIDIA provider and MichNvidiaAndroid ready");
            return;
        }
        consecutiveFailures += 1;
        updateNotification("Repairing MichNvidiaAndroid runtime");
        long now = SystemClock.elapsedRealtime();
        if (consecutiveFailures >= 2 && now - lastRestartAt >= restartCooldownMs) {
            scheduleRuntimeStart();
            lastRestartAt = now;
            restartCooldownMs = Math.min(300000L, restartCooldownMs * 2L);
        }
    }

    private boolean probe(String address) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(address).openConnection();
            connection.setConnectTimeout(1200);
            connection.setReadTimeout(1800);
            connection.setUseCaches(false);
            return connection.getResponseCode() == 200;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private boolean probeRpc() {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(RPC_HEALTH_URL).openConnection();
            connection.setRequestMethod("POST");
            connection.setRequestProperty("Content-Type", "application/json");
            connection.setConnectTimeout(1200);
            connection.setReadTimeout(3500);
            connection.setUseCaches(false);
            connection.setDoOutput(true);
            connection.setFixedLengthStreamingMode(RPC_HEALTH_BODY.length);
            OutputStream output = connection.getOutputStream();
            output.write(RPC_HEALTH_BODY);
            output.close();
            return connection.getResponseCode() == 200;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private void checkCompletionEvents() {
        SharedPreferences preferences = getSharedPreferences(PREFERENCES, MODE_PRIVATE);
        boolean cursorWasInitialized = preferences.contains(COMPLETION_CURSOR);
        long cursor = preferences.getLong(COMPLETION_CURSOR, 0L);
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(COMPLETION_URL + cursor).openConnection();
            connection.setConnectTimeout(1200);
            connection.setReadTimeout(1800);
            connection.setUseCaches(false);
            if (connection.getResponseCode() != 200) return;
            BufferedReader reader = new BufferedReader(new InputStreamReader(connection.getInputStream(), "UTF-8"));
            StringBuilder body = new StringBuilder();
            String line;
            while ((line = reader.readLine()) != null && body.length() < 262144) body.append(line);
            reader.close();
            JSONObject envelope = new JSONObject(body.toString());
            JSONArray events = envelope.optJSONArray("events");
            long latest = Math.max(cursor, envelope.optLong("latestSequence", cursor));
            if (events != null) {
                for (int index = 0; index < events.length(); index++) {
                    JSONObject event = events.optJSONObject(index);
                    if (event == null) continue;
                    latest = Math.max(latest, event.optLong("sequence", cursor));
                    long completedAtMs = (long) (event.optDouble("completedAt", 0.0) * 1000.0);
                    if (cursorWasInitialized || completedAtMs >= serviceStartedAtMs - 2000L) {
                        CompletionChime.signal(getApplicationContext(), event.optString("turnId", ""));
                    }
                }
            }
            if (latest > cursor) preferences.edit().putLong(COMPLETION_CURSOR, latest).apply();
        } catch (Exception ignored) {
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private void scheduleRuntimeStart() {
        if (healthExecutor == null || healthExecutor.isShutdown()) return;
        long now = SystemClock.elapsedRealtime();
        if (now - lastRuntimeDispatchAt < 5000L) return;
        if (!runtimeStartQueued.compareAndSet(false, true)) return;
        lastRuntimeDispatchAt = now;
        healthExecutor.execute(new Runnable() {
            @Override public void run() {
                try { startTermuxRuntime(); }
                finally { runtimeStartQueued.set(false); }
            }
        });
    }

    private void startTermuxRuntime() {
        Intent command = new Intent("com.termux.RUN_COMMAND");
        command.setClassName(TERMUX_PACKAGE, TERMUX_SERVICE);
        command.putExtra("com.termux.RUN_COMMAND_PATH", START_SCRIPT);
        command.putExtra("com.termux.RUN_COMMAND_WORKDIR", PROJECT_ROOT);
        command.putExtra("com.termux.RUN_COMMAND_BACKGROUND", true);
        command.putExtra("com.termux.RUN_COMMAND_SESSION_ACTION", "0");
        try { startService(command); } catch (Exception ignored) { }
    }

    private void updateNotification(String text) {
        if (text != null && text.equals(lastNotificationText)) return;
        lastNotificationText = text == null ? "" : text;
        NotificationManager manager = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (manager != null) manager.notify(NOTIFICATION_ID, buildNotification(text));
    }
}
