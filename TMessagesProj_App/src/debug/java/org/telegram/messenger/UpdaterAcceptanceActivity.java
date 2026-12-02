package org.telegram.messenger;

import android.app.Activity;
import android.content.Context;
import android.content.pm.PackageInfo;
import android.os.Bundle;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.text.TextUtils;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

/** Debug-only, isolated acceptance UI for the real Elitegram updater. */
public final class UpdaterAcceptanceActivity extends Activity {
    private static final String TAG = "ElitegramUpdaterAcceptance";
    private static final String TEST_PACKAGE = "com.skybotsdeveloper.elitegram.updateracceptance";
    private static final String FIXTURES = "updater-acceptance-fixtures";
    private static final String RESULT_FILE = "updater-acceptance-result.txt";
    private static final String RETENTION_PREFS = "updater_acceptance_retention";
    private static final String RETENTION_KEY = "sentinel";
    private static final String RETENTION_VALUE = "same-signer-in-place-update";

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ArrayList<String> results = new ArrayList<>();
    private TextView output;
    private Button installerButton;
    private String candidateVersion;
    private long candidateVersionCode;
    private boolean retentionReported;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!BuildConfig.DEBUG || !TEST_PACKAGE.equals(getPackageName())) {
            finish();
            return;
        }
        candidateVersion = getIntent().getStringExtra("candidate-version");
        candidateVersionCode = getIntent().getLongExtra("candidate-code", -1);
        setTitle("Elitegram updater acceptance");
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        output = new TextView(this);
        output.setTextIsSelectable(true);
        ScrollView scroll = new ScrollView(this);
        scroll.addView(output);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        installerButton = new Button(this);
        installerButton.setText("Continue with Android install approval");
        installerButton.setEnabled(false);
        installerButton.setOnClickListener(v -> ElitegramUpdateDownload.install(this));
        root.addView(installerButton, new LinearLayout.LayoutParams(-1, -2));
        setContentView(root);

        boolean verifyOnly = getIntent().getBooleanExtra("verify-retained-data", false);
        try {
            verifyOnly |= candidateVersionCode > 0 && currentVersionCode() >= candidateVersionCode
                    && getSharedPreferences(RETENTION_PREFS, MODE_PRIVATE).contains(RETENTION_KEY);
        } catch (Exception ignored) {
            // The acceptance run below records package metadata failures explicitly.
        }
        if (verifyOnly) {
            loadReport();
            verifyRetainedData();
        } else {
            new Thread(this::runAcceptance, "UpdaterAcceptanceSuite").start();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        updateInstallerButton();
        verifyRetainedData();
    }

    private void runAcceptance() {
        try {
            File fixtureDir = new File(getFilesDir(), FIXTURES);
            File candidate = new File(fixtureDir, "candidate.apk");
            File wrongSigner = new File(fixtureDir, "wrong-signer.apk");
            require(candidate.isFile() && wrongSigner.isFile(), "test fixtures are staged");
            require(candidateVersion != null && candidateVersion.matches("[0-9]+\\.[0-9]+\\.[0-9]+")
                    && candidateVersionCode > currentVersionCode(), "candidate release metadata is newer");
            require(getPackageName().equals(TEST_PACKAGE), "isolated package ID");
            require(!ElitegramUpdateTrust.isTransport(new URL("http://github.com/fixture.apk"), true),
                    "production transport rejects plaintext HTTP");
            require(!ElitegramUpdateTrust.isTransport(new URL("https://example.invalid/fixture.apk"), true),
                    "production transport rejects an untrusted origin");

            String candidateHash = sha256(candidate);
            String wrongSignerHash = sha256(wrongSigner);
            ElitegramUpdateChecker.Release validRelease = release(candidateHash);
            ElitegramUpdateChecker.Release wrongSignerRelease = release(wrongSignerHash);
            verifyBanner(validRelease, null, 0, R.string.ElitegramUpdateNow,
                    R.string.ElitegramUpdateLater, true);

            ElitegramUpdateDownload.Transfer failure = start(validRelease, url -> new Response(url, 503, null, -1));
            awaitFinished(failure, 20);
            require(mainCall(() -> failure.error) == R.string.ElitegramUpdateDownloadError, "HTTP 503 maps to download error");
            verifyBanner(validRelease, failure, R.string.ElitegramUpdateDownloadError,
                    R.string.ElitegramUpdateRetry, R.string.ElitegramUpdateLater, true);
            require(noPartialFiles(), "HTTP 503 partial cleanup");

            ElitegramUpdateDownload.Transfer retry = start(validRelease, url -> fileResponse(url, candidate));
            awaitFinished(retry, 120);
            require(mainCall(retry::isReady) && mainCall(() -> retry.error) == 0, "retry after HTTP 503 succeeds");
            verifyBanner(validRelease, retry, 0, R.string.ElitegramUpdateInstall,
                    R.string.ElitegramUpdateLater, true);
            ElitegramUpdateDownload.discardAcceptanceReady(retry);

            ElitegramUpdateDownload.Transfer interrupted = start(validRelease,
                    url -> fileResponse(url, candidate, new InterruptedInputStream(candidate, 1024 * 1024)));
            awaitFinished(interrupted, 30);
            require(mainCall(() -> interrupted.error) == R.string.ElitegramUpdateDownloadError,
                    "interrupted transfer maps to download error");
            verifyBanner(validRelease, interrupted, R.string.ElitegramUpdateDownloadError,
                    R.string.ElitegramUpdateRetry, R.string.ElitegramUpdateLater, true);
            require(noPartialFiles(), "interrupted transfer partial cleanup");

            ElitegramUpdateDownload.Transfer checksum = start(release(repeat('0', 64)),
                    url -> fileResponse(url, candidate));
            awaitFinished(checksum, 120);
            require(mainCall(() -> checksum.error) == R.string.ElitegramUpdateInvalid,
                    "checksum mismatch rejected");
            verifyBanner(validRelease, checksum, R.string.ElitegramUpdateInvalid,
                    R.string.ElitegramUpdateRetry, R.string.ElitegramUpdateLater, true);
            require(noPartialFiles(), "checksum rejection partial cleanup");

            ElitegramUpdateDownload.Transfer signer = start(wrongSignerRelease, url -> fileResponse(url, wrongSigner));
            awaitFinished(signer, 120);
            require(mainCall(() -> signer.error) == R.string.ElitegramUpdateInvalid,
                    "different signer rejected");
            verifyBanner(wrongSignerRelease, signer, R.string.ElitegramUpdateInvalid,
                    R.string.ElitegramUpdateRetry, R.string.ElitegramUpdateLater, true);
            require(noPartialFiles(), "signer rejection partial cleanup");

            BlockingInputStream blockedStream = new BlockingInputStream(candidate, 2 * 1024 * 1024);
            ElitegramUpdateDownload.Transfer cancelled = start(validRelease,
                    url -> fileResponse(url, candidate, blockedStream));
            require(blockedStream.blocked.await(30, TimeUnit.SECONDS), "download reached cancellable in-flight state");
            require(start(validRelease, url -> { throw new IOException("duplicate transport must not open"); }) == cancelled,
                    "concurrent duplicate start reuses the active transfer");
            boolean progressVisible = waitForProgress(cancelled, 20);
            verifyRunningBanner(validRelease, cancelled);
            mainCall(() -> {
                ElitegramUpdateDownload.cancel();
                return null;
            });
            blockedStream.resume.countDown();
            awaitFinished(cancelled, 30);
            require(progressVisible, "download progress callback observed");
            require(!mainCall(cancelled::isReady) && mainCall(() -> cancelled.error) == 0,
                    "cancellation leaves no installable APK");
            verifyBanner(validRelease, cancelled, 0, R.string.ElitegramUpdateNow,
                    R.string.ElitegramUpdateLater, true);
            require(noPartialFiles(), "cancelled transfer partial cleanup");

            ElitegramUpdateDownload.Transfer recovered = start(validRelease, url -> fileResponse(url, candidate));
            awaitFinished(recovered, 120);
            require(mainCall(recovered::isReady) && mainCall(() -> recovered.error) == 0,
                    "successful recovery after cancellation");
            verifyBanner(validRelease, recovered, 0, R.string.ElitegramUpdateInstall,
                    R.string.ElitegramUpdateLater, true);
            writeRetentionSentinel();
            record("PASS", "all updater failure/retry, verification, cancellation and rendering checks completed");
            requestInstallerPermission(recovered);
        } catch (Throwable error) {
            record("FAIL", error.getClass().getSimpleName() + ": " + safeMessage(error));
        } finally {
            saveReport();
            main.post(this::updateInstallerButton);
        }
    }

    private ElitegramUpdateDownload.Transfer start(ElitegramUpdateChecker.Release release,
            ElitegramUpdateDownload.AcceptanceConnectionFactory factory) throws Exception {
        return mainCall(() -> ElitegramUpdateDownload.startForAcceptance(this, release, factory));
    }

    private ElitegramUpdateChecker.Release release(String hash) throws Exception {
        String tag = "v" + candidateVersion;
        String root = "https://github.com/SkyBotsDeveloper/Elitegram/releases/";
        JSONObject json = new JSONObject()
                .put("packageName", "com.skybotsdeveloper.elitegram")
                .put("versionName", candidateVersion)
                .put("versionCode", candidateVersionCode)
                .put("minSdk", 23)
                .put("releaseUrl", root + "tag/" + tag)
                .put("apkUrl", root + "download/" + tag + "/Elitegram-" + tag + ".apk")
                .put("sha256", hash);
        Method parse = ElitegramUpdateChecker.class.getDeclaredMethod("parse", String.class);
        parse.setAccessible(true);
        ElitegramUpdateChecker.Release result = (ElitegramUpdateChecker.Release) parse.invoke(null, json.toString());
        require(result != null, "production release metadata parser accepts the controlled fixture");
        return result;
    }

    private long currentVersionCode() throws Exception {
        PackageInfo info = getPackageManager().getPackageInfo(getPackageName(), 0);
        return Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
    }

    private void awaitFinished(ElitegramUpdateDownload.Transfer job, int timeoutSeconds) throws Exception {
        long deadline = System.currentTimeMillis() + TimeUnit.SECONDS.toMillis(timeoutSeconds);
        while (System.currentTimeMillis() < deadline) {
            if (!mainCall(() -> job.running)) return;
            Thread.sleep(25);
        }
        throw new IOException("updater transfer timed out");
    }

    private boolean waitForProgress(ElitegramUpdateDownload.Transfer job, int timeoutSeconds) throws Exception {
        long deadline = System.currentTimeMillis() + TimeUnit.SECONDS.toMillis(timeoutSeconds);
        while (System.currentTimeMillis() < deadline) {
            if (mainCall(() -> job.progress >= 0)) return true;
            Thread.sleep(25);
        }
        return false;
    }

    private void verifyBanner(ElitegramUpdateChecker.Release release, ElitegramUpdateDownload.Transfer job,
                              int expectedMessage, int expectedPrimary, int expectedSecondary,
                              boolean primaryVisible) throws Exception {
        String[] actual = mainCall(() -> renderBanner(release, job));
        require(actual[0].contains(getString(R.string.ElitegramUpdateVersion, release.versionName)),
                "banner version label uses production resource");
        if (expectedMessage != 0) {
            require(actual[0].contains(getString(expectedMessage)), "banner error uses production resource");
        }
        require(actual[1].equals(getString(expectedSecondary)), "banner secondary action uses production resource");
        require(actual[2].equals(getString(expectedPrimary)), "banner primary action uses production resource");
        require(Boolean.parseBoolean(actual[3]) == primaryVisible, "banner primary visibility matches transfer state");
    }

    private void verifyRunningBanner(ElitegramUpdateChecker.Release release,
                                     ElitegramUpdateDownload.Transfer job) throws Exception {
        String[] actual = mainCall(() -> renderBanner(release, job));
        require(actual[1].equals(getString(R.string.ElitegramUpdateCancel)), "running banner exposes Cancel");
        require("true".equals(actual[4]), "running banner hides primary action");
        require(actual[0].contains(getString(R.string.ElitegramUpdatePercent, job.progress)),
                "running banner renders actual progress resource");
        record("PASS", "production banner renders download progress and cancellation action");
    }

    private String[] renderBanner(ElitegramUpdateChecker.Release release,
                                  ElitegramUpdateDownload.Transfer job) throws Exception {
        Class<?> type = Class.forName("org.telegram.ui.ElitegramUpdateBanner");
        Constructor<?> constructor = type.getDeclaredConstructor(Context.class);
        constructor.setAccessible(true);
        LinearLayout banner = (LinearLayout) constructor.newInstance(this);
        Method render = type.getDeclaredMethod("renderState", ElitegramUpdateChecker.Release.class,
                ElitegramUpdateDownload.Transfer.class);
        render.setAccessible(true);
        render.invoke(banner, release, job);
        TextView status = (TextView) banner.getChildAt(0);
        TextView secondary = (TextView) banner.getChildAt(1);
        TextView primary = (TextView) banner.getChildAt(2);
        return new String[] {status.getText().toString(), secondary.getText().toString(),
                primary.getText().toString(), Boolean.toString(primary.getVisibility() == View.VISIBLE),
                Boolean.toString(primary.getVisibility() == View.GONE)};
    }

    private boolean noPartialFiles() {
        File dir = new File(getCacheDir(), "elitegram-updates");
        File[] files = dir.listFiles((parent, name) -> name.endsWith(".partial.apk"));
        return files == null || files.length == 0;
    }

    private void requestInstallerPermission(ElitegramUpdateDownload.Transfer job) throws Exception {
        boolean allowed = canRequestPackageInstalls();
        int error = mainCall(() -> {
            ElitegramUpdateDownload.install(this);
            return job.error;
        });
        if (!allowed) {
            require(error == R.string.ElitegramUpdatePermission, "installer handoff requests Android source approval");
            verifyBanner(job.release, job, R.string.ElitegramUpdatePermission,
                    R.string.ElitegramUpdateInstall, R.string.ElitegramUpdateLater, true);
            record("NOT TESTED", "PackageInstaller confirmation waits for Android's user-approved unknown-source setting");
        } else {
            require(error == 0, "installer handoff launched without bypassing system approval");
            record("NOT TESTED", "Android PackageInstaller confirmation must be approved by the device user");
        }
    }

    private void writeRetentionSentinel() throws IOException {
        getSharedPreferences(RETENTION_PREFS, MODE_PRIVATE).edit().putString(RETENTION_KEY, RETENTION_VALUE).commit();
        try (FileOutputStream output = new FileOutputStream(new File(getFilesDir(), "updater-retention-sentinel.bin"))) {
            output.write(RETENTION_VALUE.getBytes(StandardCharsets.UTF_8));
        }
        record("READY", "private preference/file sentinels staged for post-installer retention verification");
    }

    private void verifyRetainedData() {
        if (retentionReported || candidateVersionCode <= 0) return;
        try {
            if (currentVersionCode() < candidateVersionCode) return;
            String preference = getSharedPreferences(RETENTION_PREFS, MODE_PRIVATE).getString(RETENTION_KEY, "");
            File file = new File(getFilesDir(), "updater-retention-sentinel.bin");
            boolean fileMatch = false;
            if (file.isFile()) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                try (FileInputStream input = new FileInputStream(file)) {
                    byte[] buffer = new byte[256];
                    for (int count; (count = input.read(buffer)) != -1; ) bytes.write(buffer, 0, count);
                }
                fileMatch = RETENTION_VALUE.equals(new String(bytes.toByteArray(), StandardCharsets.UTF_8));
            }
            boolean pass = RETENTION_VALUE.equals(preference) && fileMatch;
            retentionReported = true;
            record(pass ? "PASS" : "FAIL", "same-signer in-place update private-data sentinel check");
            saveReport();
        } catch (Exception error) {
            record("FAIL", "private-data sentinel check: " + error.getClass().getSimpleName());
        }
    }

    private void updateInstallerButton() {
        if (installerButton == null) return;
        ElitegramUpdateDownload.Transfer job = ElitegramUpdateDownload.current();
        boolean ready = job != null && job.isReady();
        installerButton.setEnabled(ready);
        installerButton.setText(canRequestPackageInstalls()
                ? "Open Android installer" : "Continue with Android install approval");
    }

    private boolean canRequestPackageInstalls() {
        return Build.VERSION.SDK_INT >= 26 && getPackageManager().canRequestPackageInstalls();
    }

    private <T> T mainCall(java.util.concurrent.Callable<T> action) throws Exception {
        if (Looper.myLooper() == Looper.getMainLooper()) return action.call();
        FutureTask<T> task = new FutureTask<>(action);
        runOnUiThread(task);
        return task.get(20, TimeUnit.SECONDS);
    }

    private void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
        record("PASS", message);
    }

    private synchronized void record(String status, String message) {
        String line = status + " " + message;
        results.add(line);
        Log.i(TAG, line);
        main.post(() -> {
            if (output != null) output.append(line + "\n");
        });
    }

    private synchronized void saveReport() {
        File report = new File(getFilesDir(), RESULT_FILE);
        try (FileOutputStream stream = new FileOutputStream(report)) {
            for (String line : results) stream.write((line + "\n").getBytes(StandardCharsets.UTF_8));
        } catch (IOException error) {
            Log.e(TAG, "Could not save acceptance result", error);
        }
    }

    private synchronized void loadReport() {
        File report = new File(getFilesDir(), RESULT_FILE);
        if (!report.isFile()) return;
        try (FileInputStream input = new FileInputStream(report);
             ByteArrayOutputStream bytes = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[2048];
            for (int count; (count = input.read(buffer)) != -1; ) bytes.write(buffer, 0, count);
            String[] lines = new String(bytes.toByteArray(), StandardCharsets.UTF_8).split("\\n");
            for (String line : lines) if (!line.isEmpty()) results.add(line);
            if (output != null) output.setText(TextUtils.join("\n", results));
        } catch (IOException error) {
            Log.e(TAG, "Could not load acceptance result", error);
        }
    }

    private static String sha256(File file) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (FileInputStream input = new FileInputStream(file)) {
            byte[] buffer = new byte[65536];
            for (int count; (count = input.read(buffer)) != -1; ) digest.update(buffer, 0, count);
        }
        StringBuilder result = new StringBuilder(64);
        for (byte value : digest.digest()) result.append(String.format(java.util.Locale.ROOT, "%02x", value & 0xff));
        return result.toString();
    }

    private static String repeat(char value, int count) {
        char[] chars = new char[count];
        java.util.Arrays.fill(chars, value);
        return new String(chars);
    }

    private static String safeMessage(Throwable error) {
        String message = error.getMessage();
        return message == null ? "no detail" : message.replaceAll("[\\r\\n]", " ");
    }

    private interface InputFactory {
        InputStream open() throws IOException;
    }

    private static Response fileResponse(URL url, File file) {
        return fileResponse(url, file, () -> new FileInputStream(file));
    }

    private static Response fileResponse(URL url, File file, InputStream stream) {
        return fileResponse(url, file, () -> stream);
    }

    private static Response fileResponse(URL url, File file, InputFactory stream) {
        return new Response(url, HttpURLConnection.HTTP_OK, stream, (int) file.length());
    }

    private static final class Response extends HttpURLConnection {
        private final int status;
        private final InputFactory stream;
        private final int length;

        Response(URL url, int status, InputFactory stream, int length) {
            super(url);
            this.status = status;
            this.stream = stream;
            this.length = length;
        }

        @Override public int getResponseCode() { return status; }
        @Override public int getContentLength() { return length; }
        @Override public InputStream getInputStream() throws IOException {
            if (status != HTTP_OK || stream == null) throw new IOException("no response body");
            return stream.open();
        }
        @Override public void disconnect() {}
        @Override public boolean usingProxy() { return false; }
        @Override public void connect() {}
    }

    private static final class InterruptedInputStream extends InputStream {
        private final FileInputStream input;
        private long remaining;

        InterruptedInputStream(File file, long bytesBeforeFailure) throws IOException {
            input = new FileInputStream(file);
            remaining = bytesBeforeFailure;
        }

        @Override public int read(byte[] target, int offset, int length) throws IOException {
            if (remaining <= 0) throw new IOException("controlled interrupted download");
            int count = input.read(target, offset, (int) Math.min(length, remaining));
            if (count > 0) remaining -= count;
            return count;
        }

        @Override public int read() throws IOException {
            byte[] one = new byte[1];
            int count = read(one, 0, 1);
            return count < 0 ? -1 : one[0] & 0xff;
        }

        @Override public void close() throws IOException { input.close(); }
    }

    private static final class BlockingInputStream extends InputStream {
        final CountDownLatch blocked = new CountDownLatch(1);
        final CountDownLatch resume = new CountDownLatch(1);
        private final FileInputStream input;
        private long beforeBlock;

        BlockingInputStream(File file, long bytesBeforeBlock) throws IOException {
            input = new FileInputStream(file);
            beforeBlock = bytesBeforeBlock;
        }

        @Override public int read(byte[] target, int offset, int length) throws IOException {
            if (beforeBlock <= 0) {
                blocked.countDown();
                try {
                    if (!resume.await(30, TimeUnit.SECONDS)) throw new IOException("controlled cancellation timeout");
                } catch (InterruptedException error) {
                    Thread.currentThread().interrupt();
                    throw new IOException("controlled stream interrupted", error);
                }
                return -1;
            }
            int count = input.read(target, offset, (int) Math.min(length, beforeBlock));
            if (count > 0) beforeBlock -= count;
            return count;
        }

        @Override public int read() throws IOException {
            byte[] one = new byte[1];
            int count = read(one, 0, 1);
            return count < 0 ? -1 : one[0] & 0xff;
        }

        @Override public void close() throws IOException { input.close(); }
    }
}
