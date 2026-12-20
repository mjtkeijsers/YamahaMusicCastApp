# Home Audio 1.0 — lokale MusicCast-bediening

Een eigen, Nederlandstalige mobiele webapp voor jouw bestaande Yamaha-installatie.
Geen account, abonnement, cloudserver of externe JavaScript-bibliotheek nodig.
Werkt met Python 3.10+ (alleen standaardbibliotheek). Je iPhone en de computer
waarop deze app draait gebruiken hetzelfde Deco-thuisnetwerk; een ethernetkabel
door het huis is niet nodig.

## Jouw Ubuntu-server (192.168.1.63): aanbevolen installatie

Gebruik je bestaande 24/7-server. De app hoeft niet op een nieuw apparaat te draaien.

1. Kopieer het ZIP-bestand naar je Ubuntu-server, bijvoorbeeld via SCP vanaf je
   computer. Vervang `jouwgebruiker` door je echte Ubuntu-gebruikersnaam:

       scp Home-Audio-MusicCast.zip jouwgebruiker@192.168.1.63:~/

2. Log in en pak het uit:

       ssh jouwgebruiker@192.168.1.63
       sudo apt update
       sudo apt install python3 unzip
       cd ~
       unzip Home-Audio-MusicCast.zip
       cd home-audio

3. Probeer eventueel eerst de demo:

       python3 server.py --demo --host 192.168.1.63

   Open http://192.168.1.63:8765 op je iPhone. Stop de demo met Ctrl+C.

4. Installeer de automatische live-service als je normale Ubuntu-gebruiker:

       bash install-ubuntu.sh 192.168.1.63
       sudo loginctl enable-linger "$USER"

   De service draait als jouw eigen gebruiker en start ook na reboot zonder
   interactieve login. De installer bindt uitsluitend aan het aangegeven LAN-IP.
   Is de poort al bezet? Geef als tweede argument een vrije poort op.

5. Wanneer UFW actief is, laat alleen jouw vertrouwde subnet toe. Controleer
   eerst met `ip -4 addr` of jouw subnet inderdaad 192.168.1.0/24 is:

       sudo ufw allow from 192.168.1.0/24 to 192.168.1.63 port 8765 proto tcp

   Wijzig de subnetregel als je werkelijke netmasker afwijkt. Geen portforward.

6. Open op de iPhone **http://192.168.1.63:8765**, voeg de apparaten toe en
   zet de app via Safari > Delen op het beginscherm.

Servicebeheer:

    systemctl --user status home-audio
    journalctl --user -u home-audio -f
    systemctl --user restart home-audio
    systemctl --user stop home-audio

De installatie is niet op jouw Ubuntu-server uitgevoerd vanuit ChatGPT;
deze stappen zijn om lokaal via jouw eigen SSH-sessie uit te voeren.

## 1. Eerst veilig uitproberen (demo)

Pak het ZIP-bestand uit. Open een terminal in de map `home-audio`.

**Windows:**

    py -3 server.py --demo

**macOS / Linux / Raspberry Pi:**

    python3 server.py --demo

Open op die computer http://127.0.0.1:8765. Je ziet vijf gesimuleerde Yamaha's.
De demo voert geen netwerkopdrachten uit en schrijft geen configuratie weg.
Probeer Hele huis, Vinyl, volumeregeling en de Sound Field-keuze uit.
Stop de demo met Ctrl+C.

## 2. Live starten

Controleer dat Python 3.10 of nieuwer geïnstalleerd is. Start zonder --demo:

    py -3 server.py

of:

    python3 server.py

Laat het terminalvenster open. De server luistert standaard op TCP-poort 8765
van alle netwerkinterfaces. Open eerst op de computer http://127.0.0.1:8765.
Als Windows Firewall vraagt om toegang: alleen op het **privé-thuisnetwerk**.

Gebruik geen portforwarding, publieke tunnel of openbaar wifi-netwerk.
Deze app heeft geen gebruikerslogin: iedereen op je vertrouwde LAN die de app
kan bereiken kan de installatie bedienen. Een sessietoken en origin/Host-controle
beschermen de opdrachten tegen gewone cross-site verzoeken, niet tegen andere LAN-gebruikers.
De verbinding is HTTP, geen HTTPS.

## 3. Op je iPhone

Zoek het LAN IPv4-adres van de servercomputer, bijvoorbeeld 192.168.68.50
(voorbeeld, niet jouw werkelijke adres):

- Windows: voer `ipconfig` uit; zoek het IPv4-adres van de actieve wifi-adapter.
- macOS: Systeeminstellingen > Netwerk > Wi-Fi > Details > TCP/IP.
- Linux: `hostname -I` of de netwerkinstellingen.

Verbind je iPhone met hetzelfde normale Deco-wifi-netwerk (niet het gastnetwerk).
Open in Safari **http://192.168.68.50:8765** met je eigen serveradres.
Tik op Delen > Zet op beginscherm. Open daarna Home Audio via het beginscherm.
De computer/server moet aan blijven staan en niet in slaapstand gaan.
Dit is een lokale webapp; geen offline service worker of native iOS-app.

## 4. Apparaten vinden en benoemen

Zet alle Yamaha's eerst aan. Ze moeten al met MusicCast en het thuisnetwerk
geconfigureerd zijn. Open Instellingen (tandwiel) > Zoek apparaten.

De app gebruikt SSDP / MediaRenderer discovery (multicast op UDP 1900) en
controleert vervolgens de Yamaha YXC API. Als de mesh multicast tegenhoudt,
voeg dan de vijf IP-adressen handmatig toe. In de Deco-app onder de verbonden
apparaten vind je het huidige IP-adres van elk toestel.

Geef de vijf apparaten herkenbare namen. Selecteer nadrukkelijk de R-N602
waarop de platenspeler is aangesloten als **Main**, en de versterker die via
jouw bestaande RCA-kabel op CD is aangesloten als **Satellite**. Welke van de
twee R-N602's Main is, kan de app niet automatisch bepalen. Sla op.

Bij voorkeur reserveer je alle vijf IP-adressen én het serveradres in de DHCP-
instellingen van je Deco. Staat een apparaat offline na een IP-wijziging,
zoek opnieuw of voeg zijn nieuwe IP toe; bij een herkenbaar device_id wordt de
bestaande naam/toewijzing behouden.

## 5. Bediening

- **Bron kiezen:** kiest een door de firmware gemelde ingang op Main. De
  app start niet automatisch een Spotify-account of selecteert een station;
  Spotify Connect en de contentkeuze van de originele app blijven beschikbaar.
- **Ruimtes:** aan/standby, afzonderlijke bron, volume, mute. Volume wordt als
  native Yamaha-waarde getoond, geen dB of percentage. Het bereik en de stap
  worden uit getFeatures gelezen; de huidige max_volume wordt gerespecteerd.
- **Sound Field:** op toestellen die sound programs rapporteren, kies Stereo
  of een andere werkelijk gemelde modus. Bij sommige firmware wordt de
  instelling anders genoemd of niet aangeboden; dan verschijnt de keuzelijst niet.
- **Hele huis:** gebruikt Main als Link-server en koppelt de vier andere
  apparaten. Kies eerst de gewenste digitale bron en start de muziek.
- **Groep samenstellen:** kies een leider en vink één of meer andere ruimtes aan.
  Bevestig het groeperen. Bestaande groepen van die apparaten worden volledig
  ontkoppeld; dit kan ook andere bekende leden van die groepen raken.
- **Opnieuw linken:** bouwt de huidige groep van Main opnieuw op. Dit is geen
  meting of automatische correctie van de audiovertraging.
- **Groepsvolume:** +/- past het volume van actieve groepsleden aan met 5%
  van ieder eigen volumebereik. Het is geen identieke dB-stap.
- **Alles uit:** zet alle bekende toestellen in standby na bevestiging.
- De actuele status wordt elke 4,5 seconden opnieuw opgehaald.

### De speciale Vinyl-preset

1. Controleert vooraf of Main PHONO en Satellite CD ondersteunen.
2. Ontkoppelt bestaande MusicCast-groepen waar Main of Satellite deel van uitmaken.
3. Schakelt zo nodig beide versterkers aan.
4. Selecteert PHONO op Main en CD op Satellite.
5. Maakt bewust geen Link-groep aan; de bestaande RCA-kabel zorgt voor het
   analoge signaal. Volumes worden niet gewijzigd.

Andere apparaten worden niet bewust uitgeschakeld, maar kunnen hun Link-
verbinding verliezen. De preset regelt niet automatisch de voeding van je
platenspeler en selecteert geen plaat.

## 6. API-verificatie en firmware

Yamaha's officiële compatibiliteitslijst vermeldt App Control en MusicCast Link
voor R-N602, R-N402 en YAS-306. De Basic/Advanced YXC-specificaties beschrijven
de onderstaande commando's. Dit is documentatieverificatie, geen hardwaretest
op jouw exemplaren.

| Mogelijkheid | R-N602 | R-N402 | YAS-306 | Test op jouw hardware |
|---|---|---|---|---|
| MusicCast app / Link | Ja | Ja | Ja | Status uitlezen, groep bouwen |
| Power / volume / mute | Verwacht | Verwacht | Verwacht | getStatus / getFeatures |
| Bronselectie | PHONO/CD enz. | CD/andere ingangen | TV/analoge/digitale ingangen | Alleen gerapporteerde bron-ID's |
| Sound Field | Firmware-afhankelijk | Firmware-afhankelijk | Stereo/surround in MusicCast | Alleen indien API sound-program-ID's meldt |
| Aan vanuit standby | Netwerkstandby vereist | Idem | Idem | Aan-knop testen |

Gebruikte API-paden onder `/YamahaExtendedControl/v1/`:

- `system/getDeviceInfo`, `system/getFeatures`, `system/getNameText`
- `main/getStatus`, `main/getSoundProgramList`, `main/setInput`,
  `main/setPower`, `main/setVolume`, `main/setMute`, `main/setSoundProgram`
- `dist/getDistributionInfo`, POST `dist/setClientInfo` en
  `dist/setServerInfo`, GET `dist/startDistribution`

Bij instellingen > API-diagnose per apparaat vind je de werkelijke firmware,
API-versie, bronnen, volumebereiken, sound fields en Link-status. Een foutcode
wordt weergegeven, niet stilzwijgend als succes beschouwd.

Bronnen:
- Yamaha MusicCast Products Compatibility:
  https://nl.yamaha.com/nl/download/files/2916045/
- Yamaha Extended Control API Specification (Basic), versie 2016, publieke kopie:
  https://ccforum.userecho.com/uploaded/file/16006/4/1087/366923bcf3af8bdc3a78d534d7f9162a.pdf
- Yamaha Extended Control API Specification (Advanced), publieke kopie:
  https://community.symcon.de/uploads/short-url/vRXaJXAn6vI2DSQYMHF0aqLbdir.pdf

## 7. Eerste live test (aanbevolen)

1. Vind en benoem alle apparaten. Bekijk API-diagnose.
2. Test standby/aan en volume bij één versterker, op laag volume.
3. Test afzonderlijk bronselectie voor CD. Test Stereo bij elke soundbar.
4. Maak een groep van twee versterkers met internetradio. Controleer of ze
   synchroon lopen. Voeg vervolgens de soundbars toe.
5. Als een soundbar verspringt, probeer Opnieuw linken.
6. Activeer Vinyl en controleer Main=PHONO, Satellite=CD en beide zonder Link.
7. Test pas daarna Hele huis en Alles uit.

Een groep wordt niet gevormd als een bekend toestel niet bereikbaar is of een
betrokken groep onbekende leden bevat. Dit is een bewuste conservatieve keuze
om verouderde Link-informatie en ongewenste gedeeltelijke wijzigingen te
vermijden. Zet de apparaten aan en maak ze bereikbaar; eventueel ontkoppel
je een oude groep in de officiële app. De oude groep wordt niet automatisch
hersteld als een nieuwe opdracht mislukt; de app probeert een gedeeltelijk
nieuw gevormde groep wel op te ruimen. De status na de opdracht is leidend.
Wacht bij een opbouwende groep totdat de apparaten stabiel zijn.

Vastlopende synchronisatie wordt niet fundamenteel opgelost: MusicCast
blijft verantwoordelijk voor het audioverkeer, buffers en klokken.
Geen account- of streamgegevens worden opgehaald of bewaard.

## 8. Probleemoplossing

- iPhone ziet server niet: controleer wifi, IP-adres, firewall, gastnetwerk-
  isolatie en of de computer draait. Gebruik een lokaal IPv4-adres in Safari.
- SSDP vindt niets: handmatig IP invoeren uit Deco; geen netwerkkabel nodig.
- Toestel offline in standby: zet Network Standby aan via Yamaha-instellingen
  waar ondersteund. Schakel anders handmatig in vóór gebruik.
- API-fout: controleer het apparaattype, firmware, huidige ingang en diagnose.
  Sommige netwerkbronnen kunnen alleen worden gekozen via Spotify Connect of
  Yamaha's eigen contentbrowser.
- Geen synchroon geluid: een app kan de interne MusicCast-buffer niet repareren.
  Gebruik digitale bronnen voor Link of de RCA-preset voor vinyl.
- Instellingen resetten: stop de server, hernoem config.json naar config.backup.json
  en start opnieuw. Dit wijzigt niets op de Yamaha's.

## 9. Broncode en tests

- server.py — HTTP-server, Yamaha-API, lokale SSDP-detectie, instellingen, demo
- static/ — eigen responsieve HTML/CSS/JavaScript-bediening
- test_home_audio.py — 8 geautomatiseerde tests met gesimuleerde toestellen

Start tests met `python3 -m unittest -v` (Windows: `py -3 -m unittest -v`).
De tests controleren bronnen, volumebegrenzing, Sound Field, groep→vinyl,
onbekende leden, ongeldige groepen, opruimen bij falen en de lokale HTTP-API.
De JavaScript-syntax is gecontroleerd. De daadwerkelijke iPhone-rendering en
jouw Yamaha-firmware zijn nog niet getest.
