package io.github.rayraythegrape.vrcphonecamera;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.hardware.SensorManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import com.google.ar.core.ArCoreApk;
import com.google.ar.core.exceptions.UnavailableException;
import org.json.JSONObject;

/**
 * Finds the PC, then shows its web page (pc-helper/vrc_phone_camera/web), which has all
 * the controls and the video. What a browser can't do happens here: following the
 * phone's real movement, the volume buttons, and saving photos to the gallery.
 */
public class MainActivity extends Activity implements ArTracker.Listener {
    static final int WEB_PORT = 8889, POSE_PORT = 9100;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private SharedPreferences prefs;
    private PcFinder finder;
    private Tilt tilt;
    private View connectView;
    private TextView status;
    private EditText address;
    private WebView web;

    private String host;              // the PC whose page is showing, or null
    private int posePort;
    private PcLink link;              // exists once the page has told us its id
    private ArTracker ar;
    private boolean searching, tilting, follow = true, shown, askedCamera, askedInstall;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs = getPreferences(MODE_PRIVATE);
        finder = new PcFinder(this, (pc, webPort, port) -> ui.post(() -> {
            if (host == null && searching && shown) open(pc, webPort, port);
        }));
        tilt = new Tilt(getSystemService(SensorManager.class), () -> 90 * displayRotation());
        FrameLayout root = new FrameLayout(this);
        root.addView(web = makeWeb());
        root.addView(connectView = makeConnectView());
        setContentView(root);
        disconnect(getString(R.string.searching), true);
    }

    // ---------- finding the PC ----------
    private View makeConnectView() {
        int pad = dp(24);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(pad, pad, pad, pad);
        status = text(22, Color.WHITE);
        box.addView(status);
        TextView how = text(16, 0xCCFFFFFF);
        how.setText(R.string.how);
        box.addView(how);
        address = new EditText(this);
        address.setHint(R.string.address);
        address.setText(prefs.getString("pc", ""));
        address.setSingleLine();
        address.setGravity(Gravity.CENTER);
        address.setTextColor(Color.WHITE);
        address.setHintTextColor(0x99FFFFFF);
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        box.addView(address, new LinearLayout.LayoutParams(dp(300), LinearLayout.LayoutParams.WRAP_CONTENT));
        Button go = new Button(this);
        go.setText(R.string.connect);
        go.setOnClickListener(v -> connectTo(address.getText().toString()));
        box.addView(go);
        TextView notice = text(12, 0x99FFFFFF);
        notice.setText(R.string.ar_notice);
        box.addView(notice);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(0xFF0F0D2E);
        scroll.addView(box);
        return scroll;
    }

    private TextView text(int size, int color) {
        TextView t = new TextView(this);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setGravity(Gravity.CENTER);
        t.setPadding(0, dp(8), 0, dp(8));
        return t;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    /** Back to the first screen. Pressing Back there means another PC, so don't pick the same one again. */
    private void disconnect(String message, boolean search) {
        host = null;
        searching = search;
        stopFollowing();
        if (link != null) link.close();
        link = null;
        web.setVisibility(View.GONE);
        web.loadUrl("about:blank");
        connectView.setVisibility(View.VISIBLE);
        status.setText(message);
        ui.removeCallbacks(notFound);
        if (!search) return;
        ui.postDelayed(notFound, 8000);
        ui.postDelayed(this::find, 1500);
    }

    private void find() {
        if (host == null && searching && shown) finder.start();
    }

    private final Runnable notFound = () -> {
        if (host == null && searching) status.setText(R.string.not_found);
    };

    /** An address typed in: 192.168.1.20, with or without http:// and a port. */
    private void connectTo(String typed) {
        if (typed.trim().isEmpty()) {
            disconnect(getString(R.string.searching), true);
            return;
        }
        Uri uri = Uri.parse("http://" + typed.trim().replaceFirst("^https?://", ""));
        if (uri.getHost() == null || uri.getHost().isEmpty()) return;
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(address.getWindowToken(), 0);
        prefs.edit().putString("pc", typed.trim()).apply();
        open(uri.getHost(), uri.getPort() > 0 ? uri.getPort() : WEB_PORT, POSE_PORT);
    }

    private void open(String pc, int webPort, int port) {
        finder.stop();
        host = pc;
        posePort = port;
        web.setVisibility(View.VISIBLE);
        connectView.setVisibility(View.GONE);
        web.loadUrl("http://" + pc + ":" + webPort + "/");
        hideBars();
    }

    // ---------- the PC's page ----------
    @SuppressLint("SetJavaScriptEnabled")
    private WebView makeWeb() {
        WebView v = new WebView(this);
        v.setBackgroundColor(Color.BLACK);
        WebSettings s = v.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setTextZoom(100);
        v.addJavascriptInterface(new Page(), "VRCNative");
        v.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (request.getUrl().getHost() != null && request.getUrl().getHost().equals(host)) return false;
                try {  // other sites open in the browser, never in here
                    startActivity(new Intent(Intent.ACTION_VIEW, request.getUrl()));
                } catch (RuntimeException e) { /* no browser */ }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame() && host != null) disconnect(getString(R.string.lost, host), true);
            }
        });
        return v;
    }

    /** What the page can ask of us (window.VRCNative in app.js). Called on another thread. */
    private final class Page {
        @JavascriptInterface
        public void page(String id) {
            ui.post(() -> {
                if (host == null || !id.matches("\\w{1,40}")) return;
                stopFollowing();
                if (link != null) link.close();
                link = new PcLink(host, posePort, id);
                startFollowing();
            });
        }

        @JavascriptInterface
        public void follow(boolean on) {
            ui.post(() -> {
                follow = on;
                askedCamera = askedInstall = false;  // the user wants it, so ask again if needed
                if (on) startFollowing(); else stopFollowing();
            });
        }

        @JavascriptInterface
        public void save(String url) {
            ui.post(() -> savePhoto(Uri.parse(url)));
        }
    }

    private void savePhoto(Uri url) {
        if (host == null || !host.equals(url.getHost()) || url.getLastPathSegment() == null) return;
        String name = url.getLastPathSegment().replaceAll("[^\\w.-]", "_");
        getSystemService(DownloadManager.class).enqueue(new DownloadManager.Request(url)
                .setTitle(name)
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_PICTURES, "VRC Phone Camera/" + name));
    }

    /** Calls window.fromApp in app.js. */
    private void tellPage(String key, Object value) {
        try {
            web.evaluateJavascript("window.fromApp && fromApp(" + new JSONObject().put(key, value) + ")", null);
        } catch (org.json.JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    // ---------- following the phone ----------
    /** ARCore if the phone has it, else tilting. Can be called at any time, and again after each question. */
    private void startFollowing() {
        if (!follow || !shown || link == null || ar != null) return;
        ArCoreApk.Availability arCore = ArCoreApk.getInstance().checkAvailability(this);
        if (arCore.isTransient()) {  // still finding out
            ui.postDelayed(this::startFollowing, 200);
            return;
        }
        if (!arCore.isSupported()) {
            startTilt("This phone doesn't have ARCore, so the camera turns with it. Use the stick to move");
            return;
        }
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            if (askedCamera) startTilt(getString(R.string.why_camera));
            else {
                askedCamera = true;
                requestPermissions(new String[] {Manifest.permission.CAMERA}, 1);
            }
            return;
        }
        try {
            if (ArCoreApk.getInstance().requestInstall(this, !askedInstall) == ArCoreApk.InstallStatus.INSTALL_REQUESTED) {
                askedInstall = true;  // Google Play opens; onResume brings us back here
                return;
            }
        } catch (UnavailableException e) {
            startTilt("Install Google Play Services for AR to let the camera follow your steps");
            return;
        }
        stopTilt();
        ar = new ArTracker(this, link, this::displayRotation, this);
        ar.start();
        tellPage("tracking", "ar");
    }

    private void startTilt(String why) {
        if (tilting) return;
        link.hello();
        tilting = tilt.start(link);
        tellPage("tracking", tilting ? "tilt" : "");
        tellPage("note", why);
    }

    private void stopTilt() {
        if (tilting) tilt.stop();
        tilting = false;
    }

    private void stopFollowing() {
        stopTilt();
        ArTracker old = ar;
        ar = null;
        if (old != null) old.finish();
        tellPage("tracking", "");
    }

    @Override
    public void onArStopped(ArTracker who, Exception error) {
        ui.post(() -> {
            if (who != ar) return;  // we stopped it ourselves
            ar = null;
            if (link != null && shown) startTilt("ARCore couldn't start, so the camera only turns with the phone");
        });
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        startFollowing();
    }

    @SuppressWarnings("deprecation")  // the replacement needs Android 11
    private int displayRotation() {
        return getWindowManager().getDefaultDisplay().getRotation();
    }

    // ---------- the phone itself ----------
    @Override
    protected void onResume() {
        super.onResume();
        shown = true;
        web.onResume();
        if (host == null) find(); else startFollowing();
    }

    @Override
    protected void onPause() {
        stopFollowing();  // the camera is for the app you're looking at
        shown = false;
        finder.stop();
        web.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        ui.removeCallbacksAndMessages(null);
        if (link != null) link.close();
        web.destroy();
        super.onDestroy();
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent e) {
        boolean volume = e.getKeyCode() == KeyEvent.KEYCODE_VOLUME_UP || e.getKeyCode() == KeyEvent.KEYCODE_VOLUME_DOWN;
        if (!volume || host == null) return super.dispatchKeyEvent(e);
        if (e.getAction() == KeyEvent.ACTION_DOWN && e.getRepeatCount() == 0) tellPage("shutter", true);
        return true;
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (host != null) disconnect(getString(R.string.other), false); else super.onBackPressed();
    }

    @Override
    public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (focus && host != null) hideBars();
    }

    @SuppressWarnings("deprecation")  // the replacement needs Android 11
    private void hideBars() {
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
    }
}
