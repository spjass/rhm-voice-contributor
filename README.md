# RHM Äänitalkoot

Sovellus tuottaa Retro Hockey Managerin selostusta vapaaehtoisten näytönohjaimilla. Ensiasennuspaketeissa ei ole käyttöjärjestelmän koodiallekirjoitusta. Sovelluksen sisäiset päivitykset tarkistetaan erillisellä allekirjoituksella. Asennus lataa Python-riippuvuudet ja VoxCPM2-mallin verkosta. Varaa useita gigatavuja levytilaa ja pidä kone verkkovirralla. Sovellus ei siirry automaattisesti CPU-ajoon.

| Järjestelmä | Paketti | Laskenta |
| --- | --- | --- |
| Windows x64 | [Asentaja](https://raw.githubusercontent.com/spjass/rhm-voice-contributor/main/downloads/Aanitalkoot-Setup.exe) | NVIDIA CUDA 12.6 tai kokeellinen AMD ROCm |
| macOS, Apple Silicon | [Mac ZIP](https://raw.githubusercontent.com/spjass/rhm-voice-contributor/main/downloads/Aanitalkoot-macOS-arm64.zip) | Apple Metal / MPS |
| Linux x86_64, graafinen työpöytä | [Linux tar.gz](https://raw.githubusercontent.com/spjass/rhm-voice-contributor/main/downloads/Aanitalkoot-Linux-x86_64.tar.gz) | NVIDIA CUDA 12.6 |

[Lähdekoodi](https://raw.githubusercontent.com/spjass/rhm-voice-contributor/main/downloads/rhm-voice-contributor-source.zip) · [SHA-256](https://raw.githubusercontent.com/spjass/rhm-voice-contributor/main/downloads/Aanitalkoot-SHA256SUMS.txt)

Äänitys ja lähetys on testattu Apple Silicon -Macilla. Windowsin ja Linuxin GPU-ajoa sekä poistoa ei ole vielä varmennettu oikeilla kohdelaitteilla. Intel-Mac, Linux ARM, Linux Radeon ja pelkkä CPU eivät kuulu näihin paketteihin.

[Kehittäjän ja katselmoijan opas](CONTRIBUTING.md) kertoo, mistä kirjautuminen, äänen generointi ja tiedonsiirto löytyvät sekä miten muutokset voi testata ilman puhemallia.

## Päivittäminen

**Onko sinulla jo Äänitalkoot?** Jos ikkunassa ei vielä ole **Päivitykset**-välilehteä, asenna uusin versio kerran käsin. Sulje ensin sovellus kokonaan, myös Windowsin ilmaisinalueelta. Jätä vanha asennus paikalleen, jotta puhemalli säilyy.

- **Windows** – Aja yllä oleva asentaja nykyisen asennuksen päälle. Valitse sama näytönohjain kuin aiemmin.
- **macOS** – Pura ZIP erilliseen kansioon. Kopioi sen `Aanitalkoot`-kansion sisältö vanhaan sovelluskansioon korvaten samannimiset tiedostot. Säilytä vanha kansio sekä sen `.venv` ja `models`. Avaa vanhassa kansiossa **Asenna.command** ja sen jälkeen **Kaynnista.command**.
- **Linux** – Pura tar.gz vanhan `Aanitalkoot`-kansion yläkansiossa. Suorita sovelluskansiossa `sh aanitalkoot.sh install` ja `sh aanitalkoot.sh start`.

Asentaja tarkistaa riippuvuudet ja mallin sekä voi ladata puuttuvia tiedostoja. Tarkista käynnistyksen jälkeen versionumero **Päivitykset**-välilehdeltä.

### Sovelluksen sisäiset päivitykset

Sovellus tarkistaa käynnistyessään GitHubista, onko uudempi versio saatavilla. **Päivitykset** näyttää versionumeron ja muutokset. Voit tarkistaa tilanteen itse valitsemalla **Tarkista päivitykset**.

**Asenna päivitykset automaattisesti** on oletuksena päällä. Sovellus odottaa 30 sekuntia ennen latausta. Jos ajo on käynnissä tai tauolla, päivitys odottaa, että valitset **Lopeta**. Voit poistaa automaattiasennuksen käytöstä ja valita **Päivitä nyt** itsellesi sopivalla hetkellä. Tällöinkin päivitys odottaa ajon ja uloskirjautumisen päättymistä.

Sovellus tarkistaa julkaisun Ed25519-allekirjoituksen, lataa vain muuttuneet ohjelmatiedostot ja tarkistaa niiden SHA-256-tiivisteet. Ohjelma avautuu päivityksen jälkeen uudelleen. Tämä asetus koskee käynnistetyn työn uudelleenyrityksiä. Kirjautuminen, tallennetut resurssirajat, historia ja puhemalli säilyvät.

Jos palvelin vaatii uudemman version, vanhalla versiolla ei voi hakea uusia tehtäviä. Automaattiasennuksen voi edelleen poistaa käytöstä. Valitse silloin **Päivitykset → Tarkista päivitykset → Päivitä nyt**. Versiot 1.1.0 ja sitä vanhemmat saattavat näyttää yleisen yhteysvirheen. Jos päivitys ei onnistu, asenna uusin paketti. Jos uusi versio ei saa ikkunaa käyntiin 45 sekunnissa, käynnistin palauttaa aiemman version. Sama epäonnistunut versio vaatii käsin tehdyn uuden yrityksen. Versiot ja päivitysvalinta ovat asennuskansion hakemistossa `.aanitalkoot-updates`, jonka sovelluksen poisto siivoaa.

Sisäiset päivitykset koskevat asennuspaketista käynnistettyä sovellusta. Käynnistimen, Python-ympäristön, mallin tai itse päivitysmekanismin muutokset voivat vaatia uuden asennuspaketin. Lähdekoodista käynnistetty versio päivitetään käsin.

## Hallitse laitteita

Valitse työpöytäsovelluksesta **Hallitse laitteita** tai pelistä **Asetukset → Äänitalkoot → Hallitse laitteita**. [Laitehallinta](https://retrohockeymanager.net/voice-contributor) avautuu selaimeen. Kirjaudu samalla RHM-tilillä kuin sovelluksessa. Voit katkaista yksittäisen laitteen yhteyden. Sivun avaaminen ei yhdistä uutta laitetta.

## Käynnistä yhdellä painalluksella

Avaa Äänitalkoot. Valitse ensimmäisellä kerralla **Kirjaudu selaimessa**. Paina kirjautumisen jälkeen **Hyväksy ja käynnistä**, kun haluat osallistua talkoisiin. Ylläpitäjä valitsee lisäksi jonon. Kirjautuminen tapahtuu osoitteessa [retrohockeymanager.net](https://retrohockeymanager.net/voice-contributor).

**Aiemman testiversion käyttäjä** — Kirjaudu vanhasta versiosta ulos ennen päivitystä, jos se on vielä käytössä. Tuotantoversio pyytää uuden kirjautumisen. Vanhaa avainta ei lähetetä tuotantoon. Uusi kirjautuminen korvaa sen paikallisesti.

**Yritä automaattisesti uudelleen, jos generointi keskeytyy** on pois päältä aina sovelluksen avautuessa. Tämä asetus koskee käynnistetyn työn uudelleenyrityksiä. Kun valitset uudelleenyrityksen, tilapäisen synteesivirheen jälkeen sovellus odottaa minuutin, tarkistaa ajoehdot ja hakee tehtävän uudelleen. Yhteyskatkoissa odotus on 5–60 sekuntia. Jos palvelin ilmoittaa pyyntörajan täyttymisestä (HTTP 429), sovellus odottaa palvelimen ilmoittaman ajan ja yrittää samaa pyyntöä uudelleen myös ilman tätä valintaa. Valmis ääni säilyy lähetyksen ajan. Ilman odotusaikaa sovellus odottaa minuutin. **Lopeta** keskeyttää odotuksen. Tyhjän jonon odotus jatkuu kummallakin asetuksella. Tauko, Lopeta, käyttöoikeuden menetys ja talkoiden päättäminen estävät automaattisen jatkamisen. Suljettu tai kaatunut sovellus täytyy avata itse.

Ensimmäisellä kerralla kirjaudu selaimessa RHM-käyttäjätunnuksella ja salasanalla. Jos olet jo kirjautunut, vahvista tili. Kutsukoodia ei tarvita. Selaimen on oltava samalla koneella ja sallittava paluu paikalliseen osoitteeseen 127.0.0.1. Jos käytät vain kertakirjautumista, kirjaudu ensin peliin oletusselaimessa. Palaa sovellukseen kirjautumisen jälkeen.

Seuraavilla kerroilla sovellus tarkistaa tallennetun kirjautumisen avattaessa. Sovellus hakee Kalervon näytteen ja seuraavan tekstin automaattisesti. Tyhjä jono tarkistetaan minuutin välein. Normaalissa käytössä et tarvitse omaa WAV-tiedostoa.

## Tietosuoja ja resurssit

[Tietosuojaseloste](TIETOSUOJA.md) on luettavissa myös sovelluksessa. Resurssitietoja, edes GPU:n mallia, ei lähetetä RHM:lle.

Yleiskatsaus näyttää yhteisen jonon tilanteen talkooajon aikana. Prosentti kertoo, kuinka suuresta osasta tehtäviä palvelin on vastaanottanut oton. Varatut tehtävät lasketaan keskeneräisiksi. Hylätty tai eristetty otto palauttaa tehtävän puuttuvien määrään. Tilanne tarkistetaan ajon aikana noin 15 sekunnin välein. Pitkä otto voi viivästyttää päivitystä.

Valitse **Resurssit**-välilehdeltä profiili tai säädä rajoja liukusäätimillä ja paina **Tallenna asetukset**. Profiilit säätävät GPU:n työaikatavoitetta ja CPU-säiemäärää. Levytilaraja pysyy samana profiilia vaihdettaessa. Rajat vaikuttavat tuleviin ottoihin. GPU-säädin lisää taukoja, eikä rajoita hetkellistä kuormaa. CPU-raja koskee PyTorchin sisäisiä säikeitä, GPU-muistiraja sen omaa varaajaa. Jo varattu muisti voi vapautua vasta työn päättyessä.

**Levytilan enimmäiskäyttö** on 6–100 Gt. Uuden asennuksen oletus on 10 Gt. Raja kattaa puhemallin (noin 4,96 Gt), paikalliset koeäänitteet, väliaikaisen näytteen ja sovelluksen käyttäjätiedot, myös mittaushistorian. Jonon äänitteet lähetetään muistista. Työ ja historian tallennus odottavat, jos seuraavalle kirjoitukselle ei jää 6 Mt työvaraa. Sovellus ei varaa tilaa etukäteen eikä poista tiedostoja, vaikka laskisit rajaa alle nykyisen käytön. Raja ei koske asennuspaketteja, Python-ympäristöä eikä järjestelmän omia välimuisteja.

Historia säilyttää 30 vrk paikallisia mittauksia. Valitse mittari ja aikaväli, osoita kuvaajaa nähdäksesi arvot. Windowsissa Radeonin käyttöaste on malliprosessin kuormitetuimman GPU-moottorin lukema. Mittaus alkaa kahden näytteen jälkeen, jos Windowsin laskurit ovat saatavilla. GPU-teho ja lämpötila edellyttävät yhteensopivaa NVIDIA-ajuria ja nvidia-smi-työkalua. Macilla käytetään saatavilla olevaa GPU-lukemaa ja jaettua muistia. Puuttuva lukema näkyy viivana. Energia-arvio koskee vain mitattua GPU-tehoa generoinnin aikana.

## macOS

1. Käytä Apple Silicon -konetta, ajantasaista macOS:ää ja [python.orgin](https://www.python.org/downloads/macos/) Python 3.12- tai 3.11-asennusta, jossa on Tk. Käytä natiivia arm64-Pythonia. Asenna tarvittaessa myös FFmpeg, esimerkiksi Homebrew-komennolla `brew install ffmpeg`.
2. Pura ZIP ja siirrä **Aanitalkoot** omaan lopulliseen kansioonsa ennen asennusta. Avaa **Asenna.command** ja vahvista lataus kirjaimella **k**. Odota Valmis-ilmoitusta.
3. Avaa **Kaynnista.command**. Pidä pääteikkuna auki ajon ajan. Jos .command-tiedostot eivät käynnisty, tarkista paketin alkuperä ja käytä alla olevia päätekomentoja puretussa kansiossa.
4. Poista asennus avaamalla **Poista.command**. Katso [poisto-ohje](#poistaminen).

## Linux

1. Käytä x86_64-työpöytää, CUDA 12.6 -yhteensopivaa NVIDIA-ajuria ja Pythonia 3.11 tai 3.12. Tarkista että `nvidia-smi` tunnistaa kortin. Esimerkiksi Ubuntu 24.04:ssä asenna tarvittavat työkalut komennolla `sudo apt install python3 python3-venv python3-tk ffmpeg libsndfile1 gnome-keyring xprintidle`. Pysyvä kirjautuminen tarvitsee avoimen Secret Service -avainnipun.
2. Pura arkisto omaan lopulliseen kansioonsa komennolla `tar -xzf Aanitalkoot-Linux-x86_64.tar.gz` ja siirry sinne komennolla `cd Aanitalkoot`. Käytä tavallista käyttäjätiliä.
3. Suorita alla olevat komennot yksi kerrallaan. Vastaa asennuskysymykseen **k**.
4. Viiden minuutin automaattitauko on käytettävissä X11-istunnossa, jos xprintidle on asennettu. Waylandissa laskenta jatkuu myös konetta käytettäessä. Jos pöytäkone ei raportoi verkkovirtaa ja ajo jää tauolle, tarkista virtalähde ja poista tarvittaessa valinta **Vain verkkovirralla**.
5. Poista asennus komennolla `sh aanitalkoot.sh uninstall`. Katso [poisto-ohje](#poistaminen).

### Macin ja Linuxin päätekomennot

```sh
sh aanitalkoot.sh install
sh aanitalkoot.sh start
```

Asennus tarvitaan vain kerran. Asennuskansion siirtäminen voi rikkoa virtuaaliympäristön. Macilla ja Linuxissa **Pienennä** jättää sovelluksen käyntiin. Ikkunan sulkeminen lopettaa ajon.

## Windows

1. Avaa `Aanitalkoot-Setup.exe` 64-bittisessä Windowsissa. Valitse NVIDIA tai kokeellinen AMD Radeon. Jos Python 3.12 x64 puuttuu, asennus pyytää luvan sen asentamiseen. Käytä ajantasaista GPU-ajuria. Ohjelmistot ja puhemalli vaativat useita gigatavuja levytilaa ja toimivan verkkoyhteyden.
2. Avaa Käynnistä-valikosta **RHM Äänitalkoot → Äänitalkoot**, kirjaudu ja paina **Hyväksy ja käynnistä**.

### AMD Radeon Windowsissa (kokeellinen)

Käytä Windows 11:tä ja yhteensopivaa AMD-ajuria. Windows 10:n Radeon-tukea ei ole varmennettu.
Lataa uusi asentaja, jos aiempi asennus pysähtyi ROCm-lataukseen. Sovelluksen päivitys ei muuta asentajaa.

- **AMD Radeon – automaattinen** tunnistaa Windowsin ajuritiedoista RX 6800-, 6900- ja 6950 XT -sarjan pöytäkortteja. Muilla korteilla käytetään [ROCm 7.2.1:n Windows-paketteja](https://rocm.docs.amd.com/projects/radeon-ryzen/en/docs-7.2.1/docs/compatibility/compatibilityrad/windows/windows_compatibility.html).
- **AMD RX 6800 / 6900 / 6950 XT – gfx1030** sopii RX 6800 XT:n testaamiseen suoraan. Asentaja hakee [AMD:n pakettihakemistosta](https://stable.repo.amd.com/rocm/whl-next/) ROCm 10.2.0:n, PyTorch 2.14:n ja gfx1030-kirjastot sovelluksen omaan Python-ympäristöön. PyTorchia ei tarvitse asentaa etukäteen.
- **gfx1030 – kopioi SDK** on valinnainen. Valitse vain oma luotettu Python-ympäristösi tai sen `Lib\site-packages`-kansio. Asentaja tarkistaa pipillä asennettujen ROCm 10.2.0 -pakettien (core, libraries ja device-gfx1030) tiedostot niiden omia tarkistussummia vasten ja kopioi ne erilliseen ympäristöön. Alkuperäinen ympäristö säilyy koskemattomana. Pelkkä järjestelmän HIP SDK tai eri versio ei riitä kopiointiin. Jos kopiointi ei onnistu, asentaja hakee puuttuvat paketit AMD:ltä. PyTorch asennetaan aina sovelluksen omaan ympäristöön.

Asentaja tarkistaa PyTorchin oletuslaitteen ja suorittaa matriisilaskun ennen mallin latausta.
Gfx1030 käyttää mallissa 32-bittisiä liukulukuja, joten muistia kuluu enemmän.
Laskentatesti ei takaa koko puhemallin toimivuutta. Kokeile asennuksen jälkeen Käynnistä-valikon **Testaa näytönohjain** -toimintoa.

### Jos Windows-asennus epäonnistuu

Lataa uusin asentaja ja käynnistä se uudelleen. Versiosta 1.1.2 alkaen
asentaja näyttää keskeytyneen vaiheen ja saatavilla olevan virhekoodin.
Avaa viimeisimmän yrityksen loki painamalla Win + R ja kirjoittamalla
`%LOCALAPPDATA%\RHM-Aanitalkoot\asennus.log`. Ota viimeiset rivit talteen
ennen uutta asennusta. Sovelluksen sisäinen päivitys ei vaihda ladattua asentajaa.

Jos Windows estää asentajan käynnistyksen, uutta lokia ei synny.
Tarkista, löytyykö tiedosto edelleen latauskansiosta, onko sinulla oikeus
avata se ja näkyykö Windowsin suojaushistoriassa tapahtumaa samalta ajalta.

### Jos mallin lataus keskeytyy Windowsissa

Avaa **Päivitykset** ja tarkista, että käytössäsi on vähintään versio 1.1.0. Jos käytössä on vanhempi versio, valitse **Tarkista päivitykset** ja **Päivitä nyt** ennen ajon aloittamista.

Windowsissa NVIDIA-korteilla malli ladataan osissa. Työjonon puhemalli toimii erillisessä prosessissa. Jos se sulkeutuu, sovellus näyttää viimeisen vaiheen sekä virhetyypin tai prosessin lopetuskoodin. Kirjoita molemmat muistiin mahdollista virheraporttia varten. Käynnissä olevan latauksen voi keskeyttää valitsemalla **Lopeta**. Jos sovellus ilmoittaa GPU-muistin loppuneen, tarkista **Resurssit**-välilehden GPU-muistiraja ja sulje muita näytönohjainta käyttäviä ohjelmia. Malliprosessin virheitä ja resurssitietoja ei lähetetä RHM:lle.

## Poistaminen

1. Valitse **Lopeta** ja odota työn päättymistä. Valitse **Kirjaudu ulos** verkkoyhteyden ollessa käytössä, jotta myös palvelimen laiteyhteys sulkeutuu. Sulje sovellus, myös Windowsin ilmaisinalueelta, sekä mahdollinen GPU-testi. Siirrä säilytettävät koeäänet muualle.
2. **Windows** — Asetukset → Sovellukset → Asennetut sovellukset → RHM Äänitalkoot → Poista. Vaihtoehtoisesti avaa Käynnistä-valikosta **Poista Äänitalkoot**.
3. **Mac** — Avaa asennuskansion **Poista.command** ja kirjoita `POISTA`.
4. **Linux** — Suorita asennuskansiossa `sh aanitalkoot.sh uninstall` ja kirjoita `POISTA`.

Poisto koskee tämän käyttöjärjestelmäkäyttäjän paikallista kirjautumista ja dataa kaikista saman käyttäjän Äänitalkoot-asennuksista sekä valitun asennuksen omaa mallia, Python-ympäristöä ja koeottoja. Käyttäjän omat WAV-tiedostot, erilliset asennukset, ladatut asennuspaketit, järjestelmän Python, jaetut välimuistit, varmuuskopiot ja jo lähetetyt äänet säilyvät. Pelkkä paikallinen poisto ei peruuta palvelinyhteyttä. Voit sulkea sen pelin /voice-contributor-sivulla.

Tarkista, että asennuksesta poistuivat `models/<malliversio>`, `.venv` ja koeotot. Käyttäjäkansion sijainti on [tietosuojaselosteessa](TIETOSUOJA.md). Tarkista ettei siellä ole asetuksia, tietokantoja tai näytettä. Kirjautumisen nimi avainnipussa on `RHM-Aanitalkoot/device-v1`. Jos poisto keskeytyy, avaa avainnippu ja yritä uudelleen ennen käsin poistamista. Windowsin poistotoiminto tarvitsee asennetun Python 3.12:n. Macin ja Linuxin poisto edellyttää toimivaa sovelluksen Python-ympäristöä. Vanhemmissa paketeissa näitä poistotoimintoja ei välttämättä ole.

### Windowsin lähdekoodiasennus

Lähdekoodista asentamiseen voi käyttää myös `Install.cmd`-komentoa, jos koneella on valmiiksi Python 3.12 x64, Tkinter ja Python-käynnistin. Tällöin `Test.cmd` ja `Start.cmd` avataan lähdekansiosta.

Älä jaa mallin ääninäytettä ilman jakeluoikeutta. Vastaanottaja voi käyttää kopiota muuhunkin äänentuotantoon.

## Osallistuminen

Äänitalkoot tuottaa Retro Hockey Managerin selostusta. Osallistuminen on vapaaehtoista. Näytönohjaimen käyttö voi kasvattaa sähkölaskua, lämmittää konetta ja hidastaa muita sovelluksia. Käytä omaa konettasi tai pyydä koneen omistajalta lupa.

Versiosta 1.1.1 alkaen Windows näyttää malliprosessin ilmoittaman virheen. Kun automaattinen uudelleenyritys on valittu, sovellus käynnistää kesken generoinnin sulkeutuneen malliprosessin uudelleen viiden sekunnin kuluttua ja pienentää usean äänitteen erää. Jos virhe toistuu heti, seuraava yritys odottaa minuutin.

Palvelin tauottaa äänitykset viisi minuuttia ennen kokoonpanojen lukitusta. Käynnissä ollut ajo jatkuu automaattisesti viisi minuuttia viimeisen ottelun päättymisen jälkeen, kun muutkin ajoehdot täyttyvät. Ottelutauko toimii myös ilman virheiden automaattista uudelleenyritystä.

### Samanaikaiset äänitykset

Valitse **Resurssit → Samanaikaiset äänitykset** ja paina **Tallenna asetukset**. Muutos koskee seuraavaa erää. **Auto** aloittaa yhdestä ja kokeilee suurempia eriä (2, 4, 8, 16, 24 ja 32). Se vertaa tuotetun äänen kestoa laskenta-aikaan erikseen nimille ja lauseille. Jos nopeus ei parane vähintään 3 %, sovellus palaa edelliseen kokoon. Voit valita enimmäismäärän itse 256:een asti. Kokeile ensin 16, 24 ja 32, sitten kokeellisia kokoja 64, 128, 192 ja 256. Seuraa viimeisintä eräkokoa, GPU-muistia ja lähetettyjä ottoja tunnissa. Pidemmät tekstit voivat vaatia pienemmän erän. Jos yksittäinen otto ei läpäise paikallista äänitarkistusta, kelvolliset otot lähetetään ja vain viallinen otto uusitaan. Jos koko erä epäonnistuu, sovellus yrittää pienemmällä erällä. Yksittäisen oton virheessä noudatetaan automaattisen uudelleenyrityksen asetusta.

Yhteisessä talkoojonossa sovellus käyttää sekä lauseisiin että nimiin 12 diffuusioaskelta. Aiemmat tallenteet säilyvät ennallaan.

### Ylläpitäjän omat generoinnit

Jonovalinta ja etägenerointilupa näkyvät vain, kun palvelin on vahvistanut ylläpito-oikeuden.

1. Kirjaudu samalla ylläpitäjätilillä kuin Selostusstudioon. Valitse käyttörajat ja **Salli omat etägeneroinnit** jokaisella haluamallasi laitteella.
2. Jätä sovellus auki. Valmius jatkuu myös seuraavalla avauskerralla. Tavallista jonoajoa ei tarvitse käynnistää.
3. Valitse Äänilaboratoriossa oma kone tai vapaa oma laite ja tilaa otot. Valmiudessa sovellus tarkistaa omat työt viiden sekunnin välein. Mallin lataus ja synteesi vievät lisäaikaa. Kun työt loppuvat, sovellus vapauttaa mallin.

**Tauko** keskeyttää työnhaun. **Lopeta ja peru etälupa** poistaa tällä laitteella annetun luvan. Myös ottelutauot ja valitut käyttörajat koskevat etägenerointia. Suljettu sovellus ei ota töitä vastaan.

Manuaalisessa ajossa **Vain omat generoinnit (ylläpitäjä)** hakee Äänilaboratorion ottoja, luonnosten koeottoja ja yksityisiä uusintaottoja. **Yhteinen jono ja omat otot** hakee ensin omat työt ja sitten yhteisen jonon töitä. Julkaistun repliikin laitteelle kohdistettu yhteisen jonon työ vaatii jälkimmäisen valinnan.

### Rinnakkaiset otot

Sama puhemalli käsittelee useita tekstejä kerralla. Valitsemasi määrä on samanaikaisten ottojen yläraja. Kun lyhyt otto valmistuu, se siirtyy lähetysjonoon ja vapautuneelle paikalle voi tulla seuraava saman tyypin tehtävä. Keskeneräiset otot jatkavat siitä, mihin ne jäivät. Sovellus voi lähettää enintään neljä ottoa samanaikaisesti ja hakea seuraavia tehtäviä omassa taustasäikeessään. Esimerkiksi 128 otoksen erällä toiset 128 tehtävää voivat odottaa vuoroaan. Täysi 256 otoksen erä käyttää koko varausikkunan. Palvelin sallii 240 pyyntöä minuutissa sekä tilille että IP-osoitteelle. Sovellus jättää hieman pelivaraa ja lähettää enintään 232 pyyntöä 61 sekunnissa. Mukana ovat myös kirjautuminen, avaimen uusiminen ja tilakyselyt. Laskuri säilyy, kun pysäytät ja käynnistät ajon saman sovellusistunnon aikana. Palvelimen ilmoittama odotusaika koskee kaikkia lähetyksiä ja tehtävähakuja. Usean laitteen käyttö voi silti aiheuttaa palvelimen määräämän tauon.

Yleiskatsaus näyttää ajon aikana generointiin ja lähetykseen kuluneen ajan sekä ajan, jonka generointi odotti tehtävähakua tai lähetyskapasiteettia. Päällekkäiset lähetykset lasketaan kerran. Verkon odotus voi sisältää palvelimen käsittelyä ja uudelleenyrityksiä. Ajat voivat olla päällekkäisiä. Ne nollautuvat, kun käynnistät uuden ajon.

Palvelimen tuki, tilin varausraja ja saatavilla olevat tehtävät vaikuttavat todelliseen eräkokoon. Vanha palvelin antaa yhden tehtävän kerrallaan.

Yleiskatsauksen **Äänitteitä/h** näyttää tällä ajolla tuotettujen äänitteiden tuntikeskiarvon. Aika alkaa käynnistyspainalluksesta ja sisältää lataukset ja tauot. Lähetykset lasketaan erikseen.

### Kirjautuminen ja laiteavain

Sovellus tallentaa vaihtuvan uusimisavaimen käyttöjärjestelmän avainnippuun (Windows Credential Manager, macOS Keychain tai Linux Secret Service). Tarvitset uuden vahvistuksen 90 päivän käyttötauon jälkeen. Valitse **Lopeta** ja sitten **Kirjaudu ulos**, jos haluat poistaa kirjautumisen. Uloskirjautuminen tarvitsee verkkoyhteyden.

Painikkeella käynnistetty laskenta jatkuu oletuksena myös akulla. Voit rajata sen verkkovirtaan tai tuetulla työpöydällä viiden minuutin käyttämättömyyteen. Tauko vaikuttaa viimeistään nykyisen erän jälkeen.

Kun valitset **Vain kun kone on ollut käyttämättä 5 minuuttia**, myös **Vapauta GPU-muisti tauon aikana** tulee valituksi. Voit muuttaa jälkimmäistä valintaa erikseen ennen käynnistystä. Sovellus poistaa puhemallin GPU-muistista ja tyhjentää PyTorchin vapaan välimuistin tauolla. Ajuri voi edelleen varata hieman muistia. Malli ladataan uudelleen paikalliselta levyltä vasta seuraavaa tehtävää varten. Tämä voi hidastaa ensimmäistä ottoa tauon jälkeen. Lyhyet GPU:n työaikatavoitteen säätötauot eivät pura mallia.

Lopeta hylkää lähettämättömät tulokset. Jo alkanut lähetys voi valmistua. Sulkeminen odottaa työn päättymistä, jotta väliaikainen ääninäyte voidaan poistaa. Älä jaa näytettä. Automaattista käynnistystä ei asenneta.

Paikallinen GPU-testi on vapaaehtoinen ja erillinen. Se käyttää omaa luvallista synteettistä WAV-näytettä ja tuottaa kaksi koeääntä paikalliseen koe-kansioon. Windowsissa valitse **Testaa näytönohjain**, Macilla **Testaa.command** tai Linuxissa `sh aanitalkoot.sh test`.

Palvelin vastaanottaa laiteavaimen, tehtävän ja varauksen tunnisteet, mallin käyttämän diffuusioaskelten määrän sekä äänen. Palvelin voi nähdä IP-osoitteesi. Ylläpitäjä voi tarkistaa otot ja valita niitä kaupalliseen peliin. Sulkeminen ei poista aiemmin lähetettyjä ottoja. Sulje kadonnut avain [laitteiden hallinnasta](https://retrohockeymanager.net/voice-contributor). Ylläpitäjä näkee osallistujatunnisteen, otot sekä tarkistustulokset. Tekninen tarkistus ei varmista sanoja tai puhujaa.

## Laskurit ja Windowsin ilmaisinalue

**Luotu yhteensä** laskee onnistuneesti muodostetut jonon äänitteet myös lähetyksen epäonnistuessa. **Tällä ajolla** alkaa nollasta jokaisen ajon alussa. **Lähetetty yhteensä** kasvaa palvelimen kuitatessa oton vastaanotetuksi. Paikallinen näytönohjaintesti ei vaikuta laskureihin. Kokonaismäärät säilyvät Windowsissa käyttäjäkohtaisesti tiedostossa `%LOCALAPPDATA%\RHM-Aanitalkoot\counts.sqlite`. Tiedosto ei sisällä laiteavaimia, tekstejä tai ääniä.

**Piilota ilmaisinalueelle** jättää ajon käyntiin. Napsauta aaltokuvaketta avataksesi ikkunan tai käytä oikean painikkeen valikkoa taukoon, jatkamiseen tai sulkemiseen. Kuvake voi löytyä Windowsin piilotettujen kuvakkeiden nuolen alta. Ikkunan rastista sovellus sulkeutuu kokonaan.

## Asentajan rakentaminen

Kaikki paketit syntyvät Macilla tai Linuxissa komennolla `sh package.sh`, kun käytössä ovat Python 3.11 tai uudempi, zip, tar, shasum sekä seuraavat Windowsin rakennustyökalut.

Käytä NSIS 3.13:a ja sijoita [Pythonin virallinen x64-asentaja](https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe) polkuun `build/python.exe`. Tarkista ennen käännöstä SHA-256 `67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb`. Suorita tästä hakemistosta `python build.py`. Tuloksena on `build/Aanitalkoot-Setup.exe`. Tarkista Windowsissa asennus, koeajo, piilotus, palautus ja poisto ennen jakelua.

## Rajapinta ja rajaukset

Sovellus lähettää HTTPS POST -pyynnöt osoitteeseen `https://retrohockeymanager.net/api/voice-contributor`. Avainta käytetään vain Authorization-otsikossa. Vain valmiin oton lähetys sisältää otsikon `X-Voice-Inference-Steps`, joka kertoo mallin käyttämän askelmäärän. Työpyyntö `{"action":"claim"}` palauttaa yhden tehtävän tai tyhjän vastauksen `{"task":null}`. Vastaus sisältää tekstiä ja synteesiasetuksia. Työjonon rajapinnasta saatuja tietoja ei koskaan suoriteta ohjelmakoodina. Varauksen kesto on kymmenen minuuttia. Palautuksessa ovat kentät `action` (submit), `id`, `lease` ja `pcm` (base64, mono 24 kHz, s16le, 0,2–20 s). Palvelimen kuittaus kertoo vastaanotosta. Palvelin siirtää teknisesti kelvolliset otot automaattisesti yhteiseen R2-äänikirjastoon ilman kuuntelua. Alkuperäinen otto säilyy ja eri MP3-tiedosto tallennetaan lisävariaationa. R2-avaimet pysyvät palvelimella. Pelin äänipaketit julkaistaan erikseen. Virhe 401 edellyttää avaimen tarkistusta, 409 hylättyä ottoa ei lähetetä uudelleen, 429 tarkoittaa pyyntörajoitusta.

Tämän asiakasohjelman lähdekoodi on MIT-lisensoitu. Pelipalvelu, ääninäytteet ja repliikit eivät sisälly lisenssiin. Katso `THIRD_PARTY.md`. Älä liitä laiteavaimia, yksityisiä äänitteitä tai tehtäviä julkisiin virheraportteihin.


### Pysyvän kirjautumisen rajapintasopimus

Sama POST-osoite ja Bearer-otsikko. Vastauksille `Cache-Control: no-store`. Sovellus ei kirjaa avaimia lokeihin. Pysyvä kirjautuminen on rajattu tuotannon rajapintaan.

- Selain saa RHM-istunnon perusteella kertakäyttöisen 60 sekunnin tunnisteen ja välittää sen sovellukselle paikallisesti. Sovellus kuuntelee satunnaisessa portissa enintään kymmenen minuuttia ja vaihtaa tunnisteen avaimiin `pair`-pyynnöllä.
- Sovellus tarkistaa talkoiden tilan ennen kirjautumista tyhjällä saatavuuspyynnöllä. Kirjautumisen jälkeen `status` palauttaa tilan, käyttäjänimen, tehtävien määrän ja puuttuvien ottojen määrän. HTTP 423 keskeyttää työn tilapäisesti ja 410 päättää sen.
- Kun `status` ilmoittaa `claimWindow: true`, sovellus pyytää toiminnolla `claimWindow` enintään 256 tehtävää (vanhemmalta eräpalvelimelta enintään 128 tai 16). Vastauksen `tasks` sisältää myös laitteen keskeneräiset varaukset. Aiemman palvelimen kanssa käytetään `claim`-toimintoa. Kunkin oton lähetys vaatii oman voimassa olevan varauksen.
- `reference` palauttaa yhdistetyn laitteen voimassa olevalla käyttöavaimella kentät `wav` (base64) ja `sha256`. Näyte on enintään 4 MiB ja 30 sekuntia, 16-bittinen PCM WAV, 16–48 kHz, yksi tai kaksi kanavaa.
- `refresh` hyväksyy vain nykyisen uusimisavaimen ja vaihtaa sen atomisesti. Molempien toimintojen onnistunut vastaus on HTTP 200 ja JSON-objekti, jonka kentät ovat `access`, `refresh` (eri 64 merkin heksa-avaimet) sekä satunnainen yhteystunniste `device` ja `expiresIn` (28800 sekuntia). Palvelin tallentaa avaimista vain tiivisteet. Uusimisavain vanhenee 90 vuorokauden kuluttua myöntämisestä. Uusi avain aloittaa uuden jakson.
- Sovellus uusii avaimen ajon alussa sekä ennen seuraavaa työpyyntöä, kun voimassaoloa on jäljellä enintään 15 minuuttia. Tilakyselyt jatkuvat myös tauolla. Jos yhteys katkeaa juuri avaimen vaihtuessa, uusi paritus voi olla tarpeen.
- `logout` käyttää uusimisavainta, sulkee laitteen kaikki avaimet ja palauttaa HTTP 200 sekä `{"revoked":true}`. Myös ylläpitäjän peruutuksen on estettävä kaikki seuraavat työpyynnöt ja uusimiset. Tarkista jokaisella pyynnöllä laite, toiminnon oikeus ja voimassaolo. Käyttöavain oikeuttaa vain laitteen omiin äänitehtäviin.
- HTTP 401 tarkoittaa virheellistä tai vanhentunutta avainta. Työpyyntö uusitaan silloin enintään kerran uuden avaimen kanssa. Uusimisen 401 poistaa tallennetun tunnisteen. Hylkää tunnistus ennen työpyynnön käsittelyä. HTTP 403 ei käynnistä uusintaa.
