package it.infinityspacebari.quest;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.net.URI;
import java.util.regex.Pattern;

public final class SetupActivity extends Activity {
    private static final Pattern ID = Pattern.compile("[a-zA-Z0-9._-]{1,60}");
    private static final Pattern KEY = Pattern.compile("[a-zA-Z0-9_-]{43}");
    private EditText address;
    private EditText deviceId;
    private EditText key;
    private TextView status;
    private SharedPreferences settings;
    private final SharedPreferences.OnSharedPreferenceChangeListener listener =
            new SharedPreferences.OnSharedPreferenceChangeListener() {
        @Override public void onSharedPreferenceChanged(SharedPreferences prefs, String name) {
            if ("status".equals(name)) showStatus();
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        settings = getSharedPreferences("quest", MODE_PRIVATE);
        ScrollView scroll = new ScrollView(this);
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        int padding = (int) (22 * getResources().getDisplayMetrics().density);
        form.setPadding(padding, padding, padding, padding);
        scroll.addView(form);
        setContentView(scroll);

        TextView title = new TextView(this);
        title.setText("Infinity Space Bari");
        title.setTextSize(25);
        form.addView(title);
        TextView description = new TextView(this);
        description.setText("Invia batteria e stato di avvio alla dashboard.");
        form.addView(description);

        address = field(form, "Indirizzo del PC", "http://192.168.1.50:8765",
                        "url", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        deviceId = field(form, "ID visore", "VR-01", "id",
                         InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        key = field(form, "Chiave del visore", "Copia la chiave dal terminale", "key",
                    InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);

        Button start = new Button(this);
        start.setText("Salva e avvia l’invio");
        start.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View view) {
                saveAndStart();
            }
        });
        form.addView(start);
        Button stop = new Button(this);
        stop.setText("Ferma l’invio");
        stop.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View view) {
                settings.edit().putBoolean("active", false).putString("status", "Invio fermato.").apply();
                stopService(new Intent(SetupActivity.this, BatteryService.class));
            }
        });
        form.addView(stop);
        status = new TextView(this);
        form.addView(status);
    }

    private EditText field(LinearLayout form, String label, String hint, String pref, int inputType) {
        TextView caption = new TextView(this);
        caption.setText(label);
        EditText text = new EditText(this);
        text.setId(android.view.View.generateViewId());
        caption.setLabelFor(text.getId());
        text.setHint(hint);
        text.setSingleLine(true);
        text.setInputType(inputType);
        text.setText(settings.getString(pref, ""));
        form.addView(caption);
        form.addView(text, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        return text;
    }

    private void saveAndStart() {
        String url = address.getText().toString().trim();
        String id = deviceId.getText().toString().trim();
        String credential = key.getText().toString().trim();
        if (!isReceiver(url)) {
            address.setError("Inserisci l’indirizzo IPv4 locale mostrato da Python.");
            return;
        }
        if (!ID.matcher(id).matches()) {
            deviceId.setError("Controlla l’ID riportato nel terminale.");
            return;
        }
        if (!KEY.matcher(credential).matches()) {
            key.setError("Copia tutta la chiave riportata nel terminale.");
            return;
        }
        settings.edit().putString("url", url).putString("id", id).putString("key", credential)
                .putBoolean("active", true).putString("status", "Avvio dell’invio…").apply();
        BatteryService.launch(this, "manuale");
    }

    private static boolean isReceiver(String value) {
        try {
            URI url = URI.create(value);
            String host = url.getHost();
            if (!"http".equals(url.getScheme()) || url.getPort() != 8765 || host == null
                    || url.getUserInfo() != null || url.getQuery() != null || url.getFragment() != null
                    || (!url.getPath().isEmpty() && !"/".equals(url.getPath()))) return false;
            String[] octets = host.split("\\.");
            if (octets.length != 4) return false;
            for (String part : octets) {
                if (!part.matches("[0-9]{1,3}") || Integer.parseInt(part) > 255) return false;
            }
            int first = Integer.parseInt(octets[0]);
            int second = Integer.parseInt(octets[1]);
            return first == 10 || (first == 192 && second == 168)
                    || (first == 172 && second >= 16 && second <= 31);
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    @Override protected void onStart() {
        super.onStart();
        settings.registerOnSharedPreferenceChangeListener(listener);
        showStatus();
    }

    @Override protected void onStop() {
        settings.unregisterOnSharedPreferenceChangeListener(listener);
        super.onStop();
    }

    private void showStatus() {
        status.setText(settings.getString("status", "Inserisci i dati mostrati dal server Python."));
    }
}
