ÄÄNITALKOOT • TIETOSUOJASELOSTE
19.12.2026 • Työpöytäsovellus ja RHM:n äänitysjono

Mihin osallistun?

Osallistuminen on vapaaehtoista. Annat oman koneesi laskenta-aikaa, sähköä, levytilaa ja verkkoyhteyttä Retro Hockey Managerin kaupallisen peliselostuksen tuottamiseen. Sovellus käyttää synteettistä Kalervon ääninäytettä ja palvelimen valitsemia tekstejä. Se ei käytä mikrofoniasi. Voit keskeyttää työn tai lopettaa osallistumisen milloin tahansa.

Mikä jää omalle koneelleni?

Äänitalkoot ei lähetä RHM-palvelimelle mitään tietoja tietokoneesi resursseista. Edes näytönohjaimen nimeä, mallia tai valmistajaa ei lähetetä. Sama koskee suorittimen ja muistien tietoja, käyttöasteita, lämpötiloja, energiankulutusta, levytilaa, levyliikennettä, verkkoliikennemittareita, resurssiprofiileja, rajoja, virtalähdettä, käyttämättömyyttä ja mittaushistoriaa. Hallinnassa ei ole näitä tietoja. Sovellus ei lähetä konenimeä, laitteiston sarjanumeroa tai oman koneen tiedostopolkuja. Työn nopeudesta voi päätellä suorituskykyä epäsuorasti.

Paikalliset tiedot

Rinnakkaisuusasetus, nopeusmittari, generointi-, lähetys- ja odotusajat sekä automaattisen eräkoon vertailut pysyvät tietokoneella. Sovellus ei lähetä niitä RHM:lle. Palvelin määrää varattavien tehtävien enimmäismäärän. Lähetysten ajankohdista ja määrästä voi arvioida työtahtia.

Sovellus mittaa resursseja ikkunan ollessa auki, myös pienennettynä ja tauolla. GPU:n käyttöaste, lämpö ja teho voivat sisältää muiden ohjelmien kuormaa. Windowsissa Radeonin käyttöaste lasketaan paikallisista GPU-laskureista malliprosessin tunnisteen perusteella. Historiaan tallentuu kuormitetuimman moottorin käyttöprosentti ilman prosessitunnistetta. Laitteesta riippuen osa mittauksista puuttuu. CPU ja RAM koskevat sovelluksen prosessia. Verkkoliikennemittari laskee työpyyntöjen ja vastausten sisältötavuja. Historiaan ei tallenneta käyttäjätunnusta, tehtävätekstejä, kirjautumisavaimia tai ääniä.

Windows-asentaja tallentaa viimeisimmän asennusyrityksen tiedostoon `%LOCALAPPDATA%\RHM-Aanitalkoot\asennus.log`. Loki sisältää asentajan version, työvaiheet (myös valitun NVIDIA- tai AMD-ohjelmiston ja mahdollisen gfx1030-pakettivalinnan), virhetyypin, mahdollisen paluukoodin ja toimintaohjeet. Lokiin ei tallenneta näytönohjaimen mallia, resurssimittauksia, kirjautumistietoja tai komentojen raakatulosteita. Lokia ei lähetetä palvelimelle. Uusi asennus korvaa lokin ja sovelluksen poisto poistaa sen.

Mittaukset säilyvät resources.sqlite-tiedostossa. Yli 30 vrk vanhat rivit poistetaan seuraavan käynnistyksen tai tallennuksen yhteydessä. Historia-välilehdellä voit poistaa mittaukset heti. Asetukset (limits.json) ja laskurit (counts.sqlite) jäävät talteen, kunnes poistat ne. Tiedostot ovat käyttöjärjestelmän käyttäjäkohtaisia. Saman käyttöjärjestelmätilin käyttäjät voivat nähdä ne myös RHM-tilin vaihtuessa. Käyttäjätilisi varmuuskopiointi voi tehdä niistä kopioita.

Windows   %LOCALAPPDATA%\RHM-Aanitalkoot
macOS   ~/Library/Application Support/RHM-Aanitalkoot
Linux   $XDG_DATA_HOME/RHM-Aanitalkoot tai ~/.local/share/RHM-Aanitalkoot

Kalervon näyte kirjoitetaan käyttäjäkohtaisen datahakemiston väliaikaiseen alikansioon ja poistetaan normaalin ajon päättyessä. Kaatuminen voi jättää siitä kopion. Älä jaa näytettä. Malli ja ohjelmaympäristö säilyvät asennuskansiossa. Erillisen laitetestin äänet säilyvät paikallisesti, kunnes poistat ne.

Sovelluspäivitykset

Asennuspaketista käynnistetty sovellus pyytää GitHubilta (raw.githubusercontent.com) julkaisun tiedot käynnistyessään sekä valitessasi päivitysten tarkistuksen. Jos asennat päivityksen, sovellus pyytää muuttuneet tiedostot GitHubista. Palvelulle näkyvät IP-osoite, pyynnön aika, sovelluksen nimi ja pyydetty polku. Tiedostojen nimistä voi päätellä esimerkiksi Windowsin käytön. Pyyntöihin ei liitetä RHM-tunnusta, kirjautumisavaimia, resurssitietoja tai äänitteitä.

Automaattiasennuksen poistaminen käytöstä estää automaattisen latauksen ja asennuksen. Käynnistyksen yhteydessä tarkistetaan edelleen uuden version saatavuus. Asetus, päivitystiedostot ja palautuksessa tarvittavat versiot säilyvät paikallisesti asennuskansion .aanitalkoot-updates-hakemistossa. Poisto-ohjelma poistaa ne.

Mitä palvelin saa?

Sovellus ilmoittaa RHM:lle ohjelman versionumeron HTTP-pyynnön User-Agent-otsakkeessa. Palvelin tarkistaa siitä, täyttääkö sovellus uusien tehtävien vähimmäisvaatimuksen. Otsake ei sisällä koneen tunnistetta tai laitteistotietoja.

Sovellus käyttää osoitetta https://retrohockeymanager.net/api/voice-contributor. Aiemman testiympäristön avainta ei lähetetä tuotantoon. Onnistunut tuotantokirjautuminen korvaa sen paikallisesti. Kun avaat sovelluksen, se tarkistaa talkoiden tilan myös ennen kirjautumista. RHM-kirjautuminen tapahtuu selaimessa. Salasana annetaan pelille. Selain palauttaa lyhytikäisen kertatunnisteen samalla koneella olevaan sovellukseen osoitteen 127.0.0.1 kautta. Sovellus vaihtaa tunnisteen HTTPS-yhteydellä käyttö- ja uusimisavaimiin. Käyttöavain kestää enintään 8 tuntia. Vaihtuva uusimisavain tallennetaan käyttöjärjestelmän avainsäilöön ja vanhenee 90 vuorokauden käyttötauon jälkeen. Palvelin säilyttää avainten tiivisteet. Älä jaa kirjautumislinkkejä.

Tallennetulla kirjautumisella sovellus tarkistaa palvelimelta ylläpito-oikeuden ja yhteystunnisteen. Ylläpitäjä voi erikseen sallia omien töidensä etägeneroinnin. Sovellus tallentaa luvan, yhteystunnisteen ja valitut käyttörajat paikallisesti. Lupa koskee vain tätä yhteyttä. Se säilyy sovellusta suljettaessa. Avoin sovellus tarkistaa valmiudessa omat työt viiden sekunnin välein ja voi aloittaa niiden käsittelyn automaattisesti myös seuraavalla avauskerralla. Voit poistaa luvan painikkeella ”Lopeta ja peru etälupa”.

RHM yhdistää pelitilin tunnisteen, käyttäjänimen ja kirjautumisversion palvelimen luomaan satunnaiseen yhteystunnisteeseen. Se ei ole koneen laitetunnus. Uusi kirjautuminen voi luoda samalle tietokoneelle uuden yhteyden. Palvelin käsittelee yhteyden luonti-, voimassaolo-, viimeisimmän tilakyselyn ja peruutustietoja osallistumisen ja oikeuksien hallintaan. Tilakyselyitä tehdään myös tauolla. Pelkkää asennusta ei ilmoiteta RHM:lle.

Työpöytäsovellus lähettää toiminnon, tarvittavan tunnisteen tai avaimen ja ottoa palautettaessa tehtävän ja varauksen tunnisteet, mallin diffuusioaskelten määrän sekä tuotetun puheäänen. Ylläpito näkee askelmäärän äänitteen yhteydessä. Palvelin liittää tehtävät, aikaleimat, tarkistustulokset, päätökset ja määrät osallistujaan. Se voi verrata puhetta tekstiin ja näytteeseen. Ylläpito näkee osallistujat, yhteydet, aktiivisuuden ja tulokset, kuuntelee ottoja ja voi hyväksyä, hylätä tai eristää niitä ja estää osallistumisen. Muut osallistujat saavat jonon yhteismäärät. Teknisesti hyväksytyt otot tallennetaan automaattisesti yhteiseen R2-äänikirjastoon ilman ennakkokuuntelua. Myös lisävariaatioita voidaan säilyttää. Pelin äänipaketit julkaistaan erikseen.

Palvelin ja yhteyden välittäjät näkevät verkkopyyntöihin liittyviä tietoja, kuten IP-osoitteen, ajankohdan ja asiakasohjelman HTTP-otsakkeita. Selain käyttää RHM:n tavanomaista kirjautumista, evästeitä ja sivuston tietosuojakäytäntöjä. Ohjelmiston, ajuripakettien ja mallin lataukset ovat erillisiä verkkoyhteyksiä esimerkiksi Pythonin, PyPI:n, PyTorchin, AMD:n ja Hugging Facen palveluihin. Latauspalvelu voi päätellä pyydetystä paketista käyttöjärjestelmän tai kiihdytinalustan ja AMD-paketista myös GPU-arkkitehtuurin. Windowsin ajuritietoja luetaan paikallisesti asennuspaketin valitsemiseksi. RHM-palvelimelle näitä tietoja ei lähetetä.

Poisto-ohjelma poistaa sovelluksen oman mallin ja Python-ympäristön, koeotot, väliaikaisen näytteen, asetukset, historian, laskurit sekä avainnipun paikallisen kirjautumisavaimen. Saman käyttöjärjestelmäkäyttäjän asennukset jakavat avaimen ja käyttäjäkansion. Omat lähdeäänet, järjestelmän yhteiset välimuistit ja varmuuskopiot voivat säilyä. Poisto ei tarkoita levyn turvallista ylikirjoitusta.

Lopettaminen ja tietopyynnöt

Lopeta pysäyttää työn. Jo alkanut lähetys voi valmistua. Kirjaudu ulos sulkee yhteyden ja poistaa paikallisen uusimisavaimen. Kadonneen avaimen voi peruuttaa pelin /voice-contributor-sivulla. Kirjautumisen päättäminen tai ohjelman poisto ei poista palvelimelle toimitettuja ääniä tai tapahtumatietoja. Jonotietokannassa ei ole yleistä automaattista poistomääräaikaa. Hyväksyttyjä ottoja voidaan käyttää myös myöhemmin. Jo jaettuja pelipaketteja ei voida poistaa käyttäjien koneilta.

Ota yhteyttä Retro Hockey Managerin ylläpitoon osoitteessa privacy@retrohockeymanager.net, jos haluat tarkastaa, korjata tai poistaa tietojasi. Älä lähetä salasanoja tai avaimia. Pelin yleinen tietosuojaseloste on osoitteessa https://retrohockeymanager.net/privacy.
