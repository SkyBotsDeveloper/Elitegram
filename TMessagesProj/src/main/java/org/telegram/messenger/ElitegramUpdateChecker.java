package org.telegram.messenger;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.SystemClock;

import androidx.core.content.pm.PackageInfoCompat;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;

/**
 * Process-wide update check. Activity and dialog state belong to LaunchActivity.
 */
public final class ElitegramUpdateChecker {
    private static final String PACKAGE_NAME = "com.skybotsdeveloper.elitegram";
    private static final String MANIFEST_URL = "https://skybotsdeveloper.github.io/Elitegram/updates/android.json";
    private static final String RELEASES_URL = "https://github.com/SkyBotsDeveloper/Elitegram/releases/";
    private static final long CHECK_INTERVAL_MS = TimeUnit.HOURS.toMillis(24);
    private static final long REMINDER_INTERVAL_MS = TimeUnit.DAYS.toMillis(3);
    private static final int MAX_BYTES = 16 * 1024;
    private static final int IO_TIMEOUT_MS = 5000;
    private static final int READ_BUDGET_MS = 8000;
    private static final String LAST_ATTEMPT = "last_attempt";
    private static final String CACHED_MANIFEST = "cached_manifest";
    private static final String REMINDER_VERSION = "reminder_version";
    private static final String REMINDER_AT = "reminder_at";

    private static boolean checking;

    private ElitegramUpdateChecker() {}

    public static final class Release {
        public final String versionName;
        public final long versionCode;
        public final String releaseUrl;
        private final int minSdk;

        private Release(String versionName, long versionCode, String releaseUrl, int minSdk) {
            this.versionName = versionName;
            this.versionCode = versionCode;
            this.releaseUrl = releaseUrl;
            this.minSdk = minSdk;
        }
    }

    // Called on the main thread. The callback is always posted back to that thread.
    public static void check(Context context, boolean force, Runnable onFinished) {
        if (!PACKAGE_NAME.equals(context.getPackageName()) || checking) {
            onFinished.run();
            return;
        }
        SharedPreferences prefs = preferences(context);
        long now = System.currentTimeMillis();
        long last = prefs.getLong(LAST_ATTEMPT, 0);
        if (!force && last <= now && now - last < CHECK_INTERVAL_MS) {
            onFinished.run();
            return;
        }
        prefs.edit().putLong(LAST_ATTEMPT, now).apply();
        checking = true;
        Utilities.globalQueue.postRunnable(() -> {
            try {
                String json = fetchManifest();
                Release incoming = parse(json);
                Release cached = parse(prefs.getString(CACHED_MANIFEST, ""));
                if (incoming != null && (cached == null || incoming.versionCode >= cached.versionCode)) {
                    prefs.edit().putString(CACHED_MANIFEST, json).apply();
                }
            } catch (IOException ignored) {
                // A missing manifest and a transient network failure both leave the last good result intact.
            } finally {
                AndroidUtilities.runOnUIThread(() -> {
                    checking = false;
                    onFinished.run();
                });
            }
        });
    }

    public static Release getPromptableRelease(Context context) {
        if (!PACKAGE_NAME.equals(context.getPackageName())) {
            return null;
        }
        SharedPreferences prefs = preferences(context);
        Release release = parse(prefs.getString(CACHED_MANIFEST, ""));
        if (release == null || release.minSdk > Build.VERSION.SDK_INT) {
            return null;
        }
        try {
            long installed = PackageInfoCompat.getLongVersionCode(
                    context.getPackageManager().getPackageInfo(PACKAGE_NAME, 0));
            if (release.versionCode <= installed) {
                return null;
            }
        } catch (android.content.pm.PackageManager.NameNotFoundException ignored) {
            return null;
        }
        long lastPrompt = prefs.getLong(REMINDER_AT, 0);
        long now = System.currentTimeMillis();
        if (prefs.getLong(REMINDER_VERSION, 0) == release.versionCode
                && lastPrompt <= now && now - lastPrompt < REMINDER_INTERVAL_MS) {
            return null;
        }
        return release;
    }

    public static void rememberPrompt(Context context, Release release) {
        preferences(context).edit()
                .putLong(REMINDER_VERSION, release.versionCode)
                .putLong(REMINDER_AT, System.currentTimeMillis())
                .apply();
    }

    private static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences("elitegram_updates", Context.MODE_PRIVATE);
    }

    private static String fetchManifest() throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(MANIFEST_URL).openConnection();
        try {
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(IO_TIMEOUT_MS);
            connection.setReadTimeout(IO_TIMEOUT_MS);
            connection.setRequestProperty("Accept", "application/json");
            if (connection.getResponseCode() != HttpURLConnection.HTTP_OK
                    || connection.getContentLength() > MAX_BYTES) {
                throw new IOException("Update manifest unavailable");
            }
            long deadline = SystemClock.elapsedRealtime() + READ_BUDGET_MS;
            try (InputStream input = connection.getInputStream();
                 ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[2048];
                for (int count; (count = input.read(buffer)) != -1; ) {
                    if (output.size() + count > MAX_BYTES || SystemClock.elapsedRealtime() > deadline) {
                        throw new IOException("Update manifest exceeds limits");
                    }
                    output.write(buffer, 0, count);
                }
                return new String(output.toByteArray(), StandardCharsets.UTF_8);
            }
        } finally {
            connection.disconnect();
        }
    }

    private static Release parse(String json) {
        try {
            JSONObject obj = new JSONObject(json);
            Object code = obj.opt("versionCode");
            if (!(code instanceof Integer || code instanceof Long)
                    || !PACKAGE_NAME.equals(obj.optString("packageName"))) {
                return null;
            }
            long versionCode = ((Number) code).longValue();
            Object sdk = obj.opt("minSdk");
            if (!(sdk instanceof Integer) || (int) sdk < 1) {
                return null;
            }
            String versionName = obj.optString("versionName");
            if (versionCode <= 0 || versionCode > 2100000000L
                    || !versionName.matches("[0-9]{1,4}\\.[0-9]{1,4}\\.[0-9]{1,4}")
                    || !obj.optString("sha256").matches("[a-fA-F0-9]{64}")) {
                return null;
            }
            String tag = "v" + versionName;
            String releaseUrl = RELEASES_URL + "tag/" + tag;
            if (!releaseUrl.equals(obj.optString("releaseUrl"))
                    || !(RELEASES_URL + "download/" + tag + "/Elitegram-" + tag + ".apk")
                            .equals(obj.optString("apkUrl"))) {
                return null;
            }
            return new Release(versionName, versionCode, releaseUrl, (int) sdk);
        } catch (org.json.JSONException ignored) {
            return null;
        }
    }
}
