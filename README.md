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
3. **Ladda upp filerna**: på repo-sidan, *uploading an existing file*. Dra in **allt innehåll i mappen E:\HEM**
   (`index.html`, `fetch_data.py`, `.gitignore`, `.env.example`, `README.md` och mappen `.github`).
   Klicka *Commit changes*.
   - Mappen `.github` är dold i Utforskaren. Visa dolda filer (Visa > Dolda objekt). Om uppladdningen
     inte tar med mappen: *Add file > Create new file*, skriv `.github/workflows/update.yml`
     som filnamn och klistra in innehållet.
4. **Slå på Pages**: *Settings > Pages > Build and deployment > Source: GitHub Actions*.
5. **Lägg in hemligheter**: *Settings > Secrets and variables > Actions > New repository secret*.
   Skapa en i taget (namnen måste stämma exakt):

   | Namn | Värde |
   |---|---|
   | `MYUPLINK_CLIENT_ID` | Client ID från dev.myuplink.com/apps |
   | `MYUPLINK_CLIENT_SECRET` | Client Secret därifrån |
   | `SOLIS_KEY_ID` | KeyID från soliscloud.com (när Solis svarat) |
   | `SOLIS_KEY_SECRET` | KeySecret därifrån |
   | `KALENDER_IDS` | Google-kalenderns ID, flera avskilda med komma |

   Saknas Solis-nycklarna hoppar programmet över Solis. Resten fungerar ändå.
6. **Starta första körningen**: fliken *Actions* > *Uppdatera dashboard* > *Run workflow*.
   Grön bock efter ett par minuter = klart. Adressen står under *Settings > Pages*
   (`https://DITTANVÄNDARNAMN.github.io/hem/`).

## Del 2 – Surfplattan

1. Installera **Fully Kiosk Browser** från Play Butik.
2. Skriv in adressen från steg 6 som *Start URL*, slå på helskärm och *Keep screen on*.

## Kalendern

I Google Kalender: kalenderns inställningar > *Kalender-ID*. Kalendern måste vara delad, eller så måste
surfplattan vara inloggad på rätt Google-konto i webbläsaren. Är kalendern privat och plattan inte
inloggad visas bara en inloggningsruta.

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
