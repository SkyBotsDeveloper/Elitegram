package org.telegram.ui;

import static org.telegram.messenger.AndroidUtilities.dp;
import static org.telegram.messenger.LocaleController.getString;

import android.content.Context;
import android.text.TextUtils;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.telegram.messenger.ElitegramUpdateChecker;
import org.telegram.messenger.ElitegramUpdateDownload;
import org.telegram.messenger.LocaleController;
import org.telegram.messenger.R;
import org.telegram.ui.ActionBar.Theme;

final class ElitegramUpdateBanner extends LinearLayout {
    private final TextView status;
    private final Button secondary;
    private final Button primary;

    ElitegramUpdateBanner(Context context) {
        super(context);
        setOrientation(HORIZONTAL);
        setGravity(Gravity.CENTER_VERTICAL);
        status = new TextView(context);
        status.setTextSize(13);
        status.setPaddingRelative(dp(12), 0, dp(4), 0);
        status.setMaxLines(2);
        status.setEllipsize(TextUtils.TruncateAt.END);
        addView(status, new LayoutParams(0, LayoutParams.WRAP_CONTENT, 1));
        secondary = addAction(context);
        primary = addAction(context);
        setVisibility(GONE);
    }

    private Button addAction(Context context) {
        Button button = new Button(context, null, android.R.attr.borderlessButtonStyle);
        button.setAllCaps(false);
        button.setTextSize(13);
        button.setMinimumWidth(dp(48));
        button.setMinWidth(dp(48));
        button.setPaddingRelative(dp(8), 0, dp(8), 0);
        addView(button, new LayoutParams(LayoutParams.WRAP_CONTENT, dp(48)));
        return button;
    }

    void refresh(LaunchActivity activity) {
        if (activity == null || !activity.canShowElitegramUpdate()) {
            setVisibility(GONE);
            return;
        }
        ElitegramUpdateChecker.Release release = ElitegramUpdateChecker.getPromptableRelease(getContext());
        ElitegramUpdateDownload.Transfer job = ElitegramUpdateDownload.current();
        if (job != null && job.running) release = job.release;
        if (release == null) {
            setVisibility(GONE);
            return;
        }
        final ElitegramUpdateChecker.Release shown = release;
        if (job != null && job.release.versionCode != release.versionCode) job = null;
        boolean running = job != null && job.running;
        boolean ready = job != null && job.isReady();
        renderState(shown, job);
        secondary.setOnClickListener(v -> {
            if (running) ElitegramUpdateDownload.cancel();
            else {
                ElitegramUpdateChecker.rememberPrompt(getContext(), shown);
                refresh(activity);
            }
        });
        primary.setOnClickListener(v -> {
            if (!activity.canShowElitegramUpdate()) return;
            if (ready) ElitegramUpdateDownload.install(activity);
            else ElitegramUpdateDownload.start(getContext(), shown);
        });
    }

    // Shared by the real Chats banner and the debug-only acceptance harness.
    void renderState(ElitegramUpdateChecker.Release shown, ElitegramUpdateDownload.Transfer job) {
        boolean running = job != null && job.running;
        boolean ready = job != null && job.isReady();
        int color = Theme.getColor(Theme.key_featuredStickers_buttonText);
        status.setTextColor(color);
        secondary.setTextColor(color);
        primary.setTextColor(color);
        String title = LocaleController.formatString(R.string.ElitegramUpdateVersion, shown.versionName);
        if (running) {
            status.setText(title + "\n" + (job.progress < 0 ? getString(R.string.ElitegramUpdateDownloading)
                    : LocaleController.formatString(R.string.ElitegramUpdatePercent, job.progress)));
        } else {
            status.setText(job != null && job.error != 0 ? title + "\n" + getString(job.error) : title);
        }
        secondary.setText(running ? R.string.ElitegramUpdateCancel : R.string.ElitegramUpdateLater);
        primary.setVisibility(running ? GONE : VISIBLE);
        primary.setText(ready ? R.string.ElitegramUpdateInstall
                : job != null && job.error != 0 ? R.string.ElitegramUpdateRetry : R.string.ElitegramUpdateNow);
        setVisibility(VISIBLE);
    }
}
