package io.github.rayraythegrape.vrcphonecamera;

import android.app.Activity;
import android.opengl.EGL14;
import android.opengl.EGLConfig;
import android.opengl.EGLContext;
import android.opengl.EGLDisplay;
import android.opengl.EGLSurface;
import android.opengl.GLES11Ext;
import android.opengl.GLES20;
import android.util.Log;
import com.google.ar.core.Camera;
import com.google.ar.core.CameraConfig;
import com.google.ar.core.CameraConfigFilter;
import com.google.ar.core.Config;
import com.google.ar.core.Pose;
import com.google.ar.core.Session;
import com.google.ar.core.TrackingState;
import java.util.EnumSet;
import java.util.List;
import java.util.function.IntSupplier;

/** Follows the phone's real movement with ARCore and sends it to the PC. */
final class ArTracker extends Thread {
    interface Listener {
        /** @param error null if it just stopped */
        void onArStopped(ArTracker who, Exception error);
    }

    private final Activity activity;
    private final PcLink link;
    private final IntSupplier rotation;
    private final Listener listener;
    private volatile boolean running = true;

    /** @param rotation the display's Surface.ROTATION_ value */
    ArTracker(Activity activity, PcLink link, IntSupplier rotation, Listener listener) {
        super("ar");
        this.activity = activity;
        this.link = link;
        this.rotation = rotation;
        this.listener = listener;
    }

    void finish() {
        running = false;
        try {
            join(2000);  // the camera must be free before the app goes to the background
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    @Override
    public void run() {
        Exception error = null;
        Session session = null;
        try {
            makeOpenGl();
            session = new Session(activity);
            preferFastCamera(session);
            Config config = new Config(session);
            config.setPlaneFindingMode(Config.PlaneFindingMode.DISABLED);
            config.setLightEstimationMode(Config.LightEstimationMode.DISABLED);
            session.configure(config);
            session.setCameraTextureName(cameraTexture());
            session.resume();
            link.hello();
            follow(session);
        } catch (Exception e) {
            Log.w("VRCPhoneCamera", "ARCore stopped", e);
            error = e;
        } finally {
            if (session != null) session.close();
            EGL14.eglReleaseThread();
        }
        listener.onArStopped(this, error);
    }

    private void follow(Session session) throws Exception {
        int turned = -1;
        while (running) {
            int now = rotation.getAsInt();
            if (now != turned) session.setDisplayGeometry(turned = now, 1000, 1000);
            Camera camera = session.update().getCamera();  // waits for the next camera picture
            if (camera.getTrackingState() != TrackingState.TRACKING) continue;
            Pose p = camera.getDisplayOrientedPose();  // like ARKit: Y up, looking along -Z
            link.pose(p.tx(), p.ty(), p.tz(), p.qx(), p.qy(), p.qz(), p.qw());
        }
    }

    /** 60 pictures a second where the phone can do it: smoother and quicker to react. */
    private static void preferFastCamera(Session session) {
        List<CameraConfig> fast = session.getSupportedCameraConfigs(
                new CameraConfigFilter(session).setTargetFps(EnumSet.of(CameraConfig.TargetFps.TARGET_FPS_60)));
        if (!fast.isEmpty()) session.setCameraConfig(fast.get(0));
    }

    private static int cameraTexture() {
        int[] id = new int[1];
        GLES20.glGenTextures(1, id, 0);
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, id[0]);
        return id[0];
    }

    /** ARCore needs OpenGL to put its pictures in, even though we never show them. */
    private static void makeOpenGl() {
        EGLDisplay display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
        int[] version = new int[2];
        EGL14.eglInitialize(display, version, 0, version, 1);
        EGLConfig[] configs = new EGLConfig[1];
        int[] found = new int[1];
        EGL14.eglChooseConfig(display, new int[] {EGL14.EGL_RENDERABLE_TYPE, EGL14.EGL_OPENGL_ES2_BIT,
                EGL14.EGL_SURFACE_TYPE, EGL14.EGL_PBUFFER_BIT, EGL14.EGL_NONE}, 0, configs, 0, 1, found, 0);
        EGLContext context = EGL14.eglCreateContext(display, configs[0], EGL14.EGL_NO_CONTEXT,
                new int[] {EGL14.EGL_CONTEXT_CLIENT_VERSION, 2, EGL14.EGL_NONE}, 0);
        EGLSurface surface = EGL14.eglCreatePbufferSurface(display, configs[0],
                new int[] {EGL14.EGL_WIDTH, 1, EGL14.EGL_HEIGHT, 1, EGL14.EGL_NONE}, 0);
        if (!EGL14.eglMakeCurrent(display, surface, surface, context)) throw new IllegalStateException("No OpenGL");
    }
}
