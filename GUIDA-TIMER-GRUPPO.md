# Infinity Space Bari
## Timer di gruppo per l’Arena VR

Il timer di gruppo si applica ai visori che risultano **In uso** quando premi **Avvia timer**. I visori aggiunti dopo l’avvio mantengono il proprio timer. La scadenza è gestita dal server Python, quindi puoi chiudere la scheda del browser. Lascia Python in esecuzione per tutta la durata del turno. Se spegni il server, il timer di gruppo termina con il processo e va impostato di nuovo.

## Usa il timer

1. Ferma il vecchio server con **Ctrl+C**. Estrai questo aggiornamento nella cartella `dashboard` che usi già e riavvia Python con la modalità abituale. Per l’app Quest rimane valido `python server-vr.py --quest-bind IP_DEL_PC`.
2. Avvia un turno sulle schede dei visori che giocheranno insieme.
3. Premi **Imposta timer**, scegli i minuti e, se presente, il gioco da chiudere. Seleziona **Segnala tempo scaduto** per usare solo il timer.
4. Alla scadenza, i visori restano **In uso** finché l’operatore conferma la restituzione. Se un visore viene restituito prima, **Termina turno** lo rimuove anche dal timer di gruppo.

### Prova in demo

Avvia `python server-vr.py --demo --port 8001`. Apri [la demo](http://127.0.0.1:8001/dashboard-vr.html), avvia un turno sulle due schede disponibili e imposta il timer di gruppo su un minuto. Prova a ricaricare la pagina durante il turno. Alla scadenza, la demo mostrerà **Tempo scaduto**.

## Abilita la chiusura del gioco

Il monitoraggio tramite l’app Quest legge la batteria. Per chiudere un gioco di terzi il server usa una connessione ADB autorizzata già attiva sul Quest. La chiusura si applica solo al pacchetto Android scelto e ai visori in uso associati nel file. Una sessione ADB via Wi-Fi persa al riavvio del Quest va ripristinata prima del turno. Su un Quest non raggiungibile alla scadenza la dashboard segnala il mancato collegamento.

1. Copia `giochi-turno-esempio.json` in `giochi-turno.json`. In `giochi`, sostituisci il nome e il pacchetto di esempio con quelli del titolo reale. Puoi consultare l’elenco dei pacchetti installati con `adb -s IDENTIFICATIVO shell pm list packages -3` mentre ADB è collegato. Prima della prova, conferma quale pacchetto corrisponde al gioco.
2. In `visori`, associa ogni ID della dashboard al **seriale hardware** del Quest. Puoi leggerlo con `adb -s IDENTIFICATIVO shell getprop ro.serialno`. Usa l’identificativo che compare in `adb devices -l` per indirizzare i comandi e il risultato di `getprop` nel file JSON.
3. Avvia il server indicando il file. Se stai usando l’app Quest per la batteria, il comando diventa:

   ```powershell
   python server-vr.py --quest-bind IP_DEL_PC --giochi-turno giochi-turno.json
   ```

   Se ADB si trova in una cartella separata dal PATH, aggiungi il parametro `--adb` che usi già.
4. Prova su **un solo visore** con una sessione di test da un minuto. Scegli **Chiudi** seguito dal nome del gioco. Al termine verifica il risultato sulla scheda e controlla nel visore che il gioco sia stato chiuso. La voce **Chiusura inviata** indica che ADB ha accettato il comando. La chiusura forzata può interrompere una partita prima che il gioco salvi.

Riferimento: [comandi di Activity Manager via ADB](https://developer.android.com/tools/adb#am).
