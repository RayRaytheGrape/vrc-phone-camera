package io.github.rayraythegrape.vrcphonecamera;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.robolectric.Shadows.shadowOf;

import android.os.Looper;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;
import android.widget.Button;
import android.widget.EditText;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Locale;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class AppTest {
    private static <T extends View> T find(View root, Class<T> type) {
        if (type.isInstance(root)) return type.cast(root);
        if (root instanceof ViewGroup) {
            for (int i = 0; i < ((ViewGroup) root).getChildCount(); i++) {
                T hit = find(((ViewGroup) root).getChildAt(i), type);
                if (hit != null) return hit;
            }
        }
        return null;
    }

    @Test
    public void typedAddressOpensThePcsPage() throws Exception {
        // A phone without Google Play's part of ARCore: the app must fall back to tilting.
        shadowOf(RuntimeEnvironment.getApplication())
                .declareActionUnbindable("com.google.android.play.core.install.BIND_INSTALL_SERVICE");
        ActivityController<MainActivity> app = Robolectric.buildActivity(MainActivity.class).setup();
        View root = app.get().getWindow().getDecorView();
        WebView web = find(root, WebView.class);
        assertEquals(View.GONE, web.getVisibility());

        find(root, EditText.class).setText(" 192.168.1.20 ");
        find(root, Button.class).performClick();
        assertEquals("http://192.168.1.20:8889/", shadowOf(web).getLastLoadedUrl());
        assertEquals(View.VISIBLE, web.getVisibility());

        Object page = shadowOf(web).getJavascriptInterface("VRCNative");
        assertNotNull(page);
        java.lang.reflect.Method hello = page.getClass().getMethod("page", String.class);
        hello.setAccessible(true);
        hello.invoke(page, "abc123");
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(3));
        app.get().dispatchKeyEvent(new KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_VOLUME_UP));
        assertEquals("window.fromApp && fromApp({\"shutter\":true})", shadowOf(web).getLastEvaluatedJavascript());

        app.pause().resume();
        app.get().onBackPressed();
        assertEquals(View.GONE, web.getVisibility());
        app.pause().stop().destroy();
    }

    @Test
    public void posesReachThePc() throws Exception {
        Locale.setDefault(Locale.GERMANY);  // writes 1,5 where JSON needs 1.5
        try (DatagramSocket pc = new DatagramSocket()) {
            pc.setSoTimeout(5000);
            PcLink link = new PcLink("127.0.0.1", pc.getLocalPort(), "abc");
            link.pose(1.5f, 2, -3, 0, 0, 0, 1);
            DatagramPacket packet = new DatagramPacket(new byte[500], 500);
            pc.receive(packet);
            JSONObject m = new JSONObject(new String(packet.getData(), 0, packet.getLength(), StandardCharsets.UTF_8));
            assertEquals("pose", m.getString("t"));
            assertEquals("abc", m.getString("id"));
            assertEquals(1.5, m.getJSONArray("p").getDouble(0), 1e-6);
            assertEquals(4, m.getJSONArray("q").length());
            link.close();
        }
    }

    @Test
    public void tiltIsLevelWhenThePhoneIsHeldUp() {
        float h = (float) Math.sqrt(0.5);
        // Held upright: turned 90 degrees about X from lying flat.
        assertArrayEquals(new float[] {0, 0, 0, 1}, Tilt.cameraRotation(new float[] {h, 0, 0, h}, 0), 1e-5f);
        // The same, then turned on its left side, with the screen turned to match.
        float[] onItsSide = Tilt.times(new float[] {h, 0, 0, h}, new float[] {0, 0, h, h});
        assertArrayEquals(new float[] {0, 0, 0, 1}, Tilt.cameraRotation(onItsSide, 90), 1e-5f);
    }
}
