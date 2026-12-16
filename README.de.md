# Immich Quick Rate (Kurzfassung auf Deutsch)

Kleine Web-App zum **schnellen Durchbewerten der Fotos einer [Immich](https://immich.app)-Mediathek**, Ordner für Ordner:
ein großes Foto in der Mitte, die Nachbarfotos des Ordners als Kontext, `1`–`5` drücken – und das nächste unbewertete
Foto ist da. Nur Python-Standardbibliothek, kein Build, keine externen Dienste.

Ausführliche Anleitung (englisch): [README.md](README.md). Quelltext und Meldungen: <https://github.com/Coernel82/immich-quick-rate>.

> **Nicht mit Immich verbunden.** Immich Quick Rate ist ein unabhängiges Gemeinschaftswerkzeug und steht in keiner Verbindung
> zum Immich-Projekt, wird nicht von ihm unterstützt oder empfohlen. *Immich* ist eine Marke der jeweiligen Inhaber; der Name
> nennt hier nur, womit das Werkzeug arbeitet. Das Symbol (ein Bewertungsstern in fünf Farben) ist eine eigene Zeichnung, nicht das Immich-Logo.

## Schnellstart (Docker Compose)

1. Dateien holen (`git clone https://github.com/Coernel82/immich-quick-rate`), `docker-compose.yml` anpassen (`IMMICH_URL`, Netzwerkname), dann `docker compose up -d --build`.
2. <http://localhost:2290> öffnen. Die Anmeldeseite erklärt Schritt für Schritt, wie jede Person ihren **eigenen API-Schlüssel**
   in Immich anlegt (*Kontoeinstellungen → API-Schlüssel → Neuer API-Schlüssel*) und mit welchen Berechtigungen. Schlüssel einfügen,
   bewerten. Sprache: `APP_LANG=de` oder automatisch nach Browser (Links „EN/DE“ in der App).

Der Betreiber legt **kein Passwort und keinen Schlüssel** fest, nur den Ort von Immich: `IMMICH_URL`, optional `IMMICH_PUBLIC_URL`
(Adresse von Immich, wie der Browser sie erreicht; nur für den Link zur Schlüsselseite auf der Anmeldeseite).

Ohne Docker: `cp .env.example .env`, ausfüllen, `python3 server.py --config .env`. Demo ohne Immich:
`python3 server.py --demo` (anmelden mit dem Schlüssel `demo-alex`, `demo-sam` oder `demo-limited`).

## Berechtigungen des API-Schlüssels

Jede Person legt ihren Schlüssel auf einem von zwei Wegen an:

- **Einfach:** In Immich „Alle auswählen“ anklicken (der Schlüssel bekommt `all`). Auf der Anmeldeseite den Haken bei *Nicht benötigte Rechte
  entziehen* gesetzt lassen: Direkt nach der Anmeldung verkleinert Quick Rate den Schlüssel auf genau die Berechtigungen unten
  (`PUT /api-keys/{id}`, mit dem Schlüssel selbst; er bleibt derselbe und kann sich nicht selbst wieder erweitern; Rechte lassen sich in Immich durch Bearbeiten des Schlüssels wieder hinzufügen – für andere Programme
  also einen eigenen Schlüssel anlegen).
- **Manuell** (wenn Sie der App nicht trauen): genau die Berechtigungen unten anhaken und den Haken herausnehmen. Die App ändert den
  Schlüssel dann nie.

Die App fasst nur einen Schlüssel mit `all` an, und nur bei gesetztem Haken. Lehnt Immich ab, bleiben Sie angemeldet und werden informiert. Die App prüft sie
bei der Anmeldung und nennt fehlende beim Namen.

<!-- permissions:begin -->
`user.read`, `folder.read`, `asset.view`, `asset.update`, `asset.statistics`, `stack.read`, `asset.read`, `person.read`,
`album.read`, `tag.read`
<!-- permissions:end -->

**Optional:** `asset.delete` für den Papierkorb-Knopf. Ohne dieses Recht arbeitet die App wie bisher; der Papierkorb-Knopf ist dann ausgegraut und sagt (beim Darüberfahren oder per Tipp), welches Recht fehlt. Die Rechte eines Schlüssels liest die App beim Anmelden, nach einer Änderung in Immich also neu anmelden. Ein Schlüssel
mit `all` behält es beim Verkleinern. Einem von einer älteren Version verkleinerten Schlüssel fehlt es: den Schlüssel in Immich
bearbeiten und `asset.delete` anhaken.

Rechte zum Herunterladen oder Verwalten sind nicht nötig, endgültig gelöscht wird nie (nur in Immichs Papierkorb). Den Schlüssel kann man in Immich jederzeit widerrufen.

## Papierkorb und „Sterne ab“

Duplikate mit 1 oder 2 Sternen als „später löschen“ zu markieren hat einen Haken: Werkzeuge, die aus Ihren Bewertungen lernen (z. B. ein
Auto-Bewerter, der jede Handbewertung als Trainingsbeispiel nimmt, „abgelehnt“ als 1 Stern), lernen dann aus bloßen Duplikaten. Der
Papierkorb-Knopf (links neben den Sternen, `Entf` oder `X`) legt das Foto direkt in Immichs Papierkorb, wo solche Werkzeuge es nicht mehr
sehen. Es verschwindet sofort vom Bildschirm, Immich erfährt es im Hintergrund. `U` holt es zurück (auch nach dem Neuladen; wusste Immich noch nichts davon, wird der Auftrag einfach zurückgenommen). Im Vergleichsmodus wirkt er auf die aktive Kachel, die Gruppe bleibt stehen. Endgültig
löscht erst Immich, nach seiner eigenen Frist (Standard 30 Tage).

**Papierkorb-Ansicht:** Was du vor zehn Aktionen weggeworfen hast, holt nicht nur `U` zurück: Filter öffnen (`F`), oben **Papierkorb** anhaken,
anwenden. Dann zeigt die App die Fotos, die du mit Quick Rate in Immichs Papierkorb gelegt hast, die neuesten zuerst, und öffnet beim Foto,
das zuletzt dorthin ging. **Wiederherstellen** (der breite Knopf oder `R`) holt das Foto zurück in seinen Ordner (es verschwindet sofort
vom Bildschirm, Immich erfährt es im Hintergrund; nötig ist auch hier `asset.delete`). Die anderen Filter ruhen dabei (abgedunkelt, mit ihren
Werten), Bewerten, Herz, Papierkorb, Vergleichsmodus und Rückgängig sind aus. Ausschalten: × am Chip, im Filter oder mit dem Knopf im Hinweis
bei leerem Papierkorb. Die Liste kommt **aus dem Protokoll** (`ratings.csv`), nicht von Immich, weil Immich keine versionsübergreifende Liste
seines Papierkorbs hat: Sie zeigt genau die Fotos, die *diese App* weggeworfen hat, und nichts, was du in Immich selbst gelöscht hast. Hat Immich
seinen Papierkorb inzwischen geleert (Standard nach 30 Tagen), meldet das Wiederherstellen es und nimmt das Foto aus der Liste.

**Sterne ab** (Menü, merkt sich der Browser) blendet die niedrigeren Bewertungsknöpfe aus: ab 2 ohne 1 Stern, ab 3 ohne 1 und 2 Sterne,
ab 1 alle fünf. Ihre Tasten werden mit einem Hinweis ignoriert.

**Als App installieren:** Chrome/Edge-Menü *App installieren*, Safari *Teilen → Zum Home-Bildschirm*. Quick Rate öffnet sich dann im
eigenen Fenster ohne Browserleiste. Auf dem iPhone hat die installierte App eigene Cookies: dort einmal neu anmelden.

## Bedienung

`1`–`5` bewerten und weiter · `0` Bewertung entfernen · `Entf`/`X` in den Papierkorb · `R` Papierkorb-Ansicht: wiederherstellen · `H` Favorit (Herz) an/aus (gibt standardmäßig auch 5 Sterne, Menü: „Herz gibt 5 Sterne“; `U` nimmt beides zurück; umgekehrt setzen 5 Sterne kein Herz) · `←` `→` oder Wischen blättern · **Leertaste überspringen** (wie der Knopf
„Überspringen“; nicht beim Tippen in einem Feld oder bei offenem Panel/Dialog) · `U`/Rücktaste rückgängig · `O` Ordner suchen ·
`F` Filter · `C` Ähnliche Fotos vergleichen · `K` Video abspielen/pausieren · `J` `L` Video 10 s zurück/vor · `?` Hilfe (Knöpfe und Tastenkürzel).
**Kindersicherung** (Menü): sperrt den Bildschirm, damit nichts bewertet oder gelöscht werden kann. Klicks, Tippen und Tastenkürzel bewirken nichts,
oben rechts erscheint ein Schloss. Zum Entsperren muss man jedes Mal eine neue Rechenaufgabe lösen (zweistellig mal einstellig, z. B. 14 × 7): Ein Kind
unter 6 kann sie weder lösen noch abgucken. Alle 3 falschen Antworten lösen eine Pause aus, die sich jede Runde verdoppelt (1, 2, 4, 8 Minuten, höchstens 10).
Sperre und Pause überstehen ein Neuladen; beides liegt im Browser und gilt nur dort, die Website-Daten des Browsers zu löschen ist der Notausgang. Eine Webseite
kann nicht verhindern, dass ein Kind den Tab schließt oder die App verlässt: Dafür gibt es das Gerät (iOS *Geführter Zugriff*, Android *Bildschirm fixieren*).
Gespeichert wird im Hintergrund und der Reihe nach (Sterne, Herz, Papierkorb): Der Bildschirm wartet nie auf Immich, das nächste Foto ist sofort dran.
Solange noch etwas unterwegs ist, erscheinen drehende Pfeile in der Kopfzeile (nach einer halben Sekunde, bei schneller Verbindung also gar nicht; die Zahl sind die offenen
Änderungen), und der Browser warnt vor dem Schließen oder Neuladen: warten, bis das Symbol weg ist. Ist Immich nicht erreichbar, bietet eine rote Leiste „Erneut versuchen“ oder
„Verwerfen“ an, ungespeicherte Änderungen überstehen ein Neuladen.
Am Desktop ist die Fotospalte so breit, wie das aktuelle Foto sie braucht (ein Hochformat-Handyfoto bekommt eine schmale), und so viele Nachbar-Vorschaubilder wie passen füllen die übrige Fensterbreite links und rechts (mehrere Spalten und Zeilen, in Leserichtung: das vorherige Foto direkt links neben dem großen, das nächste direkt rechts; die Anzahl passt sich Fenstergröße und Foto-Format an), am Handy sind es drei pro Seite in einer Leiste unter dem Foto, mit einem kleinen Pfeil in der Lücke dazwischen, wo das große Foto in der Reihe steht. Am Anfang/Ende eines Ordners zeigen die Nachbarfotos den vorigen/nächsten Ordner (mit Ordnernamen), auch bei Ein-Foto-Ordnern;
unter einem Filter erscheinen nicht passende Nachbarn abgedimmt. Die Oberfläche folgt dem System (dunkel/hell), umschaltbar im Menü. Mehrere Konten: über das Menü („Weiteres Konto hinzufügen“) lassen sich weitere Immich-Konten (jeweils mit eigenem Schlüssel) in dieselbe
Sitzung aufnehmen; oben wählt man, wessen Fotos drankommen (Bewerten geht in Immich nur für eigene Fotos, geschrieben wird mit dem Schlüssel des Besitzers).

## Ähnliche Fotos vergleichen

![Ähnliche Fotos vergleichen](docs/screenshot-compare.png)

Mit `C` (oder dem Knopf links neben dem Filter-Knopf) schaltet man den Vergleichsmodus ein und aus (die Wahl merkt sich der Browser).
Dann zeigt die Bühne das aktuelle Foto zusammen mit den ähnlichen Fotos als Kachelraster. `1`–`5`, `0` und die Sternknöpfe bewerten die
Kachel mit dem Akzentrahmen (nur sie ist aktiv; das Schild „Start“ markiert lediglich das Ausgangsfoto); danach wird die nächste offene Kachel aktiv. Sind alle bewertet, geht es zum nächsten Foto, das nicht in der
Gruppe ist (oder zum nächsten Ordner). `←` `→` oder Wischen und Anklicken wechseln die Kachel, die Leertaste überspringt die ganze Gruppe,
`U` macht die letzte Bewertung an Ort und Stelle rückgängig, `Esc` beendet den Modus. Videos erscheinen immer in der normalen Ansicht.

Jede Kachel zeigt auch die Qualität des Fotos: die **Auflösung in Megapixeln** und die **Dateigröße**; der größere Wert der Gruppe steht
fett (verglichen wird, wie es angezeigt wird, gleiche Zahlen sind also nie eine fett und eine nicht). Keine der beiden Zahlen misst die
Schärfe. Die Auflösung verrät Ausschnitte und verkleinerte Kopien (eine WhatsApp-Kopie neben dem Original). Bei gleicher Kamera und
Auflösung, etwa in einer Serie, bleibt nur die Dateigröße: eine größere Datei hat meist mehr Details behalten, aber ein verrauschtes Bild
ist auch größer, also als Hinweis nehmen und das Foto ansehen. Beim Darüberfahren erklärt ein Tooltip die Zahl.

Hineingezoomt (`+`) passen nicht mehr alle Kacheln auf den Bildschirm, sie werden zum Karussell, das man seitwärts wischt. Der Magnetknopf
über dem Raster (rechts) lässt es zurückfedern: nach links oder rechts wischen, um die Nachbarn anzusehen, loslassen, und die aktive Kachel
gleitet zurück in die Mitte. Passt alles auf den Bildschirm, ist der Knopf ausgegraut; die Wahl merkt sich der Browser.

„Ähnlich“ heißt: Immichs Suche (CLIP, `POST /search/smart`) nennt das Foto unter den 200 ähnlichsten der **ganzen** Mediathek (Immich liefert
keinen Ähnlichkeitswert, dieser Pool ist die Schwelle) **und** es wurde höchstens `SIMILAR_WINDOW_MINUTES` Minuten vor oder nach dem
aktuellen aufgenommen (Standard 15). Es braucht das Recht `asset.read`, das der Schlüssel ohnehin hat. Ohne Immich-Suche (maschinelles Lernen aus,
ältere Version) nimmt die App stattdessen die Serie im selben Ordner, deren Aufnahmen höchstens `SERIES_GAP_SECONDS` Sekunden auseinanderliegen
(Standard 10). `SIMILAR_MAX` (Standard 8) begrenzt die Gruppe samt dem aktuellen Foto. Wertebereiche: Fenster 1–1440 Minuten, Gruppe 2–16, Abstand 1–600 Sekunden.

## Filter

Der Knopf **Filter** (oder `F`) öffnet ein Panel; aktive Filter erscheinen als kurze Chips im Kopf (einzeln mit × entfernbar,
„Alle zurücksetzen“). Die Auswahl wird in Ihrer Sitzung auf dem Server gespeichert. Filter: Medientyp (Fotos / Videos / beides), Bewertung
(Auswahlliste: nur unbewertete = Standard / alle / **Revision** – beliebige Kombination aus 1–5 Sternen und abgelehnt anhaken, z. B. 4 + 5 Sterne, um schon bewertete Fotos noch einmal durchzugehen), Dateigröße von–bis in MB mit Schnellwahl
(< 1 MB, > 10 MB, > 100 MB), Aufnahmedatum von–bis, Kamera (Hersteller/Modell) und Ort (Land/Stadt) aus Immichs Suchvorschlägen,
Personen, Alben, Tags (Mehrfachauswahl), nur Favoriten, Dateiname enthält … Dazu der Schalter **Papierkorb** (Papierkorb-Ansicht, siehe oben).

Alles erledigt Immichs eigene Suche (`POST /search/metadata`, Dateigröße über `fileSizeInBytes`); die App holt die Treffer je
gewähltem Benutzer einmal (mit dessen Schlüssel, gecacht) und gruppiert sie nach Ordner. „Nächstes Bild“, Überspringen und
Pfeiltasten besuchen nur Treffer; die Nachbarbilder bleiben der volle Ordnerkontext (nicht passende leicht abgedimmt). Die
Ordnersuche zeigt nur Ordner mit Treffern (mit Anzahl), der Fortschritt bezieht sich auf die gefilterte Menge. Filter brauchen
**Immich 3.2 oder neuer**.

**Ordner ausschließen** (oben im Panel): beliebig viele Regeln, als Chips mit × entfernbar – ein Begriff (`Rebecca`) oder ein Muster
mit `*` (beliebige Zeichen) und `?` (ein Zeichen), z. B. `*/WhatsApp/*`, ohne Rücksicht auf Groß-/Kleinschreibung irgendwo im
Ordnerpfad. Passende Ordner fehlen in Ordnerliste, Navigation, Nachbarbildern, Vergleichsmodus und Fortschritt. Die Regeln werden
**pro Immich-Benutzer** (der angemeldete) in `excludes.json` im Datenverzeichnis gespeichert, überstehen das Abmelden und bleiben bei
„Alle zurücksetzen“ erhalten. Sie brauchen keine Immich-Suche und funktionieren mit jeder Immich-Version.

## Videos

Videos lassen sich in der App abspielen und bewerten. `K` oder ein Klick startet die Wiedergabe (nie automatisch, also kein
unerwarteter Ton); die Leertaste bleibt „Überspringen“, `←` `→` blättern weiter, `J`/`L` spulen 10 Sekunden. Beim Bewerten oder
Weiterblättern wird das Video gestoppt und die Verbindung geschlossen. Der Server reicht Immichs transkodierte Fassung
(`GET /assets/{id}/video/playback`) mit dem Schlüssel des Besitzers in Blöcken und mit Range-Unterstützung durch (Spulen geht);
nichts wird gespeichert. Nötiges Recht ist `asset.view` – das hat der Schlüssel ohnehin und wird beim Start geprüft.

## Wichtig

- Die Bewertung wird in Immich gespeichert (`PUT /assets/{id}`). Immich kann bei **externen Bibliotheken** zusätzlich eine
  `.xmp`-Sidecar-Datei neben das Original schreiben (Sidecar-Job) – bitte vorher prüfen, ob das gewünscht ist.
- Die App kann nichts löschen (keine Löschrechte nötig). Gelöscht wird später in Immich selbst.
- **Sicherheit:** Jede Person meldet sich mit ihrem eigenen Immich-Schlüssel an. Der Schlüssel liegt **nur auf dem Server**
  (`sessions.json` im Datenverzeichnis, Rechte 0600; der Browser bekommt nur ein signiertes Sitzungs-Cookie; die Sitzung verlängert sich bei jeder Nutzung, man bleibt also angemeldet, auch nach dem Schließen des Browsers), wird nie
  protokolliert und beim Abmelden gelöscht; in Immich lässt er sich jederzeit widerrufen. Alles, was der Server zwischenspeichert,
  ist je Immich-Benutzer getrennt; Fotos fremder Konten sind nicht erreichbar. Von außen nur hinter HTTPS-Reverse-Proxy
  erreichbar machen; das Datenverzeichnis (mit den Schlüsseln) nicht in Backups. Bremse gegen Raten, CSRF-Schutz.
  Details in [SECURITY.md](SECURITY.md).
- Getestet mit Immich 3.4.x. Weitere Grenzen: siehe „Known limits“ in der englischen README.

Lizenz: [MIT](LICENSE). Nicht mit dem Immich-Projekt verbunden; *Immich* ist eine Marke der jeweiligen Inhaber.
