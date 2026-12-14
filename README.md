# Äänitalkoot

**Kutsukokeilu, allekirjoittamaton kehitysversio.** Windowsin GPU-ajoa ei ole varmennettu laitteella.

[Lataa Windows-asentaja (26 Mt)](https://github.com/spjass/rhm-voice-contributor/raw/refs/heads/main/downloads/Aanitalkoot-Setup.exe) · [Asentajan lähdekoodi](downloads/rhm-voice-contributor-source.zip) · [SHA-256-tarkistussummat](downloads/Aanitalkoot-SHA256SUMS.txt)

Paikallinen testi tarvitsee luvallisen synteettisen ääninäytteen. Näytettä ei jaeta tässä repossa. Äänitalkoisiin osallistuminen edellyttää erillistä kutsua ja käytössä olevaa palvelinta.

## Asennus

1. Avaa `Aanitalkoot-Setup.exe` 64-bittisessä Windowsissa. Valitse NVIDIA tai kokeellinen AMD Radeon. Jos Python 3.12 x64 puuttuu, asennus pyytää luvan sen asentamiseen. Käytä ajantasaista GPU-ajuria. Ohjelmistot ja puhemalli vaativat useita gigatavuja levytilaa ja toimivan verkkoyhteyden.
2. Avaa Käynnistä-valikon kohdasta **RHM Äänitalkoot** ensin **Testaa näytönohjain**. Valitse hyväksytty synteettinen WAV-ääninäyte. Kaksi paikallista koeottoa tallentuu erilliseen koe-kansioon. Testi ei tarvitse laiteavainta eikä lähetä ottoja.
3. Käynnistä **Äänitalkoot** samasta valikosta. Varsinaiseen jonoon tarvitaan palvelimen osoite, laiteavain ja luvallinen ääninäyte. Ohjelma ei vaihda CPU-laskentaan GPU:n puuttuessa.

## Poistaminen

Sulje sovellus myös ilmaisinalueelta ja lopeta mahdollinen näytönohjaintesti. Valitse Käynnistä-valikosta **RHM Äänitalkoot → Poista Äänitalkoot** ja vahvista poisto. Voit myös valita Windowsin asetuksista **Sovellukset → Asennetut sovellukset → RHM Äänitalkoot → Poista**.

Poisto poistaa sovelluksen, sen oman Python-ympäristön ja ladatun puhemallin. Windowsin Python-asennus, koeäänitteet, oma WAV-näytteesi ja laskurit säilyvät. Sulje laiteavain pelin kautta, jos et jatka osallistumista.

Lähdekoodista asentamiseen voi käyttää myös `Install.cmd`-komentoa, jos koneella on valmiiksi Python 3.12 x64, Tkinter ja Python-käynnistin. Tällöin `Test.cmd` ja `Start.cmd` avataan lähdekansiosta.

Radeon edellyttää Windows 11:tä ja [AMD:n tukemaa laitetta](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/compatibility/compatibilityrad/windows/windows_compatibility.html). Asennus käyttää [ROCm 7.2.1:n Windows-paketteja](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installrad/windows/install-pytorch.html). PyTorchin laitetuki ei takaa mallin kaikkien laskutoimitusten toimivuutta. Älä jaa mallin ääninäytettä ilman jakeluoikeutta. Vastaanottaja voi käyttää kopiota muuhunkin äänentuotantoon.

Kutsuttujen osallistujien Windows-kokeilu tuottaa Retro Hockey Managerin selostusta. Osallistuminen on vapaaehtoista. Näytönohjaimen käyttö voi kasvattaa sähkölaskua, lämmittää konetta ja hidastaa muita sovelluksia. Käytä omaa konettasi tai pyydä koneen omistajalta lupa.

## Osallistuminen

Kirjaudu peliin ja avaa oman pelipalvelimesi /voice-contributor. Lunasta ylläpitäjän kertakutsu 24 tunnin sisällä. Kopioi kahdeksan tuntia voimassa oleva avain sovellukseen ja anna palvelimen HTTPS-osoite ilman polkua. Uusi avain samalla sivulla tarvittaessa. Se sulkee vanhan avaimen. Älä jaa avainta. Valitse pelin käyttöön hyväksytty synteettinen WAV-näyte. Näyte pysyy koneella, mutta syntyvä puhe voi kuulostaa samalta. Älä käytä toisen ihmisen ääntä.

Vahvista suostumus joka ajokerralla. Oletusarvoisesti työ alkaa verkkovirralla, kun hiirtä ja näppäimistöä ei ole käytetty viiteen minuuttiin. Peliohjain ja videoiden katselu eivät välttämättä katkaise tätä aikaa. Valitse tarvittaessa Tauko. Malli voi jäädä näytönohjaimen muistiin tauolla. Lopeta päättää ajon ja hylkää lähettämättömän tuloksen. Jo alkanut lähetys voi valmistua. Ohjelma ei asenna käynnistyspalvelua.

Palvelin vastaanottaa laiteavaimen, tehtävän ja varauksen tunnisteet sekä äänen. Palvelin voi nähdä IP-osoitteesi. Ylläpitäjä voi tarkistaa otot ja valita niitä kaupalliseen peliin. Sulkeminen ei poista aiemmin lähetettyjä ottoja. Sulje kadonnut avain heti pelin /voice-contributor-sivulta. Ylläpitäjä näkee osallistujatunnisteen, otot sekä tarkistustulokset. Palvelin vertaa puhetta tehtävän tekstiin ja äänen sointia synteettiseen vertailunäytteeseen.

## Laskurit ja ilmaisinalue

**Luotu yhteensä** laskee onnistuneesti muodostetut jonon äänitteet myös lähetyksen epäonnistuessa. **Tällä ajolla** alkaa nollasta aina kun painat Käynnistä. **Lähetetty yhteensä** kasvaa palvelimen kuitatessa oton tarkistusjonoon. Paikallinen näytönohjaintesti ei vaikuta laskureihin. Kokonaismäärät säilyvät käyttäjäkohtaisesti tiedostossa `%LOCALAPPDATA%\RHM-Aanitalkoot\counts.sqlite`. Tiedosto ei sisällä laiteavaimia, tekstejä tai ääniä.

**Piilota ilmaisinalueelle** jättää ajon käyntiin. Napsauta aaltokuvaketta avataksesi ikkunan tai käytä oikean painikkeen valikkoa taukoon, jatkamiseen tai sulkemiseen. Kuvake voi löytyä Windowsin piilotettujen kuvakkeiden nuolen alta. Ikkunan rastista sovellus sulkeutuu kokonaan.

## Asentajan rakentaminen

Käytä NSIS 3.13:a ja sijoita [Pythonin virallinen x64-asentaja](https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe) polkuun `build/python.exe`. Tarkista ennen käännöstä SHA-256 `67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb`. Suorita tästä hakemistosta `python build.py`. Tuloksena on `build/Aanitalkoot-Setup.exe`. Tarkista Windowsissa asennus, koeajo, piilotus, palautus ja poisto ennen jakelua.

## Rajapinta ja rajaukset

Windows-sovellus lähettää HTTPS POST -pyynnöt polkuun `/api/voice-contributor`. Avainta käytetään vain Authorization-otsikossa. Työpyyntö `{"action":"claim"}` palauttaa yhden tehtävän tai tyhjän vastauksen `{"task":null}`. Vastaus sisältää tekstiä ja synteesiasetuksia. Asiakas ei suorita palvelimen antamaa ohjelmakoodia. Varauksen kesto on kymmenen minuuttia. Palautuksessa ovat kentät `action` (submit), `id`, `lease` ja `pcm` (base64, mono 24 kHz, s16le, 0,2–20 s). Palvelimen kuittaus kertoo vastaanotosta. Julkaisu edellyttää erillistä tarkistusta. Virhe 401 edellyttää avaimen tarkistusta, 409 hylättyä ottoa ei lähetetä uudelleen, 429 tarkoittaa pyyntörajoitusta.

Tämän asiakasohjelman lähdekoodi on MIT-lisensoitu. Pelipalvelu, ääninäytteet ja repliikit eivät sisälly lisenssiin. Katso `THIRD_PARTY.md`. Älä liitä laiteavaimia, yksityisiä äänitteitä tai tehtäviä julkisiin virheraportteihin.
