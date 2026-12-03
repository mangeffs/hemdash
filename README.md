# Hem-dashboard – så sätter ni upp det

Sidan (`index.html`) visar klocka, väder, elpris, kalender och data från Nibe och Solis.
GitHub kör ett litet program var 10:e minut som hämtar datan och publicerar sidan.
Surfplattan öppnar bara en vanlig webbadress.

## Del 1 – GitHub (görs en gång)

1. **Skapa konto** på github.com (gratis).
2. **Skapa ett nytt repository**: plustecknet uppe till höger > *New repository*.
   - Namn: till exempel `hem`
   - Välj *Public* (krävs för gratis Pages)
   - Kryssa **inte** i README/gitignore, repot ska vara tomt.
3. **Ladda upp filerna**: på repo-sidan, *uploading an existing file*. Dra in `index.html`, `fetch_data.py`,
   `.gitignore`, `.env.example` och `README.md` från E:\HEM. Klicka *Commit changes*.
   (`.gitignore` och `.env.example` är dolda filer. Visa dolda objekt i Utforskaren om de inte syns.)
   Skapa sedan jobbet: *Add file > Create new file*, skriv `.github/workflows/update.yml` som filnamn
   (snedstrecken skapar mapparna), öppna `update-workflow.yml` i E:\HEM, kopiera hela innehållet,
   klistra in och *Commit changes*.
4. **Slå på Pages**: *Settings > Pages > Build and deployment > Source: GitHub Actions*.
5. **Lägg in hemligheter**: *Settings > Secrets and variables > Actions > New repository secret*.
   Skapa en i taget (namnen måste stämma exakt):

   | Namn | Värde |
   |---|---|
   | `MYUPLINK_CLIENT_ID` | Client ID från dev.myuplink.com/apps |
   | `MYUPLINK_CLIENT_SECRET` | Client Secret därifrån |
   | `SOLIS_KEY_ID` | KeyID från soliscloud.com (när Solis svarat) |
   | `SOLIS_KEY_SECRET` | KeySecret därifrån |
   | `TIBBER_TOKEN` | Personlig token från developer.tibber.com (Developer settings > Create Token) |
| `ICAL_URL` | Kalenderns *Hemliga adress i iCal-format* (se Kalendern nedan) |

   Saknas Solis-nycklarna hoppar programmet över Solis. Resten fungerar ändå.
6. **Starta första körningen**: fliken *Actions* > *Uppdatera dashboard* > *Run workflow*.
   Grön bock efter ett par minuter = klart. Adressen står under *Settings > Pages*
   (`https://DITTANVÄNDARNAMN.github.io/hem/`).

## Del 2 – Surfplattan

1. Installera **Fully Kiosk Browser** från Play Butik.
2. Skriv in adressen från steg 6 som *Start URL*, slå på helskärm och *Keep screen on*.

## Kalendern

Jobbet hämtar händelserna via kalenderns hemliga iCal-adress och sidan ritar en egen agenda
(titel och tid, 8 dagar framåt). Ingen inloggning behövs på plattan.

1. Google Kalender på datorn > kalenderns *Inställningar* > *Integrera kalender*.
2. Kopiera **Hemlig adress i iCal-format** (slutar på `.ics`).
3. Lägg in den som hemligheten `ICAL_URL` på GitHub. Klistra aldrig in adressen i chatten eller i koden.
   Den som har adressen kan läsa hela kalendern. Skapa en ny via *Återställ hemlig adress* om den läcker.
4. **Flera kalendrar:** hemligheten `ICAL_URL` kan ha flera rader, en per kalender, på formen
   `Namn=https://...ics` (till exempel `Familj=https://...` på en rad och `Barn=https://...` på nästa).
   Varje kalender får en egen färg, och knappar överst i agendan visar eller döljer dem. Valet sparas på plattan.
5. Händelserna hamnar i `data.json` på den publika sidan. Alla som känner sidans adress kan alltså i teorin läsa dem.

## Utseende och funktioner

- **Dygnslägen:** dag (ljust), kväll (mörkt) och natt (nästan svart, bärnstensfärgat) växlar av sig självt efter
  soluppgång och solnedgång i Norrtälje. Nattläget gäller 22–06 (ändra under `natt` i `CONFIG`). Knappen uppe till höger
  byter läge manuellt: auto, dag, kväll, natt.
- **Tryck på en ruta** för mer: elpris (idag, imorgon, billigaste timmarna), förbrukning (timme för timme, igår, live),
  värmepump (kurvor och alla mätvärden), väder (timprognos och vecka), kalender (månadsvy med 90 dagar framåt) och skollunch (veckan).
  Detaljvyn stängs med ✕, genom att trycka utanför, eller av sig själv efter 90 sekunder.
- **Vilolage:** efter 5 minuter utan tryck visas en stor klocka med temperatur, elpris och nästa händelse. Tryck för att väcka.
  På natten går skärmen över till vilolaget efter 30 sekunder. Ändra tiden med `viloMin` i `CONFIG`.
- **Bilder i vilolaget (valfritt):** lägg adresser i `bilder` i `CONFIG`. Lägg inga familjebilder i repot eller på sidan,
  eftersom sidan är publik. Det privata alternativet är att låta Fully Kiosk Browser visa en mapp på plattan som skärmsläckare.
- **Band högst upp:** värmepumpslarm, dyr eller billig el och gammal data visas där.
- **Skollunch** hämtas från Montessoriskolans matsedelssida av jobbet. Ändrar skolan sidans utseende kan inläsningen
  sluta fungera. Då visas senast hämtade matsedel.

## Tibber (förbrukning, pris och live från Pulse)

- Jobbet använder `TIBBER_TOKEN` för pris nu (inkl. skatt), förbrukning och kostnad idag. Det uppdateras var 10:e minut.
- **Live-effekten från Pulse** hämtas direkt av surfplattan, inte av jobbet. Ange nyckeln en enda gång på enheten
  genom att öppna sidan med `#tibber=DIN_TOKEN` sist i adressen, till exempel
  `https://mangeffs.github.io/hemdash/#tibber=...`. Sidan sparar nyckeln i webbläsaren och tar bort den ur adressfältet.
  Nyckeln hamnar aldrig i repot eller på webben. Ange den separat på varje enhet där ni vill ha live.
- Överst i rutan "Hemmet" syns anslutningens status ("Tibber live: live" när det fungerar, annars felet).
- Nyckeln ger läsrätt till ert Tibber-konto. Skapa en ny på developer.tibber.com om plattan försvinner.

## Nibe: vilka värden finns hos er?

Kör lokalt (kräver Python) med nycklarna i en `.env`-fil eller som miljövariabler:

    python fetch_data.py --list

Då skrivs alla mätpunkter ut med parameter-ID. Ändra `NIBE_MAP` i `fetch_data.py` om ett värde saknas
eller är fel. En frånluftspump har inte alla givare som en bergvärmepump.

## Viktigt att veta

- Sidan är publik. Alla som får adressen ser solproduktion och temperaturer.
  Nycklarna syns inte, och kalender-ID:n ligger i en hemlighet, inte i koden.
- Gamla värden behålls om Nibe eller Solis inte svarar. Överst i "Hemmet" syns när datan senast uppdaterades.
- Kom ihåg att skapa nya nycklar om en nyckel någon gång hamnar öppet, till exempel i chatten.


## Nytt: kostnad, prisbedömning, månadsvy, skärmsläckare med agenda, bilder

- **Kostnad** (startsidans Förbrukning-ruta + detaljvyn): idag, denna vecka (från måndag) och denna månad från Tibbers timdata. Värmepumpens del är en uppskattning (Nibes effekt var 10:e minut x timpris) och räknas från första körningen med den nya koden. Resten av huset = totalen minus värmepumpen. En stjärna (*) betyder att perioden bara är delvis uppmätt.
- **Elpris**: texten visar timmens plats bland dagens timmar ("Billigast idag", "Bland dagens dyraste" osv) och dagens snitt mot snittet för de senaste 30 dagarna (hämtas från Tibber, kräver ingen egen historik).
- **Kalendern (månadsvyn)**: aktiviteter över flera dagar visas som sammanhängande fält. Heldagar med samma titel dag efter dag slås ihop. Prickar visas bara för endagsaktiviteter.
- **Skärmsläckaren** visar dagens hela agenda bredvid klockan (är dagen slut visas imorgon).
- **Familjebilder**: lägg Drive-mappens länk som ny secret `DRIVE_MAPP` (Settings > Secrets and variables > Actions) och lägg till raden `DRIVE_MAPP: ${{ secrets.DRIVE_MAPP }}` under `env:` i `.github/workflows/update.yml` (se `update-workflow.yml`). Mappen måste vara delad som "Alla med länken kan visa". Bilderna slumpas och visas på skärmsläckaren dagtid.

- **Historik**: klicka på Förbrukning (knappen "Historik") eller Elpris ("Prishistorik") för dag/månad/år-diagram över kostnad, förbrukning och snittpris, med jämförelse mot samma månad året innan. Data kommer från Tibbers API (hämtas var 3:e timme). Värmepumpens delkostnad finns bara från det att den började sparas.

- **Flera bildmappar**: `DRIVE_MAPP` kan innehålla flera mappar, en per rad: `Semester=https://drive.google.com/drive/folders/...` (eller bara länken, då heter mappen "Mapp 1", "Mapp 2" ...). Alla mappar blandas på skärmsläckaren. Tryck på ⚙️ i översta raden för att slå av och på enskilda mappar (valet sparas på surfplattan). Bara bilder direkt i mappen räknas, inte undermappar.
- **🎵 och 🛒**: knappar som öppnar YouTube Music och Google Keep (appen på Android). Länkarna står överst i `index.html` (`CONFIG.musik`, `CONFIG.inkop`). Klistra in länken till er delade Keep-lista i `CONFIG.inkop` om ni vill. Bluetooth-högtalaren parar ni i Androids inställningar.
- **Soltider**: i väderdetaljen visas soluppgång, solnedgång och dagens längd med +/- minuter mot gårdagen.

## Långtidsarkiv (för framtida funktioner)

Varje timme sparas en rad med alla råvärden från värmepumpen (samtliga numeriska parametrar), Solis (anläggning och växelriktare), Tibber-pris och utetemperatur. Gårdagens solkurva (5-minutersupplösning) sparas en gång per dygn.
Filerna ligger på en egen gren, `arkiv`, i repot: `ÅÅÅÅ/MM/DD.jsonl` (en fil per dag, ca 45 kB före komprimering) samt `nibe_parametrar.json` som förklarar vad varje parameter-id betyder.
Grenen påverkar inte webbsidan. Kräver att workflowet har `contents: write` (finns i `update-workflow.yml`).


## Datum och plats på skärmsläckarens bilder

Nere i vänstra hörnet visas datum och, om det finns, ort.
- **Datum** hämtas ur bildens EXIF-tid, annars ur filnamnet (t.ex. `IMG_20190614_…`).
- **Plats** kräver GPS i bilden och en Google API-nyckel (hemlighet `GOOGLE_API_KEY`): Google Cloud Console → skapa projekt → aktivera "Google Drive API" → Credentials → API key (begränsa den gärna till Drive API). Ortnamnet slås upp via BigDataCloud och sparas så att det bara görs en gång per plats.
- Ändra du storlek på bilderna: se till att programmet **behåller EXIF/metadata**, annars försvinner datum och GPS.
