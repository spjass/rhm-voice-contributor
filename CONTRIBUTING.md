# Äänitalkoot kehittäjälle ja katselmoijalle

Tässä repossa on työpöytäsovellus. Palvelin vastaa työjonosta, käyttöoikeuksista ja R2-tallennuksesta. Asiakas käyttää tuotantopalvelua. Käytä testeissä valekutsuja, jotta et varaa oikeita tehtäviä. Pidä oikeat avaimet, ääninäytteet ja ladatut mallit repon ulkopuolella.

## Seuraa yhden oton matkaa

1. [Contributor.start](contributor.pyw) lukee käyttöliittymän valinnat ja käynnistää työsäikeen. Se välittää valinnoista kopiot, koska Tk-muuttujat kuuluvat käyttöliittymäsäikeelle.
2. [worker.authorize](worker.py) jatkaa tallennettua kirjautumista tai avaa [selaimen paluuyhteyden](browser_login.py). [Device.renew](device.py) vaihtaa kertatunnisteen tai uusimisavaimen uuteen avainpariin. Vain uusimisavain ja palvelimen osoite tallennetaan käyttöjärjestelmän tunnistetietovarastoon.
3. [worker.run](worker.py) luo väliaikaisen kansion. Samassa tiedostossa oleva `_QueueSession` tarkistaa talkoiden tilan, paikalliset rajat ja ääninäytteen. Se päättää myös, milloin virheen jälkeen voi yrittää uudelleen.
4. [session.pipeline](session.py) käsittelee tehtäviä erissä. Vanhoilla palvelimilla session.work varaa kerrallaan yhden tehtävän. [validate_job](client.py) tarkistaa palvelimelta saadut kentät ennen mallin latausta. Tarkista erityisesti, että tehtävä ei voi määrätä tiedostopolkuja, ajettavaa koodia tai lähetyskohdetta.
5. [synthesis.load](synthesis.py) palauttaa funktion, joka tuottaa yhden oton tai erän syötteen mukaisessa järjestyksessä. Saman ajon otot käyttävät mallia ja näytteestä laskettuja piirteitä uudelleen. [Controls.wrap](resources_local.py) mittaa laskenta-ajan ja laskee seuraavan sallitun aloitushetken.
6. [encode_pcm](client.py) muuntaa näytteet 24 kHz:n monoääneksi. [Jobs.submit](worker.py) lähettää tehtävän tunnisteen, varauksen ja äänidatan. Lähetyspyyntöön lisätään otsikko `X-Voice-Inference-Steps` mallille annettavasta askelmäärästä. Palvelimen kuittaus kertoo vastaanotosta. Pelipaketin julkaisu tapahtuu erikseen.

## Äänenpainot

Asiakas ilmoittaa Kalervo v2 -tuen otsikolla `X-Voice-Recipe: kalervo-v2` varauksen ja lähetyksen yhteydessä. Valinnainen `direction` sisältää sävyn, voimakkuuden 1–5 ja puhetahdin. Asiakas muodostaa ohjeen itse näistä arvoista. Ohje korvaa vanhat tyylin ja ottonumeron vihjeet sekä yksittäis- että eräajossa. Ilman äänenpainoa tehtävä käyttää aiempaa ohjetta.

## Mallin askelmäärä

Talkoojonon yksittäisajot ja eräajot käyttävät samaa `synthesis.INFERENCE_STEPS`-asetusta (12). Jonon `steps`-kenttä kuuluu aiempaan kirjastotunnisteeseen. Se säilyy lauseille arvossa 4 ja nimille arvossa 8. Kentän avulla ajovauhtia verrataan erikseen lauseille ja nimille. Älä muuta varatun tehtävän tunnistetta tai päättele vanhojen tallenteiden todellista askelmäärää pelkästä kentästä.

## Ylläpitäjän uusintaotot

Tallennetulla uusimisavaimella tehtävä `{"action":"capabilities"}` palauttaa nykyisen ylläpito-oikeuden ja yhteystunnisteen. Tarkista palvelintuki ennen asiakasjulkaisua. Vain ylläpitäjä näkee jonovalinnan ja voi tallentaa yhteyskohtaisen etäluvan. **Vain omat generoinnit** lähettää sekä yksittäis- että erähaussa kentän `"scope":"private"`. Jos palvelin hylkää tilan tai tarjoaa yhteisen jonon tehtävää, ajo pysähtyy. [Käyttöliittymätesti](test_private_retake.py) tarkistaa työpyynnön sisällön ilman verkkoyhteyttä.

Asiakas lähettää otsikon `X-Voice-Private: retakes-v1` pyynnöillä `claim`, `claimWindow` ja `submit`. Palvelin tarkistaa käyttöoikeuden ja varauksen. Yksityinen tehtävä saapuu yksin ja sisältää lisäkentän `private`. Sen `seed` on kokonaisluku 1–2147483647 ja `flowSteps` on kokonaisluku 1–99. Asiakas rajaa satunnaissiemenen yhteen ottoon ja käyttää pyydettyä askelmäärää sekä mallissa että lähetyksen otsikossa. Lähetyksen JSON-kentät pysyvät samoina. Manuaalisen ajon tyhjä jono tarkistetaan minuutin välein. Etävalmius käyttää yksittäistä yksityistä varausta viiden sekunnin välein. Tarkista oikeus ja sama yhteystunniste ennen työnhakua sekä yhteystunniste avaimia uusittaessa.

## Rinnakkaisajo

Yksi säie omistaa mallin. Enintään neljä taustasäiettä lähettää ottoja. Varausten haku käyttää omaa säiettä. Työjono suodattaa myös haun aikana lähetykseen siirtyneet otot. Yleiskatsauksen paikallinen ajastin laskee päällekkäiset lähetykset vain kerran. Device lukitsee yhteyden avaimen vaihdon ajaksi. Palvelin voi palauttaa myös juuri laskettavat tehtävät, joten sovellus suodattaa ne tunnisteittain. Älä käytä jonosijaa tunnisteena.

[Dynaaminen eräajo](synthesis.py) palauttaa jokaiselle syöteriville joko ääninäytteet tai arvon `None`. Jälkimmäinen tarkoittaa, että otto on kesken. [Työjono](session.py) säilyttää kesken olevat varaukset etusijalla ja täydentää vapaat paikat saman kirjastoprofiilin tehtävillä. Tyhjä näytepuskuri tarkoittaa virheellistä ottoa. Sitä ei lähetetä. Palvelin voi muuttaa järjestystä tai antaa saman tekstin uudella varauksella, joten laskentaa jatketaan vain saman tehtävän, varauksen ja syötteen kohdalla.

Kun rivi valmistuu, molemmista kielimalleista poistetaan sen avain- ja arvovälimuistit. Jäljelle jäävien rivien jatkokohdat, äänipiirteet ja maskit säilyvät. Uudet tekstit alustetaan erikseen ja tulokset palautetaan kutsujan järjestyksessä. [Mallin vertailutesti](test_batch_model.py) täydentää ja järjestää rivejä uudelleen. Voit ajaa sen asennetun sovelluksen Pythonilla asettamalla `RHM_TEST_CONFIG`-muuttujaan mallin `config.json`-tiedoston polun ja `RHM_TEST_DEVICE`-muuttujaan laitteen, esimerkiksi `mps`.

VoxCPM2:n eräajo käyttää malliversion 2.0.3 sisäisiä rajapintoja. Tekstit täytetään oikealta, ja jokaisella rivillä on oma sijainti, huomiomaski ja lopetuskohta. Vertaa mallia päivitettäessä lyhyitä ja pitkiä tekstejä vakioidulla kohinalla yksittäisajoon. Tarkista äänen pituudet ja sisältö ennen jakelua.

## Windowsin malliprosessi

[ModelProcess](windows.py) käynnistää asennetun Pythonin erikseen ja käyttää paikallisia putkia. Malliprosessi saa tehtävän ja varauksen yhteisen SHA-256-tiivisteen paikalliseksi tunnisteeksi. Varauskenttä nollataan ennen mallikutsua. RHM-yhteys, avaimet ja varaukset pysyvät työpöytäsovelluksessa. Lapsiprosessi lataa mallin kerran ja palauttaa ääninäytteet muistiin. Se suljetaan virheessä, lopetuksessa ja GPU-muistin vapauttavalla tauolla. [Prosessitestit](test_desktop.py) käyttävät pientä testimallia ja pakotettuja lopetuksia. CUDA-ajo varmennetaan erikseen Windowsissa.

Windowsin NVIDIA-versio lukee [mallipainot](synthesis.py) yksi tensori kerrallaan. Tarkistussummat ja BF16-tiedoston otsakkeen koko koskevat vain lukittua malliversiota. Mallia vaihdettaessa varmista myös painojen tietotyypit, järjestys, koot ja yhteensopivuus VoxCPM2:n kanssa sekä testaa lataus ja generointi Windowsissa.

## Säikeet ja tapahtumat

[Contributor.poll](contributor.pyw) lukee tapahtumajonoa Tk-säikeessä. Taustasäikeet eivät päivitä ikkunoita suoraan. [Tray](tray.py) välittää Windowsin ilmaisinalueen komennot samaan jonoon.

| Tapahtuma | Merkitys |
| --- | --- |
| `created` | Ääni on muodostettu ja muunnettu PCM-muotoon. |
| `sent` | Palvelin kuittasi lähetyksen. Keskeytys tai virhe voi jättää [laskurit](totals.py) eri lukemiin. |
| `("progress", data)` | Julkinen tila tai kirjautuneen käyttäjän jonotiedot. Julkisesta vastauksesta puuttuvat määrät. |
| `("sample", data)` | Paikallinen mittaus [Dashboardille](dashboard.py). Mittaus ei kuulu rajapintapyyntöön. |
| `ended` | Palvelin päätti talkoot. Ikkuna siirtyy lopetusnäkymään. |
| `None` | Työsäie tai uloskirjautuminen päättyi. Ikkuna voi palauttaa painikkeet tai sulkeutua. |

Kun muutat taukoa tai sulkemista, tarkista myös tapahtumien järjestys. Käyttäjä voi painaa Lopeta kesken mallin latauksen tai synteesin. Jo alkanut lähetys voi valmistua. Työjonon varaus voi vanhentua tauolla, joten HTTP 409:n jälkeen sovellus hakee tehtävän uudelleen.

## Paikallinen tarkistus

Käytä Pythonia 3.11 tai 3.12 ja Tkinteriä. Testit käyttävät paikallista paluuporttia ja korvaavat puhemallin sekä palvelimen testiversioilla. Tarvitset testejä varten vain pienen Python-ympäristön. Käytä erillistä hakemistoa, jotta et muuta asennetun sovelluksen riippuvuuksia.

```sh
python3.11 -m venv .venv-review
. .venv-review/bin/activate
python -m pip install certifi psutil==7.0.0 "cryptography>=41" ruff==0.17.7
python -m unittest discover -v
ruff check .
ruff format --check .
```

Windowsissa luo ympäristö komennolla `py -3.12 -m venv .venv-review` ja aktivoi se PowerShellissä komennolla `.\.venv-review\Scripts\Activate.ps1`. Jatka pip-komennosta.

| Muutos | Tarkista ainakin |
| --- | --- |
| Syötteen validointi, tauko, laskurit | [test_client.py](test_client.py) |
| Kirjautuminen, tunnisteiden uusiminen ja uudelleenyritykset | [test_device.py](test_device.py) ja [test_resources.py](test_resources.py) |
| Laitevalinta, ääninäytteen uudelleenkäyttö ja käyttöjärjestelmä | [test_desktop.py](test_desktop.py) |
| Levyrajat, historia ja tiedonsiirron rajaus | [test_resources.py](test_resources.py) |
| Poisto, tiedostolinkit ja käyttäjän omat tiedostot | [test_uninstall.py](test_uninstall.py) |

## Allekirjoitetun päivityksen julkaisu

[launcher.py](launcher.py) pitää asennuksen lukittuna myös uudelleenkäynnistyksessä. [updates.py](updates.py) hyväksyy vain julkaisuavaimella allekirjoitetun ilmoituksen, kiinteät tiedostonimet ja nykyistä uudemman version. [update_panel.py](update_panel.py) ohjaa latausta Tk-säikeestä. Testit ovat tiedostossa [test_updates.py](test_updates.py).

1. Käytä julkaisijan tarkastettua, puhdasta työpuuta. Nosta `updates.BASE` kolmen numeron versiona, esimerkiksi `1.0.1`. Varmista, että sovellus toimii myös aiemmalla asennetulla Python-ympäristöllä. Säilytä v1-kanavan tiedostolista, käynnistysprotokolla ja allekirjoitusavain yhteensopivina. Älä julkaise samalla versionumerolla eri sisältöä.
2. Aja testit ja tallenna lähdekoodi Git-committiin. Suorita `python sign_release.py "Käyttäjälle näkyvä muutoskuvaus"` Python-ympäristössä, jossa on certifi ja cryptography. Työkalu lukee tiedostot HEAD-commitista ja tarkistaa vastaavuuden työpuuhun. Se allekirjoittaa version, commitin, muutoskuvauksen ja tiedostojen tiivisteet. Pidä julkaisijan yksityinen 32 tavun Ed25519-avain repon ulkopuolella, suojaa se ja säilytä erillinen varmuuskopio. Voit antaa avainpolun parametrilla `--key`. Älä jaa avainta tai sen sisältöä.
3. Rakenna paketit komennolla `sh package.sh`. Tarkista paketit, `downloads/update.signed` ja SHA-256-tiivisteet. Tallenna jakelutiedostot seuraavaan committiin. Vie molemmat commitit main-haaraan yhdessä. Säilytä alkuperäinen lähdekoodicommit historiassa, sillä asiakkaat lataavat tiedostot juuri siitä.
4. Tarkista julkinen ilmoitus komennolla `python -c "import updates; print(updates.check()[0]['version'])"`. Kokeile päivitystä edellisestä versiosta sekä palautusta erillisessä testiasennuksessa. Pidä todellinen allekirjoitusavain poissa testikoneilta.

## Muutoksen katselmointi

- Kirjoita koodin dokumentaatio englanniksi. Kerro parametrien merkitys, yksiköt, palautusarvo ja olennaiset virhetilanteet. Selitä kommenteissa erityisesti syyt, joita toteutuksesta ei näe.
- Tarkista, mitä voi päätyä verkkoon, lokiin ja levylle. Älä liitä oikeita kirjautumisavaimia, näytteitä tai käyttäjän tietokantoja virheraporttiin.
- Pidä paikalliset mittarit erillään verkkopyynnöistä. Jos muutat tallennettavia tietoja, päivitä myös [tietosuojaseloste](TIETOSUOJA.md) ja [poisto](uninstall.py).
- Kun lisäät ajonaikaisen tiedoston, tarkista [Unix-paketointi](package.sh), [Windows-asentaja](setup.nsi) ja poisto. Lähdekoodipakettiin kuuluvat myös testit ja työkalujen asetukset.
- Tarkista lähdetiedostojen erot ennen pakettien rakentamista. Kokeile asennusta, GPU-ajoa ja poistoa kohdelaitteella erillisellä testikäyttäjällä. Katso [rakennusohje](README.md#asentajan-rakentaminen).

Pienennetyn mallin vertailutesti käyttää asennetun VoxCPM2:n asetustiedostoa, satunnaisia painoja ja synteettisiä syötteitä. Aja sovelluksen Python-ympäristössä. Valitse laitteeksi mps, cuda tai cpu.

```sh
RHM_TEST_DEVICE=mps RHM_TEST_CONFIG=/polku/malliin/config.json python -m unittest test_batch_model
```
