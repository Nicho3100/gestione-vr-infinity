# Infinity Space Bari
## Prova di avvio automatico dopo un riavvio del Quest

Sul PC Windows resta il server Python. Sul Quest gira l'app **Infinity Space Bari**. L'app invia la percentuale di batteria al PC sulla porta **8765**. La pagina della dashboard e il suo accesso con password restano sul PC, all'indirizzo **127.0.0.1:8000**.

La prova si fa a banco, con un solo visore e PC e Quest sulla stessa rete privata del laboratorio. Una connessione Internet non è richiesta per scambiare i dati nella rete locale.

## 1. Configura il PC

1. Estrai lo ZIP. Se la vecchia dashboard è in esecuzione, fermala con **Ctrl+C**. Per mantenere la password precedente, copia `accesso-dashboard.json` nella nuova cartella **dashboard**.
2. Apri PowerShell nella cartella **dashboard** ed esegui:

   ```powershell
   python server-vr.py --registra-quest VR-01 --modello "Quest 3"
   ```

   Per un Quest 2, usa `"Quest 2"`. Copia l'ID e la chiave che compaiono nel terminale. Il file `visori-app-quest.json` conserva la chiave per gli avvii successivi. Tienilo nella cartella privata del PC. Se vuoi riusare i turni di una vecchia scheda, registra l'ID già mostrato lì al posto di `VR-01`.
3. Digita `ipconfig` e leggi l'**indirizzo IPv4** dell'adattatore Wi-Fi o Ethernet che collega il PC alla rete dei visori. Avvia il server sostituendo l'indirizzo dell'esempio con quello del PC:

   ```powershell
   python server-vr.py --quest-bind 192.168.1.50
   ```

   Se Windows Firewall blocca la prova, il referente del laboratorio può consentire **TCP 8765 in ingresso** per la rete privata usata dai visori. L'interfaccia della dashboard resta locale al PC.
4. Apri [la dashboard](http://127.0.0.1:8000/dashboard-vr.html), accedi e verifica che la scheda del Quest sia in attesa dell'app.

## 2. Installa e configura il Quest

1. Collega il visore via USB dati e autorizza il debug, se richiesto. Installa **infinity-space-bari-quest.apk** con SideQuest Desktop, oppure usa Android Platform-Tools. Con `adb` disponibile nel terminale, dalla cartella che contiene l'APK:

   ```powershell
   adb install -r .\infinity-space-bari-quest.apk
   ```

   Se usi un percorso esplicito, sostituisci `adb` con `& "C:\Android\platform-tools\adb.exe"` e adatta il percorso.
2. Apri **Infinity Space Bari** dalla libreria del Quest. Inserisci l'indirizzo stampato dal server, per esempio `http://192.168.1.50:8765`, l'ID `VR-01` e la chiave. Premi **Salva e avvia l’invio**.
3. Controlla che la dashboard mostri una percentuale e **Avvio manuale**. Poi stacca il cavo. L'app riprova ogni 20 secondi circa mentre il servizio è attivo.

## 3. Esegui il collaudo dopo il riavvio

1. Lascia il server Python acceso e la dashboard aperta. Annota l'orario dell'ultima lettura.
2. **Spegni completamente il Quest e riaccendilo**, senza USB. Aspetta che raggiunga la schermata iniziale e si colleghi alla rete. Lascia l'app Infinity Space Bari chiusa durante questa prova.
3. Osserva la dashboard per due minuti da quando il Quest si è ricollegato al Wi-Fi. Segna il risultato.

| Risultato | Esito |
|---|---|
| Arriva una nuova lettura con **Avvio automatico dopo riavvio** e un tempo di accensione coerente | Esito positivo per la prova su quel Quest e quella versione di Horizon OS. |
| Arriva una nuova lettura con **Servizio ripristinato dal sistema** | Il servizio è ripartito, ma questa indicazione da sola non conferma che sia partito dal ricevitore del riavvio. Ripeti la prova. |
| Resta solo la vecchia lettura, oppure la scheda indica che non arrivano dati recenti | Avvio automatico non confermato. Apri l'app e leggi lo stato prima di premere **Salva e avvia l’invio**. Se l'invio manuale funziona, il collegamento Wi-Fi è disponibile e resta da verificare il comportamento in background. |

Per fermare l'invio e disattivare l'avvio dopo il riavvio, apri l'app e premi **Ferma l’invio**.

## Come funziona

Il server ascolta sulla rete privata sulla sola porta di ricezione. L'app firma i messaggi con una chiave per visore e invia batteria, tipo di avvio e tempo trascorso dall'accensione. La chiave resta sul PC e sul visore. La dashboard resta protetta dalla sua password e mostra quando l'ultima lettura ha più di 90 secondi. Una lettura recente è l'ultimo dato ricevuto, non una conferma che il Quest sia raggiungibile in quel preciso istante.

L'app chiede al sistema di avviare un servizio in primo piano quando riceve l'evento Android `BOOT_COMPLETED`, solo se era stato abilitato l'invio. L'esecuzione effettiva dipende dalla versione di Horizon OS e dalle condizioni di rete. La prova fisica serve a convalidare l'avvio su ciascun modello.

Il progetto Android è nella cartella `app-quest`. Per modificare il sorgente, apri quella cartella in Android Studio con SDK 35. L'APK fornito è firmato per il collaudo. Una build firmata con una chiave diversa richiede di disinstallare la versione precedente prima di installarla.

Riferimenti: [avvio al riavvio su Quest](https://developers.meta.com/vr/support/investigations/2685347365156014/) e [regole Android per servizi in background](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start).
