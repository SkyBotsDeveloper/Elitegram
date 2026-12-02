param(
    [string]$Serial,
    [string]$OutputRoot = 'C:\Elitegram-13.3.1-build\out',
    [string]$AvdName = 'PlayStore_Android13'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$sdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
$adb = Join-Path $sdk 'platform-tools\adb.exe'
$emulator = Join-Path $sdk 'emulator\emulator.exe'
$aapt = Join-Path $sdk 'build-tools\36.0.0\aapt.exe'
$apksigner = Join-Path $sdk 'build-tools\36.0.0\apksigner.bat'
$gradle = Join-Path $repo 'gradlew.bat'
$package = 'com.skybotsdeveloper.elitegram.updateracceptance'
$baselineApkPath = Join-Path $OutputRoot 'TMessagesProj_App\outputs\apk\afat\debug\app.apk'
$runRoot = Join-Path $OutputRoot 'updater-acceptance-runs'
$runDir = Join-Path $runRoot ([Guid]::NewGuid().ToString('N'))
$reportPath = Join-Path $repo 'test-reports\Elitegram-13.3.2-updater-harness.md'
$deviceReady = $false
$resultCaptured = $false
$testGoogleServices = Join-Path $repo 'TMessagesProj_App\src\debug\google-services.json'
$createdTestGoogleServices = $false
$emulatorProcess = $null
$nativeDir = Join-Path $OutputRoot 'TMessagesProj_App\intermediates\stripped_native_libs\afatRelease\stripAfatReleaseDebugSymbols\out\lib'

function Get-OnlineEmulators {
    $rows = & $adb devices
    foreach ($row in $rows) {
        if ($row -match '^(emulator-\d+)\s+device\b') { $Matches[1] }
    }
}

function Wait-ForDevice([string]$WantedSerial) {
    $deadline = (Get-Date).AddMinutes(6)
    while ((Get-Date) -lt $deadline) {
        if ($script:emulatorProcess -and $script:emulatorProcess.HasExited) {
            $details = Get-Content -LiteralPath (Join-Path $runDir 'emulator.stdout.log') -Tail 8 -ErrorAction SilentlyContinue
            throw "Existing AVD exited before adb was ready: $($details -join ' ')"
        }
        $online = @(Get-OnlineEmulators)
        if ($WantedSerial -and $online -contains $WantedSerial) { break }
        if (-not $WantedSerial -and $online.Count -eq 1) { $WantedSerial = $online[0]; break }
        if ($online.Count -gt 1 -and -not $WantedSerial) {
            throw 'More than one emulator is online; pass -Serial to avoid the wrong device.'
        }
        Start-Sleep -Seconds 2
    }
    if (-not $WantedSerial) { throw 'No emulator reached adb.' }
    while ((Get-Date) -lt $deadline) {
        $boot = (& $adb -s $WantedSerial shell getprop sys.boot_completed 2>$null | Out-String).Trim()
        if ($boot -eq '1') { return $WantedSerial }
        Start-Sleep -Seconds 2
    }
    throw "Android did not finish booting on $WantedSerial."
}

function Invoke-AcceptanceBuild([int]$BaseCode, [string]$Version, [string]$Label) {
    $log = Join-Path $runDir "gradle-$Label.log"
    Push-Location $repo
    try {
        & $gradle '--console=plain' '-PelitegramUpdaterAcceptance=true' `
            "-PelitegramAcceptanceNativeDir=$nativeDir" '--project-cache-dir' (Join-Path $OutputRoot 'updater-acceptance-project-cache') `
            "-PAPP_VERSION_CODE=$BaseCode" "-PAPP_VERSION_NAME=$Version" `
            ':TMessagesProj_App:assembleAfatDebug' *> $log
        $exitCode = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($exitCode -ne 0) {
        Get-Content -LiteralPath $log -Tail 45
        throw "Debug acceptance build failed ($Label, exit $exitCode): $((Get-Content -LiteralPath $log -Tail 30) -join [Environment]::NewLine)"
    }
    if (-not (Test-Path -LiteralPath $baselineApkPath -PathType Leaf)) {
        throw "Expected debug APK not found after $Label build."
    }
    $badging = (& $aapt dump badging $baselineApkPath | Select-Object -First 1) -join ''
    if ($badging -notmatch "package: name='$package'") { throw "Unexpected acceptance APK package ($Label)." }
    $expectedCode = $BaseCode * 10 + 9
    if ($badging -notmatch "versionCode='$expectedCode'") { throw "Unexpected version code ($Label)." }
    return $log
}

function Invoke-Adb([string[]]$Arguments) {
    $output = & $adb -s $script:Serial @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) { throw "adb command failed: $($Arguments -join ' ')`n$($output -join "`n")" }
    return $output
}

if (-not (Test-Path -LiteralPath $adb) -or -not (Test-Path -LiteralPath $emulator) -or
    -not (Test-Path -LiteralPath $aapt) -or -not (Test-Path -LiteralPath $apksigner) -or
    -not (Test-Path -LiteralPath $gradle)) {
    throw 'Required existing Android SDK/build tools are missing; no downloads are attempted.'
}
if (-not (Test-Path -LiteralPath $OutputRoot -PathType Container)) { throw "Build cache not found: $OutputRoot" }
if (-not (Test-Path -LiteralPath (Join-Path $nativeDir 'x86_64\libtmessages.49.so'))) {
    throw 'Existing release native libraries are required; no native rebuild is attempted.'
}
$freeC = (Get-PSDrive C).Free
if ($freeC -lt 4GB) { throw 'Preflight stopped: C: must have at least 4 GB free for the debug test artifacts.' }
$repoDrive = [IO.Path]::GetPathRoot($repo).Substring(0, 1)
if ((Get-PSDrive $repoDrive).Free -lt 64MB) {
    throw 'Preflight stopped: the source drive needs at least 64 MB free for Gradle configuration and reports.'
}

New-Item -ItemType Directory -Force -Path $runDir | Out-Null
# Stage only the application native library; dependency AARs provide their own JNI libraries.
$releaseNativeDir = $nativeDir
$nativeDir = Join-Path $runDir 'native'
foreach ($abi in @('arm64-v8a', 'armeabi-v7a', 'x86', 'x86_64')) {
    $source = Join-Path $releaseNativeDir "$abi\libtmessages.49.so"
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw "Missing release native library for $abi" }
    $target = Join-Path $nativeDir $abi
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    Copy-Item -LiteralPath $source -Destination $target
}
$env:ELITEGRAM_BUILD_OUTPUT_ROOT = $OutputRoot
$properties = Get-Content -LiteralPath (Join-Path $repo 'gradle.properties')
$baseCode = [int](($properties | Where-Object { $_ -match '^APP_VERSION_CODE=' } | Select-Object -First 1) -replace '^APP_VERSION_CODE=', '')
$baseVersion = (($properties | Where-Object { $_ -match '^APP_VERSION_NAME=' } | Select-Object -First 1) -replace '^APP_VERSION_NAME=', '')
$parts = $baseVersion.Split('.')
if ($parts.Count -ne 3) { throw 'Acceptance runner requires a three-part stable version name.' }
$candidateVersion = '{0}.{1}.{2}' -f $parts[0], $parts[1], ([int]$parts[2] + 1)
$candidateBaseCode = $baseCode + 1
$candidateCode = $candidateBaseCode * 10 + 9

$testSummary = @()
try {
    if (Test-Path -LiteralPath $testGoogleServices) {
        throw 'Refusing to overwrite an existing debug Firebase configuration.'
    }
    $dummyGoogleServices = @{
        project_info = @{ project_number = '000000000000'; project_id = 'elitegram-updater-acceptance'; storage_bucket = 'elitegram-updater-acceptance.invalid' }
        client = @(@{
            client_info = @{ mobilesdk_app_id = '1:000000000000:android:0000000000000000'; android_client_info = @{ package_name = $package } }
            api_key = @(@{ current_key = 'TEST_ONLY_NOT_A_SECRET' })
            services = @{ appinvite_service = @{ other_platform_oauth_client = @() } }
        })
        configuration_version = '1'
    } | ConvertTo-Json -Depth 8
    Set-Content -LiteralPath $testGoogleServices -Value $dummyGoogleServices -Encoding UTF8
    $createdTestGoogleServices = $true

    $online = @(Get-OnlineEmulators)
    if ($Serial) {
        if ($online -notcontains $Serial) { throw "Requested serial $Serial is not online." }
    } elseif ($online.Count -eq 1) {
        $Serial = $online[0]
    } elseif ($online.Count -gt 1) {
        throw 'More than one emulator is online; pass -Serial.'
    } else {
        $avds = & $emulator -list-avds
        if ($avds -notcontains $AvdName) { throw "Existing AVD $AvdName is unavailable; no AVD is created." }
        $acceleration = & $emulator -accel-check 2>&1
        if ($LASTEXITCODE -ne 0) { throw 'Hardware acceleration is unavailable; no emulator was started.' }
        $emulatorProcess = Start-Process -FilePath $emulator -ArgumentList @('-avd', $AvdName, '-no-snapshot-save', '-cores', '2', '-memory', '2048', '-no-audio') `
            -PassThru -RedirectStandardOutput (Join-Path $runDir 'emulator.stdout.log') `
            -RedirectStandardError (Join-Path $runDir 'emulator.stderr.log')
        $Serial = Wait-ForDevice ''
    }
    $Serial = Wait-ForDevice $Serial
    $deviceReady = $true
    $sdkApi = (Invoke-Adb @('shell', 'getprop', 'ro.build.version.sdk') | Out-String).Trim()
    if ($sdkApi -ne '33') { throw "Expected the existing Android 13/API 33 AVD, found API $sdkApi." }
    $testPath = Invoke-Adb @('shell', 'pm', 'list', 'packages', $package)
    if (($testPath -join '') -match [regex]::Escape("package:$package")) { throw 'The isolated acceptance package is already installed; refusing to overwrite it.' }

    Invoke-AcceptanceBuild $baseCode $baseVersion 'baseline' | Out-Null
    $baseline = Join-Path $runDir 'baseline.apk'
    Copy-Item -LiteralPath $baselineApkPath -Destination $baseline
    $baselineHash = (Get-FileHash -LiteralPath $baseline -Algorithm SHA256).Hash.ToLowerInvariant()
    if ((Get-PSDrive C).Free -lt 4GB) { throw 'Stopped after baseline: C: fell below the 4 GB reserve.' }

    Invoke-AcceptanceBuild $candidateBaseCode $candidateVersion 'candidate' | Out-Null
    $candidate = Join-Path $runDir 'candidate.apk'
    Copy-Item -LiteralPath $baselineApkPath -Destination $candidate
    $candidateHash = (Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash.ToLowerInvariant()

    $keytool = $null
    if ($env:JAVA_HOME) { $keytool = Join-Path $env:JAVA_HOME 'bin\keytool.exe' }
    if (-not $keytool -or -not (Test-Path -LiteralPath $keytool)) {
        $keytool = (Get-Command keytool.exe -ErrorAction SilentlyContinue).Source
    }
    if (-not $keytool -or -not (Test-Path -LiteralPath $keytool)) { throw 'keytool is unavailable for a temporary wrong-signer fixture.' }
    $tempKey = Join-Path $runDir 'wrong-signer.p12'
    $wrongSignerApk = Join-Path $runDir 'wrong-signer.apk'
    $randomBytes = New-Object byte[] 24
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($randomBytes)
    $testPassword = [Convert]::ToBase64String($randomBytes).TrimEnd('=')
    $null = & $keytool -genkeypair -alias updater-fixture -keyalg RSA -keysize 2048 -validity 2 `
        -dname 'CN=Elitegram updater acceptance temporary' -keystore $tempKey -storetype PKCS12 `
        -storepass $testPassword 2>&1
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the task-only wrong-signer fixture key.' }
    $null = & $apksigner sign --ks $tempKey --ks-key-alias updater-fixture `
        --ks-pass "pass:$testPassword" --key-pass "pass:$testPassword" --out $wrongSignerApk $candidate 2>&1
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the task-only wrong-signer APK fixture.' }
    & $apksigner verify $wrongSignerApk *> $null
    if ($LASTEXITCODE -ne 0) { throw 'The wrong-signer APK fixture is invalid.' }
    $testPassword = $null
    $randomBytes = $null

    $tmpCandidate = "/data/local/tmp/eg-updater-candidate-$($runDir.Split('\')[-1]).apk"
    $tmpWrong = "/data/local/tmp/eg-updater-wrong-$($runDir.Split('\')[-1]).apk"
    Invoke-Adb @('install', '-r', $baseline) | Out-Null
    Invoke-Adb @('push', $candidate, $tmpCandidate) | Out-Null
    Invoke-Adb @('push', $wrongSignerApk, $tmpWrong) | Out-Null
    Invoke-Adb @('shell', 'run-as', $package, 'mkdir', '-p', 'files/updater-acceptance-fixtures') | Out-Null
    Invoke-Adb @('shell', 'run-as', $package, 'cp', $tmpCandidate, 'files/updater-acceptance-fixtures/candidate.apk') | Out-Null
    Invoke-Adb @('shell', 'run-as', $package, 'cp', $tmpWrong, 'files/updater-acceptance-fixtures/wrong-signer.apk') | Out-Null
    Invoke-Adb @('shell', 'rm', $tmpCandidate) | Out-Null
    Invoke-Adb @('shell', 'rm', $tmpWrong) | Out-Null
    Invoke-Adb @('logcat', '-c') | Out-Null
    Invoke-Adb @('shell', 'am', 'start', '-n', "$package/org.telegram.messenger.UpdaterAcceptanceActivity",
        '--es', 'candidate-version', $candidateVersion, '--el', 'candidate-code', "$candidateCode")

    $resultText = ''
    $deadline = (Get-Date).AddMinutes(6)
    while ((Get-Date) -lt $deadline) {
        $resultText = (& $adb -s $Serial exec-out run-as $package cat files/updater-acceptance-result.txt 2>$null | Out-String).Trim()
        if ($resultText -match 'all updater failure/retry') { break }
        Start-Sleep -Seconds 2
    }
    if (-not $resultText) { throw 'Acceptance activity did not write its private result report.' }
    $resultCaptured = $true

    $filteredLog = Invoke-Adb @('logcat', '-d', '-v', 'brief') | Select-String -Pattern `
        'ElitegramUpdaterAcceptance|FATAL EXCEPTION|Fatal signal|SIGSEGV|SIGABRT|Scudo ERROR|JNI DETECTED ERROR|ANR in com\.skybotsdeveloper\.elitegram\.updateracceptance'
    $crashLines = @($filteredLog | Where-Object { $_.Line -match 'FATAL EXCEPTION|Fatal signal|SIGSEGV|SIGABRT|Scudo ERROR|JNI DETECTED ERROR|ANR in' })
    $process = (Invoke-Adb @('shell', 'pidof', $package) | Out-String).Trim()
    $activityTop = Invoke-Adb @('shell', 'dumpsys', 'activity', 'activities') |
        Select-String -Pattern 'mResumedActivity|topResumedActivity' | Select-Object -First 1

    $testSummary += @(
        "- Baseline test package: $package; version $baseVersion/code $($baseCode * 10 + 9); APK SHA-256 $baselineHash."
        "- Candidate fixture: version $candidateVersion/code $candidateCode; APK SHA-256 $candidateHash; wrong signer was temporary/task-only."
        "- API: $sdkApi; emulator: $Serial."
        "- Harness report:"
        ($resultText -split "`r?`n" | ForEach-Object { "  - $_" })
        "- Process alive after suite: $([bool]$process)."
        "- Crash/fatal signatures: $($(if ($crashLines.Count) { 'FOUND' } else { 'none found' }))."
        "- Foreground system activity: $($(if ($activityTop) { $activityTop.Line.Trim() } else { 'not resolved' }))."
        "- In-app installer confirmation/data-retention update: pending normal Android user approval."
        "- No production APK, signer or release metadata was changed."
    )
    $testSummary | Set-Content -LiteralPath $reportPath -Encoding UTF8

    if ($crashLines.Count -gt 0) { throw 'Acceptance runtime emitted a fatal/ANR signature; see the sanitized report.' }
    if ($resultText -match '(?m)^FAIL ') { throw 'One or more updater acceptance assertions failed.' }
    Write-Output "TEST REPORT: $reportPath"
    Write-Output "DEVICE: $Serial (API $sdkApi)"
    Write-Output 'PRODUCTION APK: unchanged'
    Write-Output 'IN-APP INSTALLER: waiting for Android user approval'
    Write-Output 'CLEANUP: temporary host APK/key fixtures are removed; test APK remains installed for the pending system approval.'
} finally {
    if ($createdTestGoogleServices -and (Test-Path -LiteralPath $testGoogleServices)) {
        Remove-Item -LiteralPath $testGoogleServices -Force
    }
    if ($deviceReady -and $resultCaptured) {
        try { Invoke-Adb @('shell', 'run-as', $package, 'rm', '-rf', 'files/updater-acceptance-fixtures') | Out-Null } catch { }
    }
    if ($runDir -and (Test-Path -LiteralPath $runDir)) {
        $rootFull = [IO.Path]::GetFullPath($runRoot).TrimEnd('\') + '\'
        $dirFull = [IO.Path]::GetFullPath($runDir)
        if ($dirFull.StartsWith($rootFull, [StringComparison]::OrdinalIgnoreCase)) {
            Remove-Item -LiteralPath $dirFull -Recurse -Force
        } else {
            throw 'Refusing to remove a path outside the task-owned updater-acceptance directory.'
        }
    }
}
