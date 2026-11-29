package org.telegram.messenger;

import java.net.URL;
import java.util.Locale;

final class ElitegramUpdateTrust {
    static final String PACKAGE = "com.skybotsdeveloper.elitegram";
    // Public fingerprint for the owner-approved 2026 production signer.
    static final String PRODUCTION_CERT_SHA256 = "305ad0e48f841ebc0012f9a89b26f5d3d3133ceae955a43bf9db1a8ae50cc8cd";
    private static final String RELEASES = "https://github.com/SkyBotsDeveloper/Elitegram/releases/";

    private ElitegramUpdateTrust() {}

    static boolean isRelease(String version, String releaseUrl, String apkUrl, String hash) {
        if (!version.matches("[0-9]{1,4}\\.[0-9]{1,4}\\.[0-9]{1,4}") || !hash.matches("[a-fA-F0-9]{64}")) return false;
        String tag = "v" + version;
        return (RELEASES + "tag/" + tag).equals(releaseUrl)
                && (RELEASES + "download/" + tag + "/Elitegram-" + tag + ".apk").equals(apkUrl);
    }

    static boolean isTransport(URL url, boolean initial) {
        String host = url.getHost().toLowerCase(Locale.ROOT);
        boolean allowed = initial ? host.equals("github.com")
                : host.equals("release-assets.githubusercontent.com") || host.equals("objects.githubusercontent.com");
        return allowed && "https".equals(url.getProtocol()) && url.getUserInfo() == null
                && url.getRef() == null && (url.getPort() == -1 || url.getPort() == 443);
    }
}
