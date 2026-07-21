package com.michaelovsky.codexnvidia.isolated;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

public final class BootReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        String action = intent == null ? "" : intent.getAction();
        if (!Intent.ACTION_BOOT_COMPLETED.equals(action)
                && !Intent.ACTION_USER_UNLOCKED.equals(action)
                && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)) return;
        Intent watchdog = new Intent(context, NvidiaRuntimeService.class);
        watchdog.setAction(NvidiaRuntimeService.ACTION_RESTORE_RUNTIME);
        watchdog.putExtra(NvidiaRuntimeService.EXTRA_FORCE_RUNTIME_START, true);
        try {
            if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(watchdog);
            else context.startService(watchdog);
        } catch (RuntimeException ignored) { }
    }
}
