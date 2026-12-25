package io.github.rayraythegrape.vrcphonecamera;

import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import java.util.function.IntSupplier;

/** For phones without ARCore: the camera turns with the phone, but doesn't move with it. */
final class Tilt implements SensorEventListener {
    private static final float HALF = (float) Math.sqrt(0.5);
    private final SensorManager sensors;
    private final Sensor sensor;
    private final IntSupplier screenTurn;
    private PcLink link;

    /** @param screenTurn how far the screen is turned from upright, in degrees */
    Tilt(SensorManager sensors, IntSupplier screenTurn) {
        this.sensors = sensors;
        this.screenTurn = screenTurn;
        sensor = sensors.getDefaultSensor(Sensor.TYPE_GAME_ROTATION_VECTOR);
    }

    boolean start(PcLink to) {
        link = to;
        return sensor != null && sensors.registerListener(this, sensor, 16_000);
    }

    void stop() {
        sensors.unregisterListener(this);
    }

    @Override
    public void onSensorChanged(SensorEvent e) {
        float[] wxyz = new float[4];
        SensorManager.getQuaternionFromVector(wxyz, e.values);
        float[] q = cameraRotation(new float[] {wxyz[1], wxyz[2], wxyz[3], wxyz[0]}, screenTurn.getAsInt());
        link.pose(0, 0, 0, q[0], q[1], q[2], q[3]);
    }

    /** From Android's axes (Z up) to ours: Y up, looking along -Z, and upright on the screen. x, y, z, w. */
    static float[] cameraRotation(float[] phone, int screenTurn) {
        double half = Math.toRadians(-screenTurn) / 2;
        return times(times(new float[] {-HALF, 0, 0, HALF}, phone), new float[] {0, 0, (float) Math.sin(half), (float) Math.cos(half)});
    }

    static float[] times(float[] a, float[] b) {
        return new float[] {
            a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
            a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
            a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
            a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]};
    }

    @Override
    public void onAccuracyChanged(Sensor s, int accuracy) {}
}
