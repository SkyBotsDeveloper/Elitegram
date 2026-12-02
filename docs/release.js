"use strict";

async function showRelease() {
  const response = await fetch("updates/android.json", { cache: "no-cache" });
  if (!response.ok) return;

  const release = await response.json();
  const version = release.versionName;
  const base = "https://github.com/SkyBotsDeveloper/Elitegram/releases";
  if (release.packageName !== "com.skybotsdeveloper.elitegram"
      || typeof version !== "string" || !/^\d+\.\d+\.\d+$/.test(version)
      || !Number.isSafeInteger(release.versionCode) || release.versionCode < 73479
      || typeof release.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(release.sha256)
      || release.apkUrl !== `${base}/download/v${version}/Elitegram-v${version}.apk`
      || release.releaseUrl !== `${base}/tag/v${version}`) return;

  document.querySelectorAll("[data-release-version]").forEach(node => {
    node.textContent = version;
  });
  document.querySelectorAll("[data-release-apk]").forEach(node => {
    node.href = release.apkUrl;
  });
  document.querySelector("[data-release-hash]").textContent = release.sha256;
  document.querySelector("[data-release-notes]").href = release.releaseUrl;
}

showRelease().catch(() => {
  // Keep the verified links embedded in the page if the manifest is unavailable.
});
