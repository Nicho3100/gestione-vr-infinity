package it.infinityspacebari.quest;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;

public final class BootReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) return;
        SharedPreferences settings = context.getSharedPreferences("quest", Context.MODE_PRIVATE);
        if (!settings.getBoolean("active", false)) return;
        settings.edit().putString("status", "Riavvio rilevato. Avvio del servizio…").apply();
        BatteryService.launch(context, "boot");
    }
}
