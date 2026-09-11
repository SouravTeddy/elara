package com.uncoverroadsapp.elara;

import android.os.Bundle;
import android.webkit.WebView;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    // Gated on BuildConfig.DEBUG so this only ever turns on for a locally
    // built debug install (e.g. from Android Studio), never in the signed
    // release build Play Store distributes — chrome://inspect showed no
    // WebView target at all for the installed app because release builds
    // disable remote inspection by default, and (found while chasing the
    // "no pins on phone" report) the WebView doesn't even forward
    // console.log/errors to logcat without this either.
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG);
        super.onCreate(savedInstanceState);
    }
}
