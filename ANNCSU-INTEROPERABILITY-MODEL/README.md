# anncsu_interop.py

Script Python che confronta le estrazioni mensili dell'indirizzario ANNCSU
(Archivio Nazionale dei Numeri Civici delle Strade Urbane) per capire **quali
comuni aggiornano i dati nel tempo** e quali, dopo un primo conferimento, non li
hanno più toccati.

Può incrociare i risultati con l'elenco dei comuni finanziati dal PNRR, misura
1.3.1 "PDND – ANNCSU – Comuni (maggio 2025)", e misurare cosa fanno i comuni
**dopo** aver ricevuto il contributo.

Usa solo la libreria standard di Python.

---

## Indice

1. [Requisiti](#requisiti)
2. [Dati in ingresso](#dati-in-ingresso)
3. [Uso rapido](#uso-rapido)
4. [Opzioni](#opzioni)
5. [Risultati](#risultati)
6. [Come funziona](#come-funziona)
7. [Come leggere i risultati](#come-leggere-i-risultati)
8. [Limiti](#limiti)
9. [Problemi frequenti](#problemi-frequenti)

---

## Requisiti

| | |
|---|---|
| Python | 3.8 o successivo, nessuna libreria esterna |
| Disco | circa 1,5 GB per ogni estrazione nazionale caricata |
| Tempo | circa 5-6 minuti per caricare un'estrazione nazionale (27 milioni di civici), circa 1-2 minuti per ogni confronto. Le estrazioni già caricate non vengono rilette |
| Memoria | modesta: i dati vengono tenuti su disco in un database SQLite |

## Dati in ingresso

### 1. Estrazioni ANNCSU (obbligatorie, almeno 2 per i confronti)

Si scaricano dagli open data ANNCSU (pagina *Accedi ai servizi di download
massivo in Open data*):

- nazionale: `https://anncsu.open.agenziaentrate.gov.it/age-inspire/opendata/anncsu/getds.php?INDIR_ITA`
- regionali: stesso indirizzo con `INDIR_ABRU`, `INDIR_LOMB`, `INDIR_VALL`, ecc.

Ogni zip contiene un file `INDIR_<AMBITO>_yyyymmdd.csv`. **Il download dà solo
l'estrazione più recente**, aggiornata una volta al mese: per costruire una
serie storica bisogna scaricarla e conservarla ogni mese.

- Gli zip **non vanno estratti**: lo script legge il CSV direttamente al loro
  interno.
- Il nome dello zip non conta: la data viene presa dal nome del CSV contenuto.
- Sono accettati anche CSV già estratti.

Formato del CSV: separatore `;`, codifica UTF-8, intestazione presente. Rispetto
ai metadati ufficiali (`metadata_indirizzario.json`) i file reali hanno in più
la colonna `LOCALITA'`, che lo script gestisce.

### 2. Elenco dei comuni finanziati dal PNRR (facoltativo)

File `candidature_finanziate_131.csv` degli open data PA digitale 2026,
aggiornato ogni giorno:

```
https://raw.githubusercontent.com/teamdigitale/padigitale2026-opendata/main/data/candidature_finanziate_131.csv
```

Contiene tutti gli avvisi della misura 1.3.1: lo script tiene solo le righe
dell'avviso ANNCSU. Per ogni comune riporta lo stato della candidatura:

| Stato | Significato |
|---|---|
| `E` | contributo erogato (progetto completato e pagato), con data di erogazione |
| `A` | finanziato, contributo non ancora erogato |
| `R` | rinuncia |

### 3. Elenco ISTAT dei comuni (facoltativo)

Il CSV "Elenco comuni italiani" di ISTAT aggiunge nome, provincia e regione a
tutti i comuni, non solo agli aderenti al PNRR, e attiva la tabella per regione.

## Uso rapido

Struttura consigliata:

```
cartella_di_lavoro/
├── anncsu_interop.py
├── candidature_finanziate_131.csv
└── dati/
    ├── estrazione_settembre.zip
    ├── estrazione_ottobre.zip
    └── estrazione_novembre.zip
```

Analisi nazionale con incrocio PNRR:

```
python3 anncsu_interop.py dati --pnrr candidature_finanziate_131.csv
```

Su Windows usare `python` al posto di `python3`.

Dettaglio di un solo comune, con l'elenco dei singoli civici cambiati:

```
python3 anncsu_interop.py dati --pnrr candidature_finanziate_131.csv --comune F551
```

Quando arriva una nuova estrazione basta metterla in `dati/` e rilanciare lo
stesso comando: viene caricata solo quella nuova.

## Opzioni

| Opzione | Descrizione |
|---|---|
| `input` | Una o più cartelle (cercate anche nelle sottocartelle), file `.zip` o `.csv` |
| `--out CARTELLA` | Cartella dei risultati (predefinita: `anncsu_out`) |
| `--pnrr FILE` | `candidature_finanziate_131.csv`: incrocia con i comuni finanziati dal PNRR |
| `--elenco-comuni FILE` | CSV ISTAT dei comuni: aggiunge nome, provincia, regione e la tabella per regione |
| `--comune COMUNE` | Limita l'analisi a un comune. Accetta il codice ISTAT (`048028`), il codice catastale (`F551`) o il nome tra virgolette (`"Montelupo Fiorentino"`, solo con `--pnrr` o `--elenco-comuni`). Si può ripetere per più comuni. Aggiunge l'elenco dei singoli civici cambiati |
| `--ambito CODICE` | Quale ambito analizzare se nella cartella ci sono file diversi: `ITA` (predefinito) oppure un codice regionale (`VALL`, `LOMB`, ...) |
| `--criterio tutte\|strutturali` | `tutte` (predefinito): conta qualsiasi modifica. `strutturali`: conta solo civici aggiunti o rimossi. Utile se ANNCSU ha fatto un ricalcolo massivo di coordinate o nomi |
| `--soglia-massiva N` | Quota di comuni modificati nello stesso periodo oltre la quale lo script segnala un possibile intervento massivo (predefinita: `0.6`) |

## Risultati

Nella cartella `--out` (predefinita `anncsu_out/`):

| File | Contenuto |
|---|---|
| `riepilogo.txt` | Il riepilogo stampato a schermo |
| `comuni_riepilogo.csv` | Una riga per comune (vedi sotto) |
| `variazioni_per_periodo.csv` | Una riga per comune e periodo: civici aggiunti (e quanti con coordinate), rimossi, modificati |
| `periodi.csv` | Totali per periodo e segnalazione di possibili interventi massivi |
| `comuni_assenti.csv` | Solo con `--elenco-comuni`: comuni dell'elenco ISTAT che non compaiono in ANNCSU |
| `anncsu.sqlite` | Memoria di lavoro: **non cancellarla**, evita di ricaricare le estrazioni |

Con `--comune` i risultati vanno in una sottocartella, ad esempio
`anncsu_out/comune_048028/`, e c'è un file in più:

| File | Contenuto |
|---|---|
| `dettaglio_civici.csv` | Un civico per riga: AGGIUNTO, RIMOSSO o MODIFICATO, con via, località, numero, coordinate e metodo prima e dopo, e cosa è cambiato |

I CSV usano il separatore `;` e la codifica UTF-8 con BOM: si aprono
direttamente in Excel.

### Colonne principali di `comuni_riepilogo.csv`

| Colonna | Significato |
|---|---|
| `codice_istat`, `codice_belfiore`, `comune`, `provincia`, `regione` | Identificazione |
| `classe` | STATICO, OCCASIONALE, RICORRENTE o NON CLASSIFICABILE (vedi sotto) |
| `periodi_osservati`, `periodi_con_variazioni`, `ultima_variazione_entro` | Attività nel tempo |
| `accessi_prima`, `accessi_ultima`, `delta_accessi` | Numero di civici nella prima e nell'ultima estrazione |
| `classe_dimensione` | Fascia per numero di civici |
| `accessi_con_coord`, `perc_con_coord` | Copertura delle coordinate nell'ultima estrazione |
| `metodo_1` … `metodo_5`, `metodo_vuoto_altro` | Civici per metodo di rilevazione delle coordinate |
| `tot_aggiunti`, `tot_rimossi`, `tot_mod_coord`, `tot_mod_civico`, `tot_mod_odonimo` | Totali delle variazioni su tutti i periodi |
| `tot_aggiunti_con_coord` | Civici aggiunti già con coordinate |
| `tot_coord_aggiunte_a_civici_esistenti` | Civici che prima non avevano coordinate e poi le hanno avute |
| `pnrr_anncsu`, `pnrr_importo`, `pnrr_data_finanziamento`, `pnrr_data_erogazione` | Dati PNRR (con `--pnrr`) |
| `periodi_dopo_erogazione`, `periodi_dopo_erogazione_con_variazioni` | Attività nei periodi che iniziano dopo l'erogazione |
| `civici_aggiunti_dopo_erogazione`, `di_cui_con_coord` | Civici nuovi dopo l'erogazione e quanti con coordinate |
| `coord_aggiunte_dopo_erogazione` | Coordinate aggiunte a civici esistenti dopo l'erogazione |

## Come funziona

### Confronto tra estrazioni

Il dataset non contiene una data di ultima modifica, quindi l'attività si
deduce confrontando estrazioni successive. Per ogni coppia di estrazioni
consecutive e per ogni comune (`CODICE_ISTAT`), ogni civico viene identificato
da `PROGRESSIVO_ACCESSO`, l'identificativo nazionale dell'accesso, e viene
classificato come:

- **aggiunto**: presente nella nuova estrazione e non nella precedente;
- **rimosso**: presente nella precedente e non nella nuova;
- **modificato**, distinguendo tre gruppi di campi:
  - coordinate: `COORD_X_COMUNE`, `COORD_Y_COMUNE`, `QUOTA`, `METODO`
  - civico: `CODICE_COMUNALE_ACCESSO`, `CIVICO`, `ESPONENTE`, `SPECIFICITA`,
    `METRICO`, `PROGRESSIVO_SNC`
  - odonimo: `PROGRESSIVO_NAZIONALE`, `CODICE_COMUNALE`, `ODONIMO`,
    `LOCALITA'`, `DIZIONE_LINGUA1`, `DIZIONE_LINGUA2`

Le coordinate vengono normalizzate prima del confronto: virgola o punto
decimale, 6 decimali (circa 10 cm). Così una diversa formattazione dello stesso
numero non conta come modifica.

Ogni estrazione caricata viene salvata in `anncsu.sqlite` come impronte (hash)
dei gruppi di campi, non come testo completo. Il confronto tra due estrazioni
nazionali richiede circa un minuto.

### Classi di attività

Calcolate sui periodi in cui il comune è presente in entrambe le estrazioni:

| Classe | Criterio |
|---|---|
| STATICO | nessuna variazione in nessun periodo |
| OCCASIONALE | variazioni in metà dei periodi o meno |
| RICORRENTE | variazioni in più della metà dei periodi |
| NON CLASSIFICABILE | comune presente in una sola estrazione |

Con `--criterio strutturali` contano solo i civici aggiunti o rimossi.

### Incrocio con il PNRR

- L'abbinamento avviene per codice ISTAT. Se non riesce, si usa il codice
  catastale ricavato dal codice IPA (`c_XXXX`). Serve per i comuni il cui codice
  ISTAT è cambiato, come quelli sardi dopo il riordino delle province: con
  l'estrazione di dicembre 2026, 211 abbinamenti su 5.432 avvengono così.
- Per i comuni con contributo erogato, lo script considera solo i **periodi che
  iniziano dopo la data di erogazione** e conta:
  - se ci sono state variazioni;
  - quanti civici sono stati aggiunti e **quanti di questi avevano già le
    coordinate**;
  - quante coordinate sono state aggiunte a civici già esistenti.

Il riepilogo divide i comuni che hanno aggiunto civici dopo l'erogazione in tre
gruppi: tutti i civici nuovi con coordinate, nessuno con coordinate, in parte.

### Segnalazione di interventi massivi

Se in un periodo cambia una quota molto alta di comuni (oltre il 60%, con almeno
50 comuni presenti), lo script lo segnala: probabilmente è un ricalcolo o una
riformattazione fatti da ANNCSU, non un'attività dei comuni. In quel caso
conviene rilanciare con `--criterio strutturali`.

## Come leggere i risultati

- **Le classi vanno lette insieme alla dimensione del comune.** Un comune
  piccolo può non avere nessun civico nuovo per mesi. I civici nuovi arrivano
  spesso a gruppi, legati a pratiche edilizie: un singolo intervento può
  produrre diversi numeri insieme.
- **"Nessuna variazione" non vuol dire "conferimento una tantum"**: vuol dire
  "nessun segnale di gestione continua". Il campione informativo sono i comuni
  che hanno **aggiunto civici** nel periodo osservato.
- **Più il periodo è lungo, più i risultati sono affidabili.** Con 2-3 mesi
  molti comuni medi e piccoli non hanno avuto occasione di modificare nulla.
- **Coordinate sui civici nuovi.** Un comune che aggiunge civici senza
  coordinate dopo aver completato il progetto PNRR ha smesso di mantenere il
  dato, qualunque canale usi. Un comune che li aggiunge con le coordinate lo
  mantiene.

## Limiti

- **Il dataset non dice da quale canale arriva un dato.** Una modifica può
  venire dai servizi PDND, dal Portale per i Comuni (che ha i campi per le
  coordinate, non obbligatori) o da caricamenti massivi. Lo script misura la
  **gestione nel tempo del dato**, non l'uso della PDND.
- L'estrazione open data è mensile: modifiche fatte e annullate nello stesso
  mese non sono visibili.
- I comuni pagati dopo l'inizio dell'ultimo periodo disponibile non sono
  osservabili dopo l'erogazione finché non arrivano estrazioni successive.
- Alcuni comuni dell'elenco PNRR possono non trovare corrispondenza in ANNCSU:
  6 su 5.432 con l'estrazione di dicembre 2026. Lo script li elenca.

## Problemi frequenti

| Messaggio o problema | Causa e soluzione |
|---|---|
| `Nessuna estrazione INDIR_<AMBITO>_yyyymmdd.csv trovata` | Dentro gli zip il CSV deve chiamarsi `INDIR_ITA_` (o un codice regionale) seguito da una data a 8 cifre |
| `Trovati file di ambiti diversi` | Nella cartella ci sono sia file nazionali sia regionali: scegliere con `--ambito` |
| `estrazione ... duplicata` | Due file con la stessa data: viene usato il primo trovato |
| `Comune '...' non trovato` | Usare il codice ISTAT a 6 cifre o il codice catastale. Il nome funziona solo con `--pnrr` (per i comuni aderenti) o con `--elenco-comuni` |
| `probabile intervento massivo` | Rilanciare con `--criterio strutturali` |
| `python3 non è riconosciuto` (Windows) | Usare `python`, oppure reinstallare Python spuntando "Add Python to PATH" |
| Lo script ricarica estrazioni già caricate | Succede dopo l'aggiornamento da una versione precedente dello script: la cache viene ricostruita una volta sola |
