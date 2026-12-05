Pannello router TCL HH516 - installazione su ZimaOS (con GitHub Actions)

A) Una sola volta: pubblica l'immagine
1. Crea un repository GitHub (anche privato) e carica tutto il contenuto di
   questa cartella (compresa la cartella nascosta .github).
2. Fai push su "main": la action "Build e pubblica immagine Docker" costruisce
   l'immagine (amd64 + arm64) e la pubblica su ghcr.io/UTENTE/REPO:latest.
   Controlla la scheda Actions del repository: deve diventare verde.
3. Su GitHub: profilo -> Packages -> il pacchetto -> Package settings ->
   Change visibility -> Public. (Se resta privato, ZimaOS non puo' scaricarlo
   senza login a ghcr.io.)

B) Installazione su ZimaOS
1. Apri docker-compose.zimaos.yml e sostituisci:
   - UTENTE_GITHUB/REPO con i tuoi (minuscolo)
   - ROUTER_PASSWORD  = password del router
   - APP_PASSWORD     = nuova password, solo per il pannello
2. ZimaOS -> App Store -> "Installa un'app personalizzata" -> importa/incolla
   il contenuto del file -> Installa.
3. Apri http://IP-DEL-NAS:8480 dal telefono o dal PC.

Aggiornamenti: modifichi il codice, push su main, aspetti la action, poi in
ZimaOS riavvii/ricrei l'app (pull_policy: always scarica l'immagine nuova).

Installazione alternativa a mano (senza GitHub): docker-compose.yml + 
"docker compose up -d --build" nella cartella sul NAS.

Da fuori casa usa la tua VPN: non esporre la porta 8480 su Internet.
