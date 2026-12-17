package it.infinityspacebari.quest;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.BatteryManager;
import android.os.IBinder;
import android.os.SystemClock;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.json.JSONObject;

public final class BatteryService extends Service {
    private static final String CHANNEL = "visore";
    private SharedPreferences settings;
    private ScheduledExecutorService worker;
    private volatile String origin = "ripristino";

    static void launch(Context context, String origin) {
        Intent intent = new Intent(context, BatteryService.class).putExtra("origin", origin);
        try {
            context.startForegroundService(intent);
        } catch (IllegalStateException | SecurityException ex) {
            context.getSharedPreferences("quest", MODE_PRIVATE).edit().putString(
                "status", "Horizon OS ha bloccato l’avvio del servizio (" + origin + ").").apply();
        }
    }

    @Override public void onCreate() {
        super.onCreate();
        settings = getSharedPreferences("quest", MODE_PRIVATE);
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        NotificationManager notifications = getSystemService(NotificationManager.class);
        notifications.createNotificationChannel(new NotificationChannel(
            CHANNEL, "Telemetria del visore", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0,
            new Intent(this, SetupActivity.class), PendingIntent.FLAG_IMMUTABLE);
        try {
            startForeground(1, new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_notify_sync)
                .setContentTitle("Infinity Space Bari")
                .setContentText("Invio batteria alla dashboard")
                .setContentIntent(open).setOngoing(true).build());
        } catch (IllegalStateException | SecurityException ex) {
            update("Horizon OS ha bloccato l’avvio del servizio in primo piano.");
            stopSelf();
            return START_NOT_STICKY;
        }

        if (!settings.getBoolean("active", false)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        origin = intent == null ? "ripristino" : intent.getStringExtra("origin");
        if (worker == null) {
            worker = Executors.newSingleThreadScheduledExecutor();
            worker.scheduleWithFixedDelay(new Runnable() {
                @Override public void run() {
                    sendBattery();
                }
            }, 0, 20, TimeUnit.SECONDS);
        }
        return START_STICKY;
    }

    private void sendBattery() {
        if (!settings.getBoolean("active", false)) return;
        HttpURLConnection connection = null;
        try {
            int battery = getSystemService(BatteryManager.class)
                .getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
            if (battery < 0 || battery > 100) {
                update("Percentuale della batteria non disponibile.");
                return;
            }
            String startedBy = origin;
            JSONObject payload = new JSONObject()
                .put("id", settings.getString("id", ""))
                .put("batteria", battery)
                .put("avvio", startedBy)
                .put("uptime_secondi", SystemClock.elapsedRealtime() / 1000)
                .put("timestamp", System.currentTimeMillis() / 1000);
            byte[] body = payload.toString().getBytes(StandardCharsets.UTF_8);
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(settings.getString("key", "").getBytes(StandardCharsets.US_ASCII),
                "HmacSHA256"));

            String url = settings.getString("url", "");
            if (url.endsWith("/")) url = url.substring(0, url.length() - 1);
            connection = (HttpURLConnection) new URL(url + "/quest/batteria").openConnection();
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(5000);
            connection.setRequestMethod("POST");
            connection.setRequestProperty("Content-Type", "application/json");
            connection.setRequestProperty("X-Quest-Signature", hex(mac.doFinal(body)));
            connection.setFixedLengthStreamingMode(body.length);
            connection.setDoOutput(true);
            try (OutputStream output = connection.getOutputStream()) {
                output.write(body);
            }

            int status = connection.getResponseCode();
            if (status == 204) {
                update("Batteria inviata: " + battery + "% · Avvio: " + startedBy);
            } else if (status == 401) {
                update("Accesso rifiutato. Controlla l’ID e la chiave.");
            } else if (status == 422) {
                update("Controlla che l’ora del PC e del Quest siano corrette.");
            } else {
                update("Il server ha risposto con il codice " + status + ". Riprovo.");
            }
        } catch (Exception ex) {
            update("Server non raggiungibile. Controlla il Wi-Fi e l’indirizzo. Riprovo.");
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private void update(String message) {
        if (settings.getBoolean("active", false)) settings.edit().putString("status", message).apply();
    }

    private static String hex(byte[] bytes) {
        StringBuilder text = new StringBuilder(bytes.length * 2);
        for (byte value : bytes) {
            text.append(Character.forDigit((value & 0xff) >>> 4, 16));
            text.append(Character.forDigit(value & 15, 16));
        }
        return text.toString();
    }

    @Override public void onDestroy() {
        if (worker != null) worker.shutdownNow();
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) {
        return null;
    }
}
