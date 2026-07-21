package com.michaelovsky.codexnvidia.isolated;

import android.annotation.SuppressLint;
import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.WindowManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;

import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;

public final class MainActivity extends Activity {
    private static final String TERMUX_PACKAGE = "com.termux";
    private static final String TERMUX_SERVICE = "com.termux.app.RunCommandService";
    private static final String START_SCRIPT = "/data/data/com.termux/files/home/nvidia-isolated-app/nvidia-isolated-start.sh";
    private static final String WEB_URL = "http://127.0.0.1:5901/";
    private static final String HEALTH_URL = "http://127.0.0.1:5901/codex-api/meta/methods";
    private static final String NATIVE_RELEASE = "4.14.0";
    private static final String PROGRESS_RELEASE = "3.13.0";
    private static final String PROGRESS_ASSET_PATH = "/nvidia-autonomy-progress.js";
    private static final String PROGRESS_HANDSHAKE_EVENT = "michnvidiaandroid:progress-handshake";
    private static final String SOFT_REFRESH_EVENT = "michnvidiaandroid:soft-refresh";
    private static final int TERMUX_PERMISSION_REQUEST = 7;
    private static final int FILE_CHOOSER_REQUEST = 8;
    private static final int MEDIA_PERMISSION_REQUEST = 9;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private WebView webView;
    private ValueCallback<Uri[]> fileChooserCallback;
    private PermissionRequest pendingMediaPermission;
    private volatile boolean destroyed;
    private volatile boolean readinessWorkerRunning;
    private boolean guiLoaded;
    private int softRefreshGeneration;
    private int pageLoadGeneration;

    @SuppressLint("SetJavaScriptEnabled")
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);

        webView = new WebView(this);
        webView.setBackgroundColor(Color.rgb(6, 9, 20));
        webView.setFocusable(true);
        webView.setFocusableInTouchMode(true);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setTextZoom(100);
        webView.addJavascriptInterface(new NvidiaAutonomyBridge(), "NvidiaAutonomy");

        webView.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView view, String url) {
                if (url != null && url.startsWith(WEB_URL)) {
                    guiLoaded = true;
                    ensureProgressAssetInjected(view, "page-finished");
                    view.requestFocus(View.FOCUS_DOWN);
                }
            }

            @Override public void onReceivedError(
                    WebView view,
                    WebResourceRequest request,
                    WebResourceError error) {
                if (request != null && request.isForMainFrame()
                        && isRecoverableMainFrameError(error)) {
                    recoverGui("Connection interrupted");
                }
            }

            @Override public void onReceivedHttpError(
                    WebView view,
                    WebResourceRequest request,
                    WebResourceResponse response) {
                if (request != null && request.isForMainFrame()
                        && response != null && response.getStatusCode() >= 500) {
                    recoverGui("Workspace temporarily unavailable");
                }
            }

            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri destination = request == null ? null : request.getUrl();
                return routeNavigation(destination, request == null || request.isForMainFrame());
            }

            @SuppressWarnings("deprecation")
            @Override public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return routeNavigation(url == null ? null : Uri.parse(url), true);
            }

            @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                if (destroyed) return true;
                guiLoaded = false;
                mainHandler.post(new Runnable() {
                    @Override public void run() {
                        if (!destroyed) recreate();
                    }
                });
                return true;
            }
        });
        webView.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(
                    WebView view,
                    ValueCallback<Uri[]> callback,
                    FileChooserParams params) {
                if (fileChooserCallback != null) fileChooserCallback.onReceiveValue(null);
                fileChooserCallback = callback;
                try {
                    startActivityForResult(params.createIntent(), FILE_CHOOSER_REQUEST);
                    return true;
                } catch (Exception error) {
                    fileChooserCallback = null;
                    return false;
                }
            }

            @Override public void onPermissionRequest(final PermissionRequest request) {
                mainHandler.post(new Runnable() {
                    @Override public void run() { requestMediaPermission(request); }
                });
            }
        });

        setContentView(webView);
        ensureTermuxPermission();
        loadGuiWithWatchdog(WEB_URL);
    }

    private void showStartingPage() {
        showStartingPage(null);
    }

    private void ensureTermuxPermission() {
        if (android.os.Build.VERSION.SDK_INT >= 23
                && checkSelfPermission("com.termux.permission.RUN_COMMAND") != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{"com.termux.permission.RUN_COMMAND"}, TERMUX_PERMISSION_REQUEST);
        } else {
            startRuntimeWatchdog();
        }
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode == TERMUX_PERMISSION_REQUEST
                && results.length == 1
                && results[0] == PackageManager.PERMISSION_GRANTED) {
            startRuntimeWatchdog();
            waitForRuntimeOnce();
        } else if (requestCode == MEDIA_PERMISSION_REQUEST && pendingMediaPermission != null) {
            grantApprovedMediaResources(pendingMediaPermission);
            pendingMediaPermission = null;
        }
    }

    private void requestMediaPermission(PermissionRequest request) {
        if (request == null || destroyed) return;
        if (!isTrustedGuiUri(request.getOrigin())) {
            request.deny();
            return;
        }
        ArrayList<String> needed = new ArrayList<String>();
        for (String resource : request.getResources()) {
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource)
                    && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                needed.add(Manifest.permission.RECORD_AUDIO);
            } else if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(resource)
                    && checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
                needed.add(Manifest.permission.CAMERA);
            }
        }
        if (!needed.isEmpty()) {
            pendingMediaPermission = request;
            requestPermissions(needed.toArray(new String[needed.size()]), MEDIA_PERMISSION_REQUEST);
        } else {
            grantApprovedMediaResources(request);
        }
    }

    private boolean routeNavigation(Uri destination, boolean mainFrame) {
        if (isTrustedGuiUri(destination)) return false;
        if (!mainFrame || destination == null) return true;
        try {
            Intent external = new Intent(Intent.ACTION_VIEW, destination);
            external.addCategory(Intent.CATEGORY_BROWSABLE);
            startActivity(external);
        } catch (Exception ignored) { }
        return true;
    }

    private boolean isTrustedGuiUri(Uri uri) {
        return uri != null
                && "http".equalsIgnoreCase(uri.getScheme())
                && "127.0.0.1".equals(uri.getHost())
                && uri.getPort() == 5901;
    }

    private void grantApprovedMediaResources(PermissionRequest request) {
        ArrayList<String> approved = new ArrayList<String>();
        for (String resource : request.getResources()) {
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource)
                    && checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                approved.add(resource);
            } else if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(resource)
                    && checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                approved.add(resource);
            }
        }
        if (approved.isEmpty()) request.deny();
        else request.grant(approved.toArray(new String[approved.size()]));
    }

    private final class NvidiaAutonomyBridge {
        @JavascriptInterface public void missionComplete(String turnId) {
            final String normalized;
            if (turnId == null) normalized = "unknown-turn";
            else {
                String trimmed = turnId.trim();
                normalized = trimmed.length() > 128 ? trimmed.substring(0, 128) : trimmed;
            }
            mainHandler.post(new Runnable() {
                @Override public void run() {
                    if (destroyed || webView == null) return;
                    String currentUrl = webView.getUrl();
                    if (currentUrl == null || !currentUrl.startsWith(WEB_URL)) return;
                    CompletionChime.signal(getApplicationContext(), normalized);
                }
            });
        }

        @JavascriptInterface public void refreshGui() {
            mainHandler.post(new Runnable() {
                @Override public void run() { refreshGuiNow(); }
            });
        }
    }

    private boolean isRecoverableMainFrameError(WebResourceError error) {
        if (error == null) return true;
        int code = error.getErrorCode();
        return code == WebViewClient.ERROR_HOST_LOOKUP
                || code == WebViewClient.ERROR_CONNECT
                || code == WebViewClient.ERROR_TIMEOUT
                || code == WebViewClient.ERROR_IO
                || code == WebViewClient.ERROR_FAILED_SSL_HANDSHAKE;
    }

    private void refreshGuiNow() {
        if (destroyed || webView == null) return;
        startRuntimeWatchdog();
        final String currentUrl = webView.getUrl();
        if (currentUrl == null || !currentUrl.startsWith(WEB_URL)) {
            guiLoaded = false;
            loadGuiWithWatchdog(WEB_URL);
            return;
        }

        ensureProgressAssetInjected(webView, "manual-refresh");
        final int generation = ++softRefreshGeneration;
        String script = "(function(){try{"
                + "var detail={source:'native',nativeVersion:'" + NATIVE_RELEASE + "',handled:false,requestedAt:Date.now()};"
                + "var api=window.NvidiaAutonomyProgress;"
                + "if(api&&typeof api.softRefresh==='function'){detail.handled=true;api.softRefresh(detail);}"
                + "window.dispatchEvent(new CustomEvent('" + SOFT_REFRESH_EVENT + "',{detail:detail}));"
                + "return detail.handled===true;"
                + "}catch(_){return false;}})();";
        webView.evaluateJavascript(script, new ValueCallback<String>() {
            @Override public void onReceiveValue(String value) {
                if (destroyed || webView == null || generation != softRefreshGeneration) return;
                if ("true".equals(value)) {
                    guiLoaded = true;
                    return;
                }
                guiLoaded = false;
                String route = webView.getUrl();
                loadGuiWithWatchdog(route != null && route.startsWith(WEB_URL) ? route : WEB_URL);
            }
        });
    }

    private void loadGuiWithWatchdog(String route) {
        if (destroyed || webView == null) return;
        guiLoaded = false;
        final int generation = ++pageLoadGeneration;
        webView.stopLoading();
        webView.loadUrl(route != null && route.startsWith(WEB_URL) ? route : WEB_URL);
        mainHandler.postDelayed(new Runnable() {
            @Override public void run() {
                if (destroyed || webView == null || generation != pageLoadGeneration || guiLoaded) return;
                recoverGui("The workspace did not finish loading; repairing the live connection");
            }
        }, 15000L);
    }

    private void ensureProgressAssetInjected(WebView target, String trigger) {
        if (destroyed || target == null) return;
        String currentUrl = target.getUrl();
        if (currentUrl == null || !currentUrl.startsWith(WEB_URL)) return;
        String safeTrigger = "resume".equals(trigger) ? "resume"
                : "manual-refresh".equals(trigger) ? "manual-refresh" : "page-finished";
        String script = "(function(){try{"
                + "document.title='MichNvidiaAndroid';"
                + "var revision='native-" + NATIVE_RELEASE + "';"
                + "var expectedProgress='" + PROGRESS_RELEASE + "';"
                + "var detail={source:'native',nativeVersion:'" + NATIVE_RELEASE + "',expectedProgressVersion:expectedProgress,trigger:'" + safeTrigger + "',revision:revision,asset:'" + PROGRESS_ASSET_PATH + "'};"
                + "var announce=function(status){detail.status=status;detail.progressVersion=(window.NvidiaAutonomyProgress&&window.NvidiaAutonomyProgress.VERSION)||'';window.dispatchEvent(new CustomEvent('" + PROGRESS_HANDSHAKE_EVENT + "',{detail:detail}));};"
                + "if(window.NvidiaAutonomyProgress&&window.NvidiaAutonomyProgress.VERSION===expectedProgress){announce('ready');return 'ready';}"
                + "if(window.NvidiaAutonomyProgress){var upgrade=new URL(window.location.href);if(upgrade.searchParams.get('__nvidia_progress')!==expectedProgress){upgrade.searchParams.set('__nvidia_progress',expectedProgress);announce('upgrading');window.location.replace(upgrade.toString());return 'upgrading';}}"
                + "var id='michnvidiaandroid-progress-asset';"
                + "var existing=document.getElementById(id);"
                + "if(existing){announce('loading');return 'loading';}"
                + "var asset=document.createElement('script');asset.id=id;asset.async=false;asset.dataset.nativeRevision=revision;"
                + "asset.src='" + PROGRESS_ASSET_PATH + "?native=' + encodeURIComponent('" + NATIVE_RELEASE + "') + '&progress=' + encodeURIComponent(expectedProgress);"
                + "asset.onload=function(){announce(window.NvidiaAutonomyProgress?'ready':'loaded');};"
                + "asset.onerror=function(){asset.remove();announce('failed');};"
                + "(document.head||document.documentElement).appendChild(asset);announce('injecting');return 'injecting';"
                + "}catch(_){return 'error';}})();";
        target.evaluateJavascript(script, null);
    }

    private void recoverGui(String status) {
        if (destroyed || webView == null) return;
        if (readinessWorkerRunning) return;
        guiLoaded = false;
        startRuntimeWatchdog();
        showStartingPage(status);
        waitForRuntimeOnce();
    }

    private void startIsolatedRuntime() {
        Intent command = new Intent("com.termux.RUN_COMMAND");
        command.setClassName(TERMUX_PACKAGE, TERMUX_SERVICE);
        command.putExtra("com.termux.RUN_COMMAND_PATH", START_SCRIPT);
        command.putExtra("com.termux.RUN_COMMAND_WORKDIR", "/data/data/com.termux/files/home/nvidia-isolated-app");
        command.putExtra("com.termux.RUN_COMMAND_BACKGROUND", true);
        command.putExtra("com.termux.RUN_COMMAND_SESSION_ACTION", "0");
        try { startService(command); } catch (Exception ignored) { }
    }

    private void startRuntimeWatchdog() {
        Intent watchdog = new Intent(this, NvidiaRuntimeService.class);
        watchdog.setAction(NvidiaRuntimeService.ACTION_RESTORE_RUNTIME);
        watchdog.putExtra(NvidiaRuntimeService.EXTRA_FORCE_RUNTIME_START, true);
        try {
            if (Build.VERSION.SDK_INT >= 26) startForegroundService(watchdog);
            else startService(watchdog);
        } catch (Exception ignored) {
            startIsolatedRuntime();
        }
    }

    private synchronized void waitForRuntimeOnce() {
        if (guiLoaded || readinessWorkerRunning || destroyed) return;
        readinessWorkerRunning = true;
        new Thread(new Runnable() {
            @Override public void run() {
                boolean ready = false;
                for (int attempt = 0; attempt < 90 && !destroyed; attempt++) {
                    if (runtimeIsReady()) { ready = true; break; }
                    try { Thread.sleep(1000L); } catch (InterruptedException ignored) { break; }
                }
                final boolean finalReady = ready;
                readinessWorkerRunning = false;
                if (destroyed) return;
                mainHandler.post(new Runnable() {
                    @Override public void run() {
                        if (destroyed || guiLoaded) return;
                        if (finalReady) {
                            guiLoaded = true;
                            loadGuiWithWatchdog(WEB_URL);
                        } else {
                            showStartupFailure();
                        }
                    }
                });
            }
        }, "nvidia-codex-readiness").start();
    }

    private boolean runtimeIsReady() {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(HEALTH_URL).openConnection();
            connection.setConnectTimeout(1000);
            connection.setReadTimeout(1500);
            connection.setUseCaches(false);
            return connection.getResponseCode() == 200;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private void showStartupFailure() {
        String html = "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                + "<style>html,body{height:100%;margin:0;background:#060914;color:#eefcf3;font-family:sans-serif}"
                + ".box{height:100%;display:flex;align-items:center;justify-content:center;text-align:center;padding:28px;box-sizing:border-box}"
                + ".logo{width:64px;height:64px;margin:0 auto 18px;border:2px solid #43e8d8;border-radius:22px;display:grid;place-items:center;background:linear-gradient(145deg,#102331,#0a171c);box-shadow:0 0 30px #43e8d84d;color:#9cff47;font-size:34px;font-weight:900}"
                + ".title{color:#f4fff7;font-size:23px;font-weight:800}.sub{margin-top:12px;color:#9fb2a8;line-height:1.5}"
                + ".retry{margin-top:20px;border:1px solid #9cff47;border-radius:999px;background:#14291e;color:#efffe8;padding:12px 20px;font-weight:800}</style></head><body>"
                + "<div class='box'><div><div class='logo'>M</div><div class='title'>MichNvidiaAndroid is reconnecting</div>"
                + "<div class='sub'>The isolated NVIDIA runtime is repairing the workspace while your sessions remain intact.</div>"
                + "<button class='retry' onclick='NvidiaAutonomy.refreshGui()'>Retry now</button></div></div>"
                + "</body></html>";
        webView.loadDataWithBaseURL(null, html, "text/html", "UTF-8", null);
    }

    private void showStartingPage(String status) {
        String safe = status == null ? "Preparing NVIDIA Nemotron · Android · Web · Apps · Files"
                : status.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
        String html = "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                + "<style>html,body{height:100%;margin:0;background:#060914;color:#eefcf3;font-family:sans-serif}"
                + ".box{height:100%;display:flex;align-items:center;justify-content:center;text-align:center}.logo{width:68px;height:68px;margin:0 auto 18px;border:2px solid #43e8d8;border-radius:23px;display:grid;place-items:center;background:#0a171c;color:#9cff47;font-size:36px;font-weight:900;box-shadow:0 0 34px #43e8d84d}.mark{color:#f4fff7;font-size:27px;font-weight:850;letter-spacing:-.03em}"
                + ".sub{margin-top:12px;color:#9fb2a8;font-size:15px}</style></head><body><div class='box'><div>"
                + "<div class='logo'>M</div><div class='mark'>MichNvidiaAndroid</div><div class='sub'>" + safe + "</div>"
                + "</div></div></body></html>";
        webView.loadDataWithBaseURL(null, html, "text/html", "UTF-8", null);
    }

    @Override protected void onResume() {
        super.onResume();
        if (destroyed || webView == null) return;
        startRuntimeWatchdog();
        String current = webView.getUrl();
        if (current == null || !current.startsWith(WEB_URL)) {
            guiLoaded = false;
            waitForRuntimeOnce();
        } else {
            guiLoaded = true;
            ensureProgressAssetInjected(webView, "resume");
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == FILE_CHOOSER_REQUEST && fileChooserCallback != null) {
            Uri[] result = resultCode == RESULT_OK ? WebChromeClient.FileChooserParams.parseResult(resultCode, data) : null;
            fileChooserCallback.onReceiveValue(result);
            fileChooserCallback = null;
        }
    }

    @Override public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }

    @Override protected void onDestroy() {
        destroyed = true;
        mainHandler.removeCallbacksAndMessages(null);
        if (fileChooserCallback != null) fileChooserCallback.onReceiveValue(null);
        if (pendingMediaPermission != null) pendingMediaPermission.deny();
        if (webView != null) webView.destroy();
        super.onDestroy();
    }
}
