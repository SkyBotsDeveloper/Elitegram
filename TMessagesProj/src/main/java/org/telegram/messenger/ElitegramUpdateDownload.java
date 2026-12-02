package org.telegram.messenger;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import android.os.SystemClock;
import android.provider.Settings;

import androidx.core.content.FileProvider;
import androidx.core.content.pm.PackageInfoCompat;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.HashSet;

public final class ElitegramUpdateDownload {
    private static final long MAX_BYTES = 350L * 1024 * 1024;
    private static final long STALE_MS = 24L * 60 * 60 * 1000;
    private static Transfer transfer;

    private ElitegramUpdateDownload() {}

    interface AcceptanceConnectionFactory {
        HttpURLConnection open(URL url) throws IOException;
    }

    public static final class Transfer {
        public final ElitegramUpdateChecker.Release release;
        public boolean running = true;
        public int progress = -1;
        public int error;
        private final boolean acceptanceOnly;
        private final AcceptanceConnectionFactory acceptanceConnections;
        private volatile boolean cancelled;
        private File ready;

        private Transfer(ElitegramUpdateChecker.Release release, boolean acceptanceOnly,
                         AcceptanceConnectionFactory acceptanceConnections) {
            this.release = release;
            this.acceptanceOnly = acceptanceOnly;
            this.acceptanceConnections = acceptanceConnections;
        }

        public boolean isReady() {
            return ready != null;
        }
    }

    // All public state transitions run on the main thread.
    public static Transfer current() {
        return transfer;
    }

    public static void start(Context context, ElitegramUpdateChecker.Release release) {
        start(context, release, null, false);
    }

    static Transfer startForAcceptance(Context context, ElitegramUpdateChecker.Release release,
                                       AcceptanceConnectionFactory connections) {
        if (connections == null || !BuildConfig.DEBUG
                || !isAcceptancePackage(context)
                || (context.getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) == 0) {
            throw new SecurityException("Updater acceptance transport is unavailable in this build");
        }
        return start(context, release, connections, true);
    }

    private static Transfer start(Context context, ElitegramUpdateChecker.Release release,
                                  AcceptanceConnectionFactory connections, boolean acceptanceOnly) {
        if (transfer != null && transfer.running) return transfer;
        Context app = context.getApplicationContext();
        Transfer job = transfer = new Transfer(release, acceptanceOnly, connections);
        new Thread(() -> download(app, job), "ElitegramApkDownload").start();
        changed();
        return job;
    }

    private static boolean isAcceptancePackage(Context context) {
        return context.getPackageName().equals(ElitegramUpdateTrust.PACKAGE + ".updateracceptance");
    }

    static void discardAcceptanceReady(Transfer job) {
        if (job == null || !job.acceptanceOnly || !BuildConfig.DEBUG) return;
        if (job.ready != null) {
            job.ready.delete();
            job.ready = null;
        }
    }

    public static void cancel() {
        if (transfer != null && transfer.running) transfer.cancelled = true;
    }

    public static void install(Activity activity) {
        Transfer job = transfer;
        if (job == null || job.ready == null) return;
        try {
            if (!job.ready.isFile() || !matchesInstalledVersion(activity, job.release)) {
                job.ready.delete();
                job.ready = null;
                job.error = R.string.ElitegramUpdateInvalid;
            } else if (Build.VERSION.SDK_INT >= 26 && !activity.getPackageManager().canRequestPackageInstalls()) {
                activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.fromParts("package", activity.getPackageName(), null)));
                job.error = R.string.ElitegramUpdatePermission;
            } else {
                Uri uri = FileProvider.getUriForFile(activity, activity.getPackageName() + ".provider", job.ready);
                Intent installer = new Intent(Intent.ACTION_VIEW)
                        .setDataAndType(uri, "application/vnd.android.package-archive")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                if (Build.VERSION.SDK_INT >= 24) {
                    ResolveInfo info = activity.getPackageManager().resolveActivity(installer,
                            PackageManager.MATCH_DEFAULT_ONLY | PackageManager.MATCH_SYSTEM_ONLY);
                    if (info == null || info.activityInfo == null) throw new IllegalStateException("No system installer");
                    installer.setClassName(info.activityInfo.packageName, info.activityInfo.name);
                }
                activity.startActivity(installer);
                job.error = 0;
            }
        } catch (RuntimeException | PackageManager.NameNotFoundException e) {
            job.error = R.string.ElitegramUpdateInstallerError;
        }
        changed();
    }

    static void prune(Context context) {
        File dir = new File(context.getCacheDir(), "elitegram-updates");
        File[] files = dir.listFiles();
        if (files == null) return;
        long now = System.currentTimeMillis();
        for (File file : files) {
            if (file.isFile() && file.getName().startsWith("elitegram-")
                    && now - file.lastModified() > STALE_MS) {
                file.delete();
            }
        }
    }

    private static void download(Context context, Transfer job) {
        File partial = null;
        File ready = null;
        int error = 0;
        try {
            File dir = new File(context.getCacheDir(), "elitegram-updates");
            if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("cache");
            prune(context);
            partial = File.createTempFile("elitegram-", ".partial.apk", dir);
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            HttpURLConnection connection = openAsset(job);
            try {
                long length = connection.getContentLength();
                if (length > MAX_BYTES || (length > 0 && length + 16L * 1024 * 1024 > dir.getUsableSpace())) {
                    error = R.string.ElitegramUpdateStorage;
                    throw new IOException("size");
                }
                long deadline = SystemClock.elapsedRealtime() + 15 * 60 * 1000L;
                long total = 0;
                int lastProgress = -2;
                try (InputStream input = connection.getInputStream(); FileOutputStream output = new FileOutputStream(partial)) {
                    byte[] buffer = new byte[65536];
                    for (int count; (count = input.read(buffer)) != -1; ) {
                        total += count;
                        if (job.cancelled || total > MAX_BYTES || SystemClock.elapsedRealtime() > deadline) {
                            throw new IOException("interrupted");
                        }
                        output.write(buffer, 0, count);
                        hash.update(buffer, 0, count);
                        int progress = length > 0 ? (int) Math.min(99, 100 * total / length) : -1;
                        if (progress != lastProgress) {
                            lastProgress = progress;
                            AndroidUtilities.runOnUIThread(() -> {
                                if (transfer == job && job.running && !job.cancelled) {
                                    job.progress = progress;
                                    changed();
                                }
                            });
                        }
                    }
                }
                if (length >= 0 && total != length) throw new IOException("truncated");
            } finally {
                connection.disconnect();
            }
            error = R.string.ElitegramUpdateInvalid;
            if (!MessageDigest.isEqual(hash.digest(), decodeHash(job.release.sha256)) || !matchesArchive(context, partial, job)) {
                throw new IOException("verification");
            }
            File apk = new File(dir, partial.getName().replace(".partial.apk", ".apk"));
            if (job.cancelled || !partial.renameTo(apk)) throw new IOException("cache");
            ready = apk;
            error = 0;
        } catch (Exception e) {
            if (error == 0) error = R.string.ElitegramUpdateDownloadError;
        } finally {
            if (partial != null) partial.delete();
            File result = ready;
            int failure = error;
            AndroidUtilities.runOnUIThread(() -> {
                job.running = false;
                if (job.cancelled && result != null) result.delete();
                job.ready = job.cancelled ? null : result;
                job.error = job.cancelled ? 0 : failure;
                changed();
            });
        }
    }

    private static HttpURLConnection openAsset(Transfer job) throws IOException {
        URL url = new URL(job.release.apkUrl);
        for (int hop = 0; hop < 4 && !job.cancelled; hop++) {
            if (!ElitegramUpdateTrust.isTransport(url, hop == 0)) break;
            HttpURLConnection connection = job.acceptanceOnly
                    ? job.acceptanceConnections.open(url)
                    : (HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(10000);
            connection.setReadTimeout(10000);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("Accept-Encoding", "identity");
            boolean keep = false;
            try {
                int status = connection.getResponseCode();
                if (status == HttpURLConnection.HTTP_OK) {
                    keep = true;
                    return connection;
                }
                String location = connection.getHeaderField("Location");
                if (location == null || (status != 301 && status != 302 && status != 303
                        && status != 307 && status != 308)) break;
                url = new URL(url, location);
            } finally {
                if (!keep) connection.disconnect();
            }
        }
        throw new IOException("untrusted or unavailable APK");
    }

    private static byte[] decodeHash(String hex) {
        byte[] bytes = new byte[32];
        for (int i = 0; i < bytes.length; ++i) {
            bytes[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return bytes;
    }

    private static boolean matchesInstalledVersion(Context context, ElitegramUpdateChecker.Release release)
            throws PackageManager.NameNotFoundException {
        return PackageInfoCompat.getLongVersionCode(context.getPackageManager()
                .getPackageInfo(context.getPackageName(), 0)) < release.versionCode;
    }

    @SuppressWarnings("deprecation")
    private static boolean matchesArchive(Context context, File apk, Transfer job)
            throws PackageManager.NameNotFoundException {
        ElitegramUpdateChecker.Release release = job.release;
        PackageManager pm = context.getPackageManager();
        int flags = Build.VERSION.SDK_INT >= 28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES;
        PackageInfo incoming = pm.getPackageArchiveInfo(apk.getAbsolutePath(), flags);
        if (incoming == null || incoming.applicationInfo == null || !context.getPackageName().equals(incoming.packageName)
                || !release.versionName.equals(incoming.versionName)
                || PackageInfoCompat.getLongVersionCode(incoming) != release.versionCode
                || !matchesInstalledVersion(context, release)
                || (Build.VERSION.SDK_INT >= 24 && incoming.applicationInfo.minSdkVersion > Build.VERSION.SDK_INT)) {
            return false;
        }
        Signature[] candidate = signers(incoming);
        Signature[] installed = signers(pm.getPackageInfo(context.getPackageName(), flags));
        if (candidate == null || installed == null || candidate.length != 1
                || !new HashSet<>(Arrays.asList(candidate)).equals(new HashSet<>(Arrays.asList(installed)))) {
            return false;
        }
        // The isolated acceptance build has its own package ID and debug signer.
        // Its archive must still match the installed test app signer. Release builds
        // always require the owner-pinned production certificate below.
        if (job.acceptanceOnly && BuildConfig.DEBUG && isAcceptancePackage(context)
                && (context.getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            return true;
        }
        try {
            byte[] actual = MessageDigest.getInstance("SHA-256").digest(candidate[0].toByteArray());
            return MessageDigest.isEqual(actual, decodeHash(ElitegramUpdateTrust.PRODUCTION_CERT_SHA256));
        } catch (java.security.NoSuchAlgorithmException impossible) {
            return false;
        }
    }

    @SuppressWarnings("deprecation")
    private static Signature[] signers(PackageInfo info) {
        if (Build.VERSION.SDK_INT < 28) return info.signatures;
        return info.signingInfo == null ? null : info.signingInfo.getApkContentsSigners();
    }

    private static void changed() {
        NotificationCenter.getGlobalInstance().postNotificationName(NotificationCenter.appUpdateAvailable);
    }
}
