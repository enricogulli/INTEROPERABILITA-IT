# anncsu_verifica_civici.py

Script Python che verifica se gli indirizzi di un dataset (un CSV qualsiasi:
scuole, farmacie, defibrillatori, impianti sportivi...) **corrispondono ai civici
dell'ANNCSU**, l'Archivio Nazionale dei Numeri Civici delle Strade Urbane.

Per ogni riga cerca la strada e il numero civico in ANNCSU e dice se l'indirizzo
è scritto esattamente come in ANNCSU, se esiste ma è scritto in un altro modo, o
se in ANNCSU non c'è.

Il risultato principale è **la percentuale di indirizzi non allineati ad
ANNCSU**, cioè diversi o assenti. Un dataset che usa davvero un indirizzario
allineato ad ANNCSU scrive le strade come ANNCSU: "VIA MARIO ROSSI", non "Via M.
Rossi" o "Via Rossi". Lo script classifica anche **come** sono scritte
diversamente le strade, così le differenze si possono documentare con esempi.

Usa solo la libreria standard di Python e **funziona senza rete**.

---

## Indice

1. [Requisiti](#requisiti)
2. [File necessari](#file-necessari)
3. [Uso rapido](#uso-rapido)
4. [Esiti](#esiti)
5. [Opzioni](#opzioni)
6. [Risultati](#risultati)
7. [Come funziona](#come-funziona)
8. [Come leggere i risultati](#come-leggere-i-risultati)
9. [Limiti](#limiti)
10. [Problemi frequenti](#problemi-frequenti)

---

## Requisiti

| | |
|---|---|
| Python | 3.8 o successivo, nessuna libreria esterna |
| Disco | circa 2 GB per l'indice dell'estrazione nazionale ANNCSU |
| Tempo | **la prima volta** circa 4-5 minuti per costruire l'indice nazionale; poi da 150 a 300 righe al secondo per ogni dataset |
| Rete | non serve |

## File necessari

```
ANNCSU-VERIFICA-CIVICI/
├── anncsu_verifica_civici.py   ← lo script
├── comuni_anncsu.csv           ← elenco dei comuni (incluso nel repository)
└── README.md
```

Servono inoltre:

1. **Un'estrazione ANNCSU**: lo zip dell'indirizzario nazionale (`INDIR_ITA`) o
   regionale, scaricato dagli open data ANNCSU. Non va estratto. Si può indicare
   anche la cartella che contiene più estrazioni: viene usata la più recente.
2. **Il dataset da verificare**, in formato CSV, anche dentro uno zip (come
   gli open data del MEF). Il separatore (`;` `,` tabulazione `|`) e la codifica
   (UTF-8, Windows-1252, Latin-1) vengono riconosciuti da soli.

### L'elenco dei comuni (`comuni_anncsu.csv`)

ANNCSU identifica i comuni solo con codici, non con il nome. L'elenco serve a
riconoscere i comuni quando il dataset li indica per nome. Contiene, per i 7.891
comuni presenti in ANNCSU:

- il codice catastale;
- il codice ISTAT usato da ANNCSU ed eventualmente un secondo codice ISTAT (per
  esempio per i comuni sardi dopo il riordino delle province);
- il nome ed eventuali nomi alternativi;
- la sigla della provincia e la regione.

È stato costruito a partire dall'estrazione ANNCSU del 1° dicembre 2026,
dall'elenco dei comuni di
[comuni-json](https://github.com/matteocontrini/comuni-json) (dati ISTAT) e dagli
open data di [PA digitale 2026](https://github.com/teamdigitale/padigitale2026-opendata).
8 comuni nati da fusioni recenti (codici M432-M439) non hanno il nome: si
riconoscono comunque per codice.

## Uso rapido

Dataset con una colonna del comune e una dell'indirizzo:

```
python3 anncsu_verifica_civici.py scuole.csv --anncsu INDIR_ITA.zip
```

Dataset di un solo comune, senza colonna del comune:

```
python3 anncsu_verifica_civici.py defibrillatori.csv --anncsu INDIR_ITA.zip --comune "Montelupo Fiorentino"
```

Open data MEF sugli immobili pubblici, con i risultati divisi per natura del bene:

```
python3 anncsu_verifica_civici.py Imm_Amministrazioni_Comunali_TOSCANA_2024.zip \
        --anncsu INDIR_ITA.zip --gruppo "Natura del bene"
```

Se il riconoscimento automatico delle colonne sbaglia, si indicano a mano:

```
python3 anncsu_verifica_civici.py farmacie.csv --anncsu INDIR_ITA.zip \
        --col-comune DESCRIZIONECOMUNE --col-indirizzo INDIRIZZO
```

Su Windows usare `python` al posto di `python3`.

La prima esecuzione costruisce l'indice ANNCSU nella cartella `anncsu_cache/`:
**non cancellarla**, viene riusata per tutti i dataset successivi. Quando si usa
una nuova estrazione ANNCSU, l'indice viene ricostruito da solo.

## Esiti

Ogni riga del dataset riceve uno di questi esiti:

| Esito | Significato |
|---|---|
| **CODICE ANNCSU** | La riga contiene l'identificativo ANNCSU del civico (progressivo accesso), coerente con il comune. Il dato è agganciato ad ANNCSU |
| **IDENTICO AD ANNCSU** | Strada scritta esattamente come in ANNCSU (maiuscole e minuscole a parte) e civico esistente |
| **CORRISPONDENTE** | Strada e civico esistono in ANNCSU, ma la strada è scritta diversamente: abbreviazioni (`V.le`), nomi omessi o iniziali (`Via Gramsci`, `Via G. Verdi`), numeri (`XX Settembre` / `Venti Settembre`), accenti, piccoli errori di battitura. L'indirizzo è giusto, ma con ogni probabilità non è stato preso da ANNCSU |
| **CIVICO NON IN ANNCSU** | La strada esiste, ma quel numero civico in ANNCSU no |
| **CIVICO NON INDICATO** | La strada esiste, ma la riga non ha un numero civico: vuoto, `snc` (se in ANNCSU quella strada non ha accessi senza numero), segnaposto come `N.A.` o `0`, o civico chilometrico |
| **STRADA NON TROVATA** | Nessuna strada del comune corrisponde, oppure più strade corrispondono allo stesso modo (ambiguità, segnalata nelle note) |
| **INDIRIZZO GENERICO O MANCANTE** | Non è un indirizzo: vuoto, `.`, `N.A.`, `territorio comunale`, `non identificato`, o solo il nome del comune |
| **NON VERIFICABILE** | Comune non riconosciuto |

Se il dataset ha le coordinate, lo script calcola anche la distanza dal civico
ANNCSU e segnala le **coordinate identiche** a quelle ANNCSU.

### Il riepilogo: allineati, diversi, non presenti

Nel riepilogo gli esiti sono raggruppati così, in percentuale sulle righe
verificabili:

| Gruppo | Esiti | Significato |
|---|---|---|
| **Allineati ad ANNCSU** | CODICE ANNCSU, IDENTICO AD ANNCSU | Strada scritta come in ANNCSU e civico esistente |
| **Diversi da ANNCSU** | CORRISPONDENTE | L'indirizzo esiste, ma la strada è scritta in un altro modo |
| **Non presenti in ANNCSU** | STRADA NON TROVATA, CIVICO NON IN ANNCSU | Strada o civico che in ANNCSU non esistono |
| **Indirizzo generico o mancante** | INDIRIZZO GENERICO O MANCANTE | Il dataset non ha un indirizzo vero |
| Senza numero civico | CIVICO NON INDICATO | Strada trovata, civico mancante nel dataset (non conta tra i non allineati: per esempio i terreni spesso non hanno un numero) |
| **NON ALLINEATI** | diversi + non presenti + generici | **Il dato principale** |

Esempio di riepilogo:

Esempio reale: immobili delle amministrazioni comunali della Toscana (open data
MEF 2024) confrontati con ANNCSU del 1° dicembre 2026:

```
RISULTATO (percentuali sulle righe verificabili)
  Allineati ad ANNCSU                 42,131    25.4%   strada scritta come in ANNCSU e civico esistente
  Diversi da ANNCSU                   18,014    10.8%   l'indirizzo esiste ma la strada e' scritta diversamente
  Non presenti in ANNCSU              39,908    24.0%   strada assente (33,858) o civico assente (6,050)
  Indirizzo generico o mancante       18,585    11.2%   vuoto, '.', 'territorio comunale', nome del comune...
  Senza numero civico                 47,398    28.5%   strada trovata, civico vuoto o 'snc'
  ----------------------------------------------
  NON ALLINEATI (diversi + non presenti + generici)   76,507    46.1%

PER NATURA DEL BENE (percentuali sulle righe verificabili del gruppo)
  valore                               righe  allineati  diversi  non pres.  generici senza civ.  NON ALL.
  FABBRICATO                          86,664      44.7%    18.0%      13.1%      2.2%      21.9%     33.3%
  TERRENO                             79,373       4.2%     3.0%      36.0%     21.0%      35.8%     60.0%

COME SONO SCRITTE DIVERSAMENTE LE STRADE
  parte del nome omessa                  10,469   29.7%   es. VIA A. CANOVA -> VIA ANTONIO CANOVA
  articoli o preposizioni diversi         5,023   14.3%   es. VIA ROCCA TEDALDA -> VIA DI ROCCA TEDALDA
  accenti, apostrofi o punteggiatura      3,747   10.6%   es. LOCALITÀ CARLAPPIANO -> LOCALITA' CARLAPPIANO
  parole in piu' rispetto ad ANNCSU       3,215    9.1%   es. PIAZZA CAMILLO BENSO CONTE DI  -> PIAZZA CAVOUR
  iniziale al posto del nome              2,586    7.3%   es. VIA G. DI VITTORIO -> VIA GIUSEPPE DI VITTORIO
  nome e cognome invertiti                1,929    5.5%   es. VIA MATTEUCCI CARLO -> VIA CARLO MATTEUCCI
  ...
```

Seguono una breve **lettura** dei risultati e la tabella completa degli esiti.

### Tipi di differenza

Per ogni strada trovata ma scritta diversamente, lo script indica una o più
differenze:

| Tipo | Esempio (dataset → ANNCSU) |
|---|---|
| iniziale al posto del nome | Via M. Rossi → VIA MARIO ROSSI |
| parte del nome omessa | Via Rossi → VIA MARIO ROSSI |
| parole in più rispetto ad ANNCSU | Via Mario Rossi Medico → VIA MARIO ROSSI |
| tipo di strada abbreviato | V.le Europa → VIALE EUROPA |
| tipo di strada diverso | Viale Europa → VIA EUROPA (solo tra varianti: via/viale, piazza/piazzale/largo, vico/vicolo) |
| tipo di strada mancante | Lucese → VIA LUCESE |
| nome e cognome invertiti | Via Matteucci Carlo → VIA CARLO MATTEUCCI |
| San/Santa abbreviato | P.zza S. Maria Novella → PIAZZA SANTA MARIA NOVELLA |
| titoli o parole abbreviate | Via F.lli Cervi → VIA FRATELLI CERVI |
| numeri scritti diversamente | Via XX Settembre → VIA VENTI SETTEMBRE |
| articoli o preposizioni diversi | Via Mille → VIA DEI MILLE |
| accenti, apostrofi o punteggiatura | Località Pratello → LOCALITA' PRATELLO |
| grafia diversa o errore di battitura | Via Garibladi → VIA GARIBALDI |
| esponente del civico diverso | Via Roma 12 → VIA ROMA 12/A |

Le differenze di sole maiuscole e minuscole non contano: "Via Mario Rossi" e
"VIA MARIO ROSSI" sono considerati identici.

## Opzioni

| Opzione | Descrizione |
|---|---|
| `dataset` | Il CSV da verificare |
| `--anncsu PERCORSO` | **Obbligatoria.** Zip o CSV `INDIR_<AMBITO>_yyyymmdd`, oppure una cartella che li contiene (si usa il più recente) |
| `--comune COMUNE` | Tutte le righe sono di questo comune: nome, codice ISTAT o codice catastale |
| `--ambito CODICE` | `ITA` (predefinito) o un codice regionale (`VALL`, `LOMB`...) se si usano estrazioni regionali |
| `--out CARTELLA` | Cartella dei risultati (predefinita: `verifica_out`) |
| `--cache CARTELLA` | Dove salvare l'indice ANNCSU (predefinita: `anncsu_cache`) |
| `--elenco-comuni FILE` | Elenco dei comuni (predefinito: `comuni_anncsu.csv` accanto allo script) |
| `--sep`, `--encoding` | Separatore e codifica del CSV da verificare, se il riconoscimento automatico sbaglia |
| `--sep-anncsu` | Separatore del file ANNCSU (predefinito `;`, come nei file ufficiali). Serve solo se il file ANNCSU è stato riesportato con un altro separatore; conta quando l'indice viene costruito |
| `--gruppo COLONNA` | Divide i risultati per i valori di una colonna del dataset (es. `"Natura del bene"`, `"Tipologia Amministrazione"`) e scrive `<nome>_per_gruppo.csv` |
| `--soglia-simile N` | Somiglianza minima (0-1) per abbinare un nome di strada scritto diversamente (predefinita: 0,88). Più alta = più prudente |

### Colonne

Lo script riconosce da solo le colonne con nomi comuni (`comune`, `indirizzo`,
`via`, `civico`, `latitudine`...). Se ci sono più colonne candidate preferisce
quelle che si riferiscono al luogo (`Comune del bene`, `Indirizzo sede`) rispetto
a quelle di chi lo possiede o gestisce (`Comune (Amministrazione)`). Se c'è una
colonna `indirizzo` e una `civico`, la prima è trattata come nome della via.
Stampa sempre le colonne che ha scelto: se sono sbagliate, si indicano con queste
opzioni.

| Opzione | Contenuto della colonna |
|---|---|
| `--col-comune` | Nome del comune (anche nella forma `Roma (RM)`) |
| `--col-cod-comune` | Codice ISTAT o codice catastale del comune |
| `--col-provincia` | Sigla della provincia, utile per i comuni omonimi (es. Calliano AT e TN) |
| `--col-indirizzo` | Indirizzo completo, via e numero insieme (`Via Roma, 12/A - 50056 Montelupo`) |
| `--col-odonimo` | Solo il nome della strada |
| `--col-civico` | Solo il numero civico (`12`, `12A`, `12/A`, `12r`, `snc`) |
| `--col-esponente` | Esponente o barrato, se in una colonna a parte |
| `--col-lat`, `--col-lon` | Latitudine e longitudine in gradi (WGS84) |
| `--col-geo` | Colonna unica con le coordinate (`43.73, 11.02` oppure `POINT(11.02 43.73)`) |
| `--col-codice` | Identificativo ANNCSU del civico (progressivo accesso) |

Se nessuna colonna è indicata come codice ANNCSU, lo script controlla da solo se
una colonna numerica contiene progressivi ANNCSU coerenti con il comune della
riga, e in quel caso la usa.

## Risultati

Nella cartella `--out` (predefinita `verifica_out/`), con il nome del dataset
come prefisso:

| File | Contenuto |
|---|---|
| `<nome>_riepilogo.txt` | Il riepilogo stampato a schermo: allineati/diversi/non presenti, tipi di differenza, lettura |
| `<nome>_verificato.csv` | Il dataset originale con le colonne di verifica aggiunte (vedi sotto) |
| `<nome>_forme_diverse.csv` | Come il dataset scrive le strade, come le scrive ANNCSU, tipo di differenza e numero di righe |
| `<nome>_strade_non_trovate.csv` | Le strade non trovate in ANNCSU, per comune |
| `<nome>_per_comune.csv` | Per ogni comune: allineati, diversi, non presenti o generici, percentuale di allineati e dettaglio degli esiti |
| `<nome>_per_gruppo.csv` | Solo con `--gruppo`: gli stessi gruppi per ogni valore della colonna scelta |

Colonne aggiunte a `<nome>_verificato.csv`:

| Colonna | Contenuto |
|---|---|
| `anncsu_esito` | L'esito (vedi sopra) |
| `anncsu_strada` | identica, scritta diversamente, simile, ambigua, non trovata |
| `anncsu_differenza` | Il tipo di differenza rispetto ad ANNCSU (es. "iniziale al posto del nome") |
| `anncsu_civico_trovato` | si, esponente diverso, no |
| `anncsu_odonimo`, `anncsu_civico` | La strada e il civico trovati in ANNCSU |
| `anncsu_progressivo_accesso` | L'identificativo ANNCSU del civico trovato |
| `anncsu_distanza_m` | Distanza in metri tra le coordinate del dataset e quelle ANNCSU |
| `anncsu_coordinate_identiche` | si/no: coordinate uguali a quelle ANNCSU (entro circa 5 cm) |
| `anncsu_codice_catastale`, `anncsu_comune` | Il comune riconosciuto |
| `anncsu_note` | Ambiguità, intervalli di civici, civici chilometrici, comuni non riconosciuti |

I CSV usano il separatore `;` e la codifica UTF-8 con BOM: si aprono
direttamente in Excel.

## Come funziona

### 1. Indice ANNCSU

Alla prima esecuzione lo script legge l'estrazione ANNCSU (27,4 milioni di civici
e 1,06 milioni di strade) e costruisce un database SQLite con, per ogni strada,
il nome originale e la forma normalizzata, e per ogni civico numero, esponente,
specificità (numerazione rossa/nera), progressivo e coordinate. Anche i nomi
delle strade in altra lingua (tedesco, sloveno, francese) sono indicizzati.

### 2. Comune

Il comune di ogni riga viene riconosciuto dal codice ISTAT (anche quello
alternativo), dal codice catastale o dal nome. Per i nomi sono gestiti accenti,
apostrofi, la forma `Roma (RM)` e i comuni omonimi (con la colonna della
provincia). Il confronto avviene per codice catastale, che non cambia quando
cambiano le province.

### 3. Scomposizione dell'indirizzo

Da un indirizzo completo vengono tolti CAP, nome del comune, provincia tra
parentesi, interno, scala e piano. Poi si separano strada, numero ed esponente.
Se l'indirizzo contiene più numeri (`Via 4 Novembre 12`, `Strada Provinciale 23
1`, `Piazza VII Novembre 1944 3`), lo script prova tutte le letture possibili e
sceglie quella in cui strada e civico esistono in ANNCSU. Vengono riconosciuti
`snc`, i civici chilometrici (`km 12,500`), gli intervalli (`12-14`) e la
numerazione rossa (`12r`).

### 4. Confronto della strada

In ordine:

1. **identica**: stesso testo di ANNCSU, ignorando maiuscole e spazi;
2. **scritta diversamente**: stessa forma normalizzata. La normalizzazione
   scioglie le abbreviazioni (`V.`, `V.le`, `P.zza`, `C.so`, `L.go`, `Loc.`,
   `Fraz.`, `C/da`, `F.lli`, `S.S.`...), uniforma accenti e apostrofi, riduce
   `San/Santa/Santo/S.` a una sola forma, converte numeri romani e in lettere
   (`XX`, `Venti`, `Secondo`), e in seconda battuta ignora articoli e
   preposizioni;
3. **simile**: nome incompleto (tutte le parole del nome più corto stanno nel più
   lungo, comprese le iniziali: `Via G. Verdi` → `Via Giuseppe Verdi`), nome e
   cognome invertiti, tipo di strada mancante (`Antonio Pizzuto` → `Via Antonio
   Pizzuto`), oppure somiglianza del solo nome (senza il tipo di strada) almeno
   pari alla soglia (errori di battitura). Le regole sono volutamente prudenti:
   - i numeri nel nome devono coincidere (`SP 71` non è `SP 47`);
   - parole come nord, sud, alto, basso, vecchia, nuova, traversa, località
     distinguono strade diverse e non vengono ignorate (`Via Appetito Alto` non
     diventa `Via dell'Appetito`);
   - un tipo di strada diverso è ammesso solo tra varianti (via/viale,
     piazza/piazzale): `Via Tolomei` non diventa `Piazza Tolomei`;
4. **ambigua**: più strade diverse corrispondono allo stesso modo (es. `Via Costa
   d'Orecchia` quando esistono `Via Inferiore` e `Via Superiore Costa
   d'Orecchia`). Lo script non sceglie a caso: la riga risulta STRADA NON
   TROVATA, con le alternative nelle note.

### 5. Confronto del civico

Il numero civico, con l'esponente, viene cercato su tutte le strade trovate (una
stessa strada può comparire più volte, per esempio in frazioni diverse). Se il
numero esiste solo con un esponente diverso, l'esito è CORRISPONDENTE con una
nota.

### Prove effettuate

Sugli **immobili delle amministrazioni comunali della Toscana** (open data MEF
2024, 166.037 righe, verificate in circa 35 secondi): un campione di strade non
trovate è stato controllato a mano. Sono risultate in gran parte strade davvero
assenti da ANNCSU o testi che non sono indirizzi (`Foglio 169, Part. 476`,
`parcheggio conad`, `Strada Senza Nome`). Un campione di abbinamenti "simili" è
stato controllato allo stesso modo, e le regole sono state rese più prudenti dove
producevano abbinamenti dubbi.

Su dati costruiti a partire dall'estrazione ANNCSU nazionale del 1° dicembre 2026:

- 15.000 indirizzi veri presi a caso da tutta Italia, scritti in vari modi
  (maiuscolo, minuscolo, abbreviati, con la virgola): tutti trovati tranne 26
  (25 righe di comuni senza nome nell'elenco o omonimi senza provincia, 1 strada
  lasciata senza abbinamento dalle regole prudenti);
- 5.000 indirizzi con strade inventate a Roma: nessun falso abbinamento;
- un dataset di prova con codici ANNCSU, coordinate copiate da ANNCSU e
  coordinate spostate di 20 metri, civici inesistenti e comuni non validi: tutti
  gli esiti come attesi;
- 33 casi difficili a Genova (nomi omessi, iniziali, errori di battitura,
  numerazione rossa, `XX Settembre`): 30 corretti; i 3 restanti sono ambiguità o
  errori pesanti, lasciati volutamente senza abbinamento.

## Come leggere i risultati

- **La percentuale di NON ALLINEATI è il dato principale.** Un dataset che usa
  davvero un indirizzario allineato ad ANNCSU ha pochissimi indirizzi diversi o
  assenti. Una quota alta di indirizzi *diversi* indica indirizzi compilati a
  mano o presi da un'altra fonte; una quota alta di *non presenti* indica
  indirizzi sbagliati, non aggiornati o mai censiti in ANNCSU.
- **CODICE ANNCSU** è l'unico esito che prova un legame diretto con ANNCSU: il
  dataset conserva l'identificativo del civico.
- **IDENTICO AD ANNCSU** è *compatibile* con un dataset alimentato da ANNCSU, ma
  non lo prova: un indirizzo scritto bene coincide con ANNCSU anche se viene da
  un'altra fonte. Il segnale è forte quando la quota è molto alta e le coordinate
  coincidono con quelle ANNCSU.
- **CORRISPONDENTE** indica indirizzi corretti ma scritti in modo diverso:
  quasi certamente non presi da ANNCSU. Il file `<nome>_forme_diverse.csv`
  mostra gli esempi da citare.
- **CIVICO NON IN ANNCSU** e **STRADA NON TROVATA** indicano indirizzi non
  allineati: errori nel dataset, strade o civici mai censiti, o un ANNCSU
  incompleto per quel comune. Prima di concludere, conviene controllare
  qualche caso a mano.

## Limiti

- Il confronto è sul testo e sui numeri, non sulla posizione: un indirizzo
  giusto con coordinate sbagliate risulta comunque trovato (la distanza nel
  file di uscita lo segnala).
- La somiglianza approssimata può, raramente, abbinare due strade diverse dai
  nomi molto simili. Con `--soglia-simile 0.95` si riduce il rischio,
  accettando qualche abbinamento in meno.
- I nomi di comune ambigui senza provincia (es. `San Teodoro`, che esiste in
  provincia di Messina e di Sassari) restano non verificabili: indicare la
  colonna della provincia o usare i codici.
- L'esito dipende dall'estrazione ANNCSU usata: un civico creato dopo la data
  dell'estrazione risulta CIVICO NON IN ANNCSU.

## Problemi frequenti

| Messaggio o problema | Causa e soluzione |
|---|---|
| `Non trovo una colonna con il comune` | Indicarla con `--col-comune` o `--col-cod-comune`, oppure usare `--comune` se il dataset è di un solo comune |
| `Non trovo una colonna con l'indirizzo` | Indicarla con `--col-indirizzo`, oppure `--col-odonimo` e `--col-civico` |
| Colonne scelte sbagliate | Controllare la riga `Colonne usate` e indicare quelle giuste con le opzioni `--col-...` |
| Molti `NON VERIFICABILE` con `nome sconosciuto` | Il comune è scritto in modo insolito: usare i codici o `--comune` |
| Caratteri strani nei nomi | Codifica non riconosciuta: provare `--encoding cp1252` o `--encoding utf-8` |
| `colonna ... non sembra in gradi` | Le coordinate sono in metri (UTM o altro): il confronto delle coordinate viene saltato, quello degli indirizzi no |
| La prima esecuzione è lenta | È la costruzione dell'indice ANNCSU (4-5 minuti, una volta sola per estrazione) |
