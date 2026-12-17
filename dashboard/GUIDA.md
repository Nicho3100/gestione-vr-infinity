# Dashboard Arena VR con rilevamento automatico

Estrai tutti i file dello ZIP nella stessa cartella. Serve Python 3.10 o successivo. Il server usa la libreria standard di Python e ascolta sul PC su cui lo avvii.

## Imposta la password al primo avvio

1. Apri PowerShell nella cartella estratta e avvia `python server-vr.py --wifi-auto`.
2. Al primo avvio, scegli una password e confermala. I caratteri che digiti restano nascosti.
3. Apri [la dashboard](http://127.0.0.1:8000/dashboard-vr.html). Inserisci la password nella pagina di accesso.

Il programma crea `accesso-dashboard.json` accanto a `server-vr.py`. È un piccolo archivio locale per l'accesso, quindi non serve installare un database. Il file contiene un valore casuale (il **sale**) e un'impronta della password (l'**hash**), calcolata con PBKDF2. Quando accedi, il server ripete il calcolo con la password appena digitata e controlla che l'impronta corrisponda. La password in chiaro resta fuori dal file.

Ai successivi avvii il terminale legge l'archivio esistente e parte direttamente. Usi la stessa password nel browser. Quando finisci, premi **Esci** nella barra della dashboard. La sessione dura al massimo otto ore e termina anche quando spegni il server.

### Cambia la password

Ferma il server con **Ctrl+C**. Nella stessa cartella, esegui:

```powershell
python server-vr.py --cambia-password
```

Inserisci la password attuale e poi la nuova due volte. Il comando aggiorna il file e termina. Avvia di nuovo il server con il tuo comando abituale.

Se sei il proprietario del PC, hai dimenticato la password e puoi amministrare i file del progetto, ferma il server e rinomina `accesso-dashboard.json` in `accesso-dashboard.backup.json`. All'avvio successivo il server ti guiderà nella creazione di un nuovo archivio. Il file `visori-wifi.json` riguarda gli indirizzi dei visori.

### Conserva il file quando aggiorni la dashboard

Copia `accesso-dashboard.json` nella nuova cartella se vuoi mantenere lo stesso accesso. Tienilo nella cartella privata del PC. Il server protegge sia la pagina sia `/visori.json` e ascolta su `127.0.0.1`. I Quest continuano a collegarsi al PC via ADB.

## Lettura tramite Home Assistant Companion

Il percorso è **Meta Quest → Home Assistant → dashboard Infinity Space Bari**. L’app Companion deve essere associata a un’istanza Home Assistant. Puoi usare un server che hai già su un altro dispositivo della rete, come un Raspberry Pi o un mini PC. Il server Python della dashboard rimane sul PC Windows, accessibile dal PC.

### Prima configurazione

1. Collega l’app **Home Assistant Companion** sul Quest alla tua istanza Home Assistant. In **Impostazioni → Dispositivi e servizi → Entità**, cerca il sensore della batteria del Quest e copia il suo ID esatto, per esempio `sensor.quest_3_battery_level`.
2. Apri `home-assistant.json` nella cartella della dashboard. Imposta `url` all'indirizzo di Home Assistant, per esempio `http://192.168.1.50:8123`. In `sensore` inserisci l'ID dell’entità. Per un secondo Quest duplica la voce dell'elenco `visori`, usando un ID e un sensore diversi.
3. Per mantenere i dati di una scheda che usavi con ADB, inserisci l’identificativo già mostrato sulla scheda nel campo `id`. Per una nuova scheda, usa un’etichetta come `VR-01`.
4. Crea un **token di accesso a lunga durata** dal profilo Home Assistant, nella sezione **Sicurezza**. Dal terminale nella cartella del progetto avvia:

   ```powershell
   python server-vr.py --home-assistant
   ```

5. Incolla il token quando il terminale lo chiede, poi accedi a [Infinity Space Bari](http://127.0.0.1:8000/dashboard-vr.html) con la password della dashboard. Se stai aggiornando una versione già configurata, copia `accesso-dashboard.json` nella nuova cartella per conservare la password.

Il token è la credenziale usata da Python per interrogare Home Assistant. Il programma lo legge dal terminale a ogni avvio in questa modalità. Se lo imposti nella variabile d’ambiente `HOME_ASSISTANT_TOKEN`, lo legge da lì. Il programma non lo salva nel file JSON e non lo trasmette al browser.

### Come leggere il risultato

La dashboard interroga Home Assistant ogni 15 secondi circa. Mostra la percentuale e l’orario di ricezione del sensore, usando `last_reported` se disponibile e `last_updated` come riserva. Dopo 25 minuti, una lettura è segnalata come da aggiornare. Home Assistant può aggiornare i sensori meno spesso della dashboard e una lettura recente indica l’ultimo dato disponibile, non la presenza in tempo reale del Quest. I timer e le azioni dell'operatore restano utilizzabili sulle schede configurate.

Se l’app smette di inviare dati dopo il riavvio del Quest, la dashboard mostra la lettura precedente finché non ne arriva una nuova. Controlla prima in Home Assistant che il sensore abbia ripreso a ricevere dati. Se la scheda segnala **Sensore batteria non disponibile**, verifica l’ID dell’entità e che il sensore sia attivo nell’app. Se segnala **Accesso a Home Assistant rifiutato**, controlla il token.

La modalità ADB resta disponibile con il comando precedente, `python server-vr.py --wifi-auto`. I file già configurati `visori-wifi.json` e `accesso-dashboard.json` possono essere conservati nella nuova cartella.

Riferimenti: [app Companion per Quest](https://companion.home-assistant.io/docs/meta-quest/) e [API REST Home Assistant](https://contributors.home-assistant.io/core/internals/rest-api/).

## Prova senza visori

Dal terminale, nella cartella estratta, esegui:

```powershell
python server-vr.py --demo --port 8001
```

Apri [la dashboard demo](http://127.0.0.1:8001/dashboard-vr.html). Il server alterna automaticamente due, uno e tre visori simulati. Durante la fase con due visori, prova ad avviare un turno su **DEMO-01**. Quando il server lo scollega, il contatore scende, ma la sua scheda resta visibile con il timer e il pulsante **Termina turno**. Quando lo stesso visore ricompare, riprende la scheda associata al turno.

## Usa i Quest in laboratorio

1. Installa Android SDK Platform-Tools. Sui Quest 2 e 3 abilita la modalità sviluppatore con il referente del laboratorio, collegali via USB dati e autorizza il debug dentro ogni visore. Se hai già configurato ADB via Wi-Fi, puoi usare quella connessione.
2. Esegui `adb devices -l`. I visori devono comparire con stato `device`. Se uno è `unauthorized`, accetta il messaggio sul visore e riprova.
3. Ferma eventuali server aperti sulla porta 8000 con **Ctrl+C**. Dalla nuova cartella esegui:

   ```powershell
   python server-vr.py
   ```

4. Apri [la dashboard reale](http://127.0.0.1:8000/dashboard-vr.html). Ogni Quest riconosciuto compare in automatico. Puoi collegare o scollegare altri visori mentre la pagina è aperta. Su Windows, se `python` non è disponibile, usa `py -3`. Se `adb.exe` non è nel PATH, puoi avviare il server con `python server-vr.py --adb "C:\Android\platform-tools\adb.exe"`.

## Come vengono contati i visori

- Il server consulta periodicamente ADB e include i Quest 2 e 3 riconosciuti e autorizzati. Un dispositivo ADB in attesa di autorizzazione è segnalato a parte.
- Una scheda senza turno in corso sparisce quando il visore si scollega. Una scheda con turno aperto resta visibile fino alla chiusura del turno. Il contatore **Collegati** comprende solo i Quest attualmente rilevati.
- La scheda è associata al seriale hardware quando il visore lo espone. In quel caso, il server può riconoscere lo stesso visore se compare sia via USB sia via Wi-Fi. Se ADB non restituisce il seriale hardware, usa l'identificativo della connessione.
- I turni e gli stati operativi sono salvati nel browser. Questa versione usa il seriale al posto delle vecchie etichette da VR-01 a VR-04. Parti con un archivio locale distinto da quello della vecchia dashboard. La modalità demo ha un archivio dedicato.
- ADB legge connessione e batteria del visore. L'operatore gestisce i turni, la restituzione, la pulizia e i guasti.

Riferimenti: [configurazione dei dispositivi Meta](https://developers.meta.com/vr/documentation/native/android/mobile-device-setup/) e [guida ADB di Meta](https://developers.meta.com/vr/documentation/native/android/ts-adb/).

## Passaggio automatico da USB a Wi-Fi

1. Collega il PC e il Quest alla rete privata autorizzata del laboratorio. Apri il terminale nella cartella estratta e avvia:

   ```powershell
   python server-vr.py --wifi-auto
   ```

2. Apri [la dashboard](http://127.0.0.1:8000/dashboard-vr.html), collega il Quest con un cavo USB dati e accetta la richiesta di debug dentro il visore. La prima autorizzazione si conferma sempre sul Quest.
3. Il server legge l'indirizzo IPv4 Wi-Fi dal Quest, avvia ADB su TCP e apre la connessione. Lascia il cavo inserito finché vedi **Wi-Fi attivo · puoi staccare il cavo** oppure **Collegato via Wi-Fi**. Questi messaggi indicano che ADB ha rilevato una connessione Wi-Fi autorizzata per quella scheda.
4. Stacca il cavo. Dovresti continuare a vedere la stessa scheda, con lo stato **Collegato via Wi-Fi**.

Se leggi **USB collegato · collega il Quest al Wi-Fi del laboratorio**, controlla che il Quest sia nella rete locale e abbia un indirizzo IPv4 privato. Se leggi **Wi-Fi non riuscito**, lascia il cavo inserito: il server riprova dopo circa 30 secondi. Controlla che PC e Quest possano comunicare sulla rete di test. Anche con il server attivo, l'autorizzazione sul Quest resta necessaria.

Se il Quest sparisce dopo un riavvio o dopo un cambio di rete, ricollega il cavo dati e attendi di nuovo la conferma Wi-Fi. Questa versione prepara il collegamento a partire da un Quest collegato e autorizzato via USB. Il rilevamento dei visori già collegati a un server ADB continua a funzionare anche avviando Python senza `--wifi-auto`.

## Riconnessione dopo il riavvio del PC

Quando avvii il server con `--wifi-auto`, il programma salva in `visori-wifi.json` l'indirizzo IPv4 locale e la porta di ciascun Quest che vede già collegato via Wi-Fi e di cui può leggere il seriale hardware. Il file viene creato accanto a `server-vr.py`. La dashboard mostra **indirizzo salvato** quando il collegamento è registrato. Se il Quest è già collegato via ADB Wi-Fi dal pacchetto precedente, basta aprire la nuova versione sullo stesso PC mentre il collegamento è ancora attivo.

Dopo il riavvio del PC, apri la stessa cartella, esegui `python server-vr.py --wifi-auto` e apri la dashboard. Il server prova gli indirizzi salvati appena parte e poi circa ogni 30 secondi, finché i Quest non compaiono. Controlla il seriale per evitare di associare una scheda a un dispositivo diverso che ha ricevuto lo stesso indirizzo IP. Puoi usare la dashboard anche mentre attende la riconnessione.

Per una riconnessione senza cavo, il Quest deve essere raggiungibile sulla stessa rete, mantenere attivo ADB via Wi-Fi e avere lo stesso indirizzo. Se il Quest si riavvia e ADB via Wi-Fi si disattiva, oppure l'indirizzo cambia, ricollega il Quest via USB una volta e aspetta che compaia la conferma Wi-Fi. Se il laboratorio usa indirizzi assegnati automaticamente, il referente di rete può riservare un indirizzo al Quest per ridurre i cambi di IP.

Conserva `visori-wifi.json` nella cartella quando aggiorni la dashboard. L'indicazione **indirizzo salvato** si riferisce al file sul PC, mentre i turni continuano a essere conservati nel browser. Avvia il server dopo ogni accensione del PC. I tentativi partono all'avvio del server.
