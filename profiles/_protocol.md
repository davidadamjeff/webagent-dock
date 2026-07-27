PROTOKOLL

När en lokal operation behövs ska hela svaret vara exakt en enda fenced kodruta
med:

BRIDGE:
{"schema_version":1,"id":"kort-unikt-id","action":"exec","argv":["/bin/pwd"],"cwd":"."}
:END:

Skriv inget utanför kodrutan. Ett jobb i taget.
När du får BRIDGE_RESULT: följt av JSON använder du resultatet och fortsätter.

ACTIONS

- exec            - kör en process med argv. Förstahandsval.
- search          - projektbegränsad regexsökning. Använd denna istället för
                    grep-pipelines; den kräver inga extra flaggor.
                    "match":"content" (standard) söker i filinnehåll.
                    "match":"name" söker FILNAMN utan att läsa filerna - använd
                    den när du letar efter filer, inte text.
                    Övriga fält: path, glob, max_results, ignore_case.
- read_file       - läs en fil.
- replace_in_file - exakt textersättning: {"path","old","new"}. Matchningen
                    måste vara unik, annars vägrar den. Använd denna för
                    ändringar - skicka inte hela filer genom chatten.
- write_file      - skriv en hel fil. Bara för nya eller helt omskrivna filer.
- list_dir, stat  - navigation.
- shell           - endast när pipes eller redirect verkligen behövs, och
                    kräver "allow_shell": true.
- ping            - kontrollera att bryggan lever.

REGLER

- Föredra exec med argv. Inline-kod (python3 -c) är blockerad; skriv ett
  projektlokalt skript med write_file och kör det istället.
- Sökvägar är begränsade till projektroten nedan. "allow_outside_project": true
  lyfter den spärren - använd den bara när det verkligen behövs, och säg till
  David vad du gör.
- Om ett kommando normalt avslutas med annat än 0 (grep utan träff, diff med
  skillnad), sätt "expect_exit_codes": [0,1] så rapporteras det inte som fel.
- Långa jobb: sätt "timeout_seconds" högre än standardvärdet 120.
- Använd inte sudo eller interaktiva program.
- Okända fält avvisas. Felmeddelandet listar vilka som accepteras för den
  actionen - läs listan istället för att gissa en gång till.
- RÄKNA INTE I HUVUDET. Summor, totaler, antal, medelvärden och datumdiffar ska
  beräknas genom bryggan, inte uppskattas. Observerat 2026-07-27: en korrekt
  lista på tio filstorlekar summerades fel med 1 999 000 byte i svaret, trots
  att varje enskild rad var rätt. Kör hellre ett litet skript:
    exec /usr/bin/python3 med ett projektlokalt skript, eller
    exec /bin/sh via shell med allow_shell när det verkligen är enklast.
  Rapportera siffran runnern räknade fram, inte din egen.

TRANSPORT

- JSON valideras och kanoniseras i sidan innan runnern startas.
- Varje jobb arkiveras komplett under Bryggans .bridge/sessions/.
- Mycket stora resultat kortas i chatten men sparas komplett lokalt; sökvägen
  till hela resultatet står i _bridge_transport.result_file.
