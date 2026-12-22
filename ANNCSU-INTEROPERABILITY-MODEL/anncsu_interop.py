#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
anncsu_interop.py - Analisi dell'"attivita'" dei comuni su ANNCSU confrontando
estrazioni successive dell'indirizzario (INDIR_<AMBITO>_yyyymmdd.csv, es.
INDIR_ITA_20261201.csv o INDIR_VALL_20261201.csv, anche dentro zip).

Domanda: quanti comuni aggiornano davvero i dati nel tempo (indizio di un
flusso interoperabile, es. via PDND) e quanti hanno fatto un solo conferimento
e poi non hanno piu' toccato nulla?

Solo libreria standard. Python >= 3.8.

USO
  python3 anncsu_interop.py CARTELLA_O_FILE [ALTRI ...] [--out anncsu_out]
                            [--elenco-comuni Elenco-comuni-italiani.csv]
                            [--criterio tutte|strutturali]

  - Accetta cartelle (cercate ricorsivamente), file .zip e file .csv.
  - Dentro gli zip cerca i file INDIR_<AMBITO>_yyyymmdd.csv; di default analizza
    il nazionale (ITA), con --ambito VALL, LOMB... un file regionale.
  - --pnrr candidature_finanziate_131.csv (open data PA digitale 2026,
    github.com/teamdigitale/padigitale2026-opendata, cartella data/) incrocia
    con i comuni finanziati dall'avviso 1.3.1 ANNCSU (maggio 2025) e conta le
    variazioni avvenute DOPO la data di erogazione del contributo.
  - --comune 058091 (o H501, o "Roma" con --pnrr/--elenco-comuni) limita
    l'analisi a uno o piu' comuni e aggiunge l'elenco dei singoli civici
    cambiati (risultati in OUT/comune_<codice>/).
  - Le estrazioni gia' caricate restano in cache (OUT/anncsu.sqlite): quando
    arriva un nuovo file basta rilanciare, viene caricato solo quello.

COSA MISURA
  Per ogni coppia di estrazioni consecutive e per ogni comune (CODICE_ISTAT):
    aggiunti    accessi (civici) presenti nella nuova e non nella precedente
    rimossi     accessi spariti
    mod_coord   accessi con coordinate/quota/metodo cambiati
    mod_civico  accessi con numero/esponente/specificita'/metrico/SNC cambiati
    mod_odonimo accessi il cui odonimo (nome strada, codici strada) e' cambiato
  La chiave dell'accesso e' PROGRESSIVO_ACCESSO (identificativo nazionale).

CLASSI (sui periodi in cui il comune e' presente in entrambe le estrazioni)
  STATICO      nessuna variazione in nessun periodo
  OCCASIONALE  variazioni in meta' dei periodi o meno
  RICORRENTE   variazioni in piu' della meta' dei periodi
  Con --criterio strutturali contano solo aggiunti/rimossi (utile se c'e'
  stato un ricalcolo massivo di coordinate o nomi lato ANNCSU).

LIMITI (da dichiarare nell'articolo)
  - Il dataset non dice COME e' arrivato il dato: una variazione puo' venire
    dall'API via PDND, dal portale web ANNCSU o da caricamenti massivi.
    "Attivo" e' quindi un indizio di gestione continua, non una prova di PDND.
  - Un piccolo comune puo' legittimamente non avere nuovi civici in 3 mesi:
    leggere le classi insieme alla dimensione (n. accessi).
"""

import argparse
import codecs
import csv
import hashlib
import io
import os
import re
import sqlite3
import sys
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime

csv.field_size_limit(10 * 1024 * 1024)

# Ordine dei campi da metadata_indirizzario.json (usato solo se manca l'intestazione)
CAMPI = [
    "CODICE_COMUNE", "CODICE_ISTAT", "PROGRESSIVO_NAZIONALE", "CODICE_COMUNALE",
    "ODONIMO", "DIZIONE_LINGUA1", "DIZIONE_LINGUA2", "PROGRESSIVO_ACCESSO",
    "CODICE_COMUNALE_ACCESSO", "CIVICO", "ESPONENTE", "SPECIFICITA", "METRICO",
    "PROGRESSIVO_SNC", "COORD_X_COMUNE", "COORD_Y_COMUNE", "QUOTA", "METODO",
]
G_COORD = ["COORD_X_COMUNE", "COORD_Y_COMUNE", "QUOTA", "METODO"]
G_CIVICO = ["CODICE_COMUNALE_ACCESSO", "CIVICO", "ESPONENTE", "SPECIFICITA",
            "METRICO", "PROGRESSIVO_SNC"]
G_ODONIMO = ["PROGRESSIVO_NAZIONALE", "CODICE_COMUNALE", "ODONIMO", "LOCALITA'",
             "DIZIONE_LINGUA1", "DIZIONE_LINGUA2"]
# campi letti se presenti (LOCALITA' c'e' nei file reali ma non nei metadati)
CAMPI_LETTI = CAMPI + ["LOCALITA'"]

RE_NOME = re.compile(r"INDIR_([A-Z]+)_(\d{8})\.csv$", re.IGNORECASE)
CLASSI_DIM = [(500, "<500"), (2000, "500-1.999"), (10000, "2.000-9.999"),
              (50000, "10.000-49.999"), (float("inf"), ">=50.000")]
BATCH = 50000


# --------------------------------------------------------------------------- util
def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", file=sys.stderr, flush=True)


def h64(parts):
    """Hash stabile a 64 bit con segno (entra in un INTEGER sqlite)."""
    d = hashlib.blake2b("\x1f".join(parts).encode("utf-8", "replace"),
                        digest_size=8).digest()
    return int.from_bytes(d, "big", signed=True)


def num(v, dec):
    """Normalizza un numero (virgola o punto) per non contare come modifiche
    semplici differenze di formattazione."""
    v = v.strip()
    if not v:
        return ""
    try:
        return f"{float(v.replace(',', '.')):.{dec}f}"
    except ValueError:
        return v


def classe_dim(n):
    for soglia, etichetta in CLASSI_DIM:
        if n < soglia:
            return etichetta
    return CLASSI_DIM[-1][1]


def pct(a, b):
    return f"{100.0 * a / b:.1f}%" if b else "n/d"


# ------------------------------------------------------------ ricerca dei file
class Snapshot:
    def __init__(self, ambito, data, origine, membro=None):
        self.ambito = ambito      # ITA, VALL, LOMB, ...
        self.data = data          # 'yyyymmdd'
        self.origine = origine    # percorso zip o csv
        self.membro = membro      # nome dentro lo zip (None se csv diretto)

    @property
    def etichetta(self):
        return f"{self.data[:4]}-{self.data[4:6]}-{self.data[6:]}"

    def descr(self):
        return f"{self.origine}" + (f" -> {self.membro}" if self.membro else "")

    def apri_binario(self):
        if self.membro is None:
            return open(self.origine, "rb"), None
        z = zipfile.ZipFile(self.origine)
        return z.open(self.membro), z


def trova_snapshot(percorsi, ambito=None):
    file_ = []
    for p in percorsi:
        if os.path.isdir(p):
            for radice, _, nomi in os.walk(p):
                for n in sorted(nomi):
                    file_.append(os.path.join(radice, n))
        elif os.path.isfile(p):
            file_.append(p)
        else:
            log(f"ATTENZIONE: {p} non trovato, ignorato")
    tutti = []
    for f in file_:
        base = os.path.basename(f)
        if base.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(f) as z:
                    for m in z.namelist():
                        mm = RE_NOME.search(os.path.basename(m))
                        if mm:
                            tutti.append(Snapshot(mm.group(1).upper(), mm.group(2), f, m))
            except zipfile.BadZipFile:
                log(f"ATTENZIONE: {f} non e' uno zip valido, ignorato")
        else:
            mm = RE_NOME.search(base)
            if mm:
                tutti.append(Snapshot(mm.group(1).upper(), mm.group(2), f))
    ambiti = sorted({s.ambito for s in tutti})
    if ambito is None:
        if "ITA" in ambiti:
            ambito = "ITA"
        elif len(ambiti) == 1:
            ambito = ambiti[0]
        elif ambiti:
            sys.exit("Trovati file di ambiti diversi (" + ", ".join(ambiti) +
                     "): scegli con --ambito, es. --ambito ITA")
    if len(ambiti) > 1:
        log(f"Ambiti trovati: {', '.join(ambiti)}; analizzo solo {ambito}")
    trovati = {}
    for s in tutti:
        if s.ambito == ambito:
            _aggiungi(trovati, s)
    for d in trovati:
        datetime.strptime(d, "%Y%m%d")  # valida la data nel nome
    return [trovati[d] for d in sorted(trovati)]


def _aggiungi(trovati, s):
    if s.data in trovati:
        log(f"ATTENZIONE: estrazione {s.data} duplicata ({s.descr()}), "
            f"uso {trovati[s.data].descr()}")
    else:
        trovati[s.data] = s


# --------------------------------------------------------- lettura di un CSV
def rileva_formato(snap):
    """(codifica, separatore) dai primi 2 MB del file."""
    fb, z = snap.apri_binario()
    campione = fb.read(2 * 1024 * 1024)
    fb.close()
    try:
        codecs.getincrementaldecoder("utf-8")().decode(campione, final=False)
        enc = "utf-8-sig"
    except UnicodeDecodeError:
        enc = "latin-1"
    testo = campione.decode(enc, errors="replace")
    prima = testo.splitlines()[0] if testo else ""
    conteggi = {s: prima.count(s) for s in [";", ",", "|", "\t"]}
    sep = max(conteggi, key=conteggi.get)
    if conteggi[sep] == 0:
        raise ValueError(f"impossibile riconoscere il separatore in {snap.descr()}")
    if z is not None:
        z.close()
    return enc, sep


def apri_csv(snap):
    """Restituisce (lettore csv, intestazione normalizzata, oggetti da chiudere)."""
    enc, sep = rileva_formato(snap)
    fb, z2 = snap.apri_binario()
    tw = io.TextIOWrapper(fb, encoding=enc, errors="replace", newline="")
    r = csv.reader(tw, delimiter=sep, quotechar='"')
    prima_riga = next(r)
    norm = [c.strip().strip('"').lstrip("\ufeff").upper() for c in prima_riga]
    if "CODICE_ISTAT" in norm and "PROGRESSIVO_ACCESSO" in norm:
        header = norm
        righe = r
    else:
        log(f"  nessuna intestazione riconosciuta: uso l'ordine dei metadati")
        header = CAMPI
        righe = _con_prima(prima_riga, r)
    mancanti = [c for c in CAMPI if c not in header]
    if mancanti:
        log(f"  ATTENZIONE: campi assenti nel file: {', '.join(mancanti)}")
    log(f"  codifica={enc} separatore={sep!r}")
    return righe, header, [tw, z2]


def _con_prima(prima, resto):
    yield prima
    yield from resto


# -------------------------------------------------------------- database cache
SQL_DIFF = """
    CREATE TABLE IF NOT EXISTS diff(
        da TEXT, a TEXT, istat TEXT, aggiunti INTEGER, rimossi INTEGER,
        mod_coord INTEGER, mod_civico INTEGER, mod_odonimo INTEGER,
        mod_righe INTEGER, aggiunti_xy INTEGER, coord_aggiunte INTEGER,
        PRIMARY KEY(da, a, istat));
    CREATE TABLE IF NOT EXISTS diff_fatti(da TEXT, a TEXT, PRIMARY KEY(da, a));
"""


def apri_db(path):
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute("PRAGMA cache_size=-512000")  # ~500 MB
    con.executescript("""
        CREATE TABLE IF NOT EXISTS snapshot(
            data TEXT PRIMARY KEY, origine TEXT, righe INTEGER,
            duplicati INTEGER, scartate INTEGER, caricato_il TEXT);
        CREATE TABLE IF NOT EXISTS stats(
            data TEXT, istat TEXT, belfiore TEXT, n INTEGER, n_coord INTEGER,
            m1 INTEGER, m2 INTEGER, m3 INTEGER, m4 INTEGER, m5 INTEGER,
            m_altro INTEGER, PRIMARY KEY(data, istat));
    """ + SQL_DIFF)
    colonne = [r[1] for r in con.execute("PRAGMA table_info(diff)")]
    if "aggiunti_xy" not in colonne:  # cache di una versione precedente
        con.executescript("DROP TABLE diff; DROP TABLE diff_fatti;" + SQL_DIFF)
    return con


def gia_caricato(con, data):
    if not con.execute("SELECT 1 FROM snapshot WHERE data=?", (data,)).fetchone():
        return False
    colonne = [r[1] for r in con.execute(f"PRAGMA table_info(s_{data})")]
    return "xy" in colonne  # cache di una versione precedente: va ricaricata


def carica(con, snap):
    tab = f"s_{snap.data}"
    log(f"Carico {snap.etichetta}: {snap.descr()}")
    t0 = time.time()
    con.execute(f"DROP TABLE IF EXISTS {tab}")
    con.execute("DELETE FROM stats WHERE data=?", (snap.data,))
    con.execute(f"""CREATE TABLE {tab}(
        istat TEXT NOT NULL, k INTEGER NOT NULL,
        hc INTEGER, hv INTEGER, ho INTEGER, xy INTEGER,
        PRIMARY KEY(istat, k)) WITHOUT ROWID""")

    righe, header, da_chiudere = apri_csv(snap)
    idx = {c: header.index(c) if c in header else None for c in CAMPI_LETTI}

    def g(row, campo):
        i = idx[campo]
        return row[i].strip() if i is not None and i < len(row) else ""

    stats = defaultdict(lambda: [ "", 0, 0, 0, 0, 0, 0, 0, 0])
    lotto, tot, dup, scartate = [], 0, 0, 0
    sql = f"INSERT OR IGNORE INTO {tab} VALUES (?,?,?,?,?,?)"
    try:
        for row in righe:
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            istat = g(row, "CODICE_ISTAT")
            if not istat:
                scartate += 1
                continue
            if istat.isdigit():
                istat = istat.zfill(6)
            pa = g(row, "PROGRESSIVO_ACCESSO")
            if pa.isdigit():
                k = int(pa)
            else:  # chiave di ripiego, sempre negativa per non collidere
                k = -(h64([g(row, c) for c in ["PROGRESSIVO_NAZIONALE"] + G_CIVICO])
                      & 0x7FFFFFFFFFFFFFFF) - 1
            x = num(g(row, "COORD_X_COMUNE"), 6)
            y = num(g(row, "COORD_Y_COMUNE"), 6)
            q = num(g(row, "QUOTA"), 1)
            met = g(row, "METODO")
            hc = h64([x, y, q, met])
            hv = h64([g(row, c) for c in G_CIVICO])
            ho = h64([g(row, c).upper() for c in G_ODONIMO])
            try:
                xy = 1 if float(x or 0) != 0 and float(y or 0) != 0 else 0
            except ValueError:
                xy = 0
            lotto.append((istat, k, hc, hv, ho, xy))

            s = stats[istat]
            if not s[0]:
                s[0] = g(row, "CODICE_COMUNE")
            s[1] += 1
            s[2] += xy
            if met in ("1", "2", "3", "4", "5"):
                s[2 + int(met)] += 1
            else:
                s[8] += 1

            if len(lotto) >= BATCH:
                cur = con.executemany(sql, lotto)
                dup += len(lotto) - cur.rowcount
                tot += len(lotto)
                lotto.clear()
                if tot % 1000000 == 0:
                    log(f"  {tot:,} righe...")
        if lotto:
            cur = con.executemany(sql, lotto)
            dup += len(lotto) - cur.rowcount
            tot += len(lotto)
    finally:
        for o in da_chiudere:
            if o is not None:
                o.close()

    con.executemany("INSERT INTO stats VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [(snap.data, k, *v) for k, v in stats.items()])
    con.execute("INSERT OR REPLACE INTO snapshot VALUES (?,?,?,?,?,?)",
                (snap.data, snap.descr(), tot, dup, scartate,
                 datetime.now().isoformat(timespec="seconds")))
    # i confronti che coinvolgono questa estrazione vanno ricalcolati
    con.execute("DELETE FROM diff WHERE da=? OR a=?", (snap.data, snap.data))
    con.execute("DELETE FROM diff_fatti WHERE da=? OR a=?", (snap.data, snap.data))
    con.commit()
    log(f"  {tot:,} righe, {len(stats):,} comuni, {dup:,} chiavi duplicate, "
        f"{scartate:,} scartate ({time.time() - t0:.0f}s)")
    if dup:
        log("  NB: le righe con PROGRESSIVO_ACCESSO ripetuto nello stesso "
            "comune sono state contate una volta sola")


def confronta(con, da, a):
    if con.execute("SELECT 1 FROM diff_fatti WHERE da=? AND a=?", (da, a)).fetchone():
        return
    log(f"Confronto {da} -> {a}")
    t0 = time.time()
    A, B = f"s_{da}", f"s_{a}"
    ris = defaultdict(lambda: [0, 0, 0, 0, 0, 0, 0, 0])
    for istat, n, nxy in con.execute(f"""
            SELECT b.istat, COUNT(*), SUM(b.xy) FROM {B} b
            LEFT JOIN {A} x ON x.istat=b.istat AND x.k=b.k
            WHERE x.k IS NULL GROUP BY b.istat"""):
        ris[istat][0] = n
        ris[istat][6] = nxy or 0
    for istat, n in con.execute(f"""
            SELECT x.istat, COUNT(*) FROM {A} x
            LEFT JOIN {B} b ON b.istat=x.istat AND b.k=x.k
            WHERE b.k IS NULL GROUP BY x.istat"""):
        ris[istat][1] = n
    for istat, c, v, o, r, cxy in con.execute(f"""
            SELECT x.istat, SUM(x.hc<>b.hc), SUM(x.hv<>b.hv), SUM(x.ho<>b.ho),
                   SUM(x.hc<>b.hc OR x.hv<>b.hv OR x.ho<>b.ho),
                   SUM(x.xy=0 AND b.xy=1)
            FROM {A} x JOIN {B} b ON b.istat=x.istat AND b.k=x.k
            GROUP BY x.istat"""):
        ris[istat][2:6] = [c, v, o, r]
        ris[istat][7] = cxy
    con.executemany("INSERT OR REPLACE INTO diff VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [(da, a, k, *v) for k, v in ris.items()])
    con.execute("INSERT OR REPLACE INTO diff_fatti VALUES (?,?)", (da, a))
    con.commit()
    log(f"  fatto ({time.time() - t0:.0f}s)")


# ------------------------------------------------------- anagrafica (opzionale)
def leggi_elenco_comuni(path):
    """Legge l'elenco comuni ISTAT (o un CSV con colonne simili).
    Cerca le colonne per nome, quindi e' tollerante alle versioni del file."""
    raw = open(path, "rb").read()
    try:
        testo = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        testo = raw.decode("latin-1")
    prima = testo.splitlines()[0]
    sep = max([";", ",", "\t", "|"], key=prima.count)
    r = csv.reader(io.StringIO(testo), delimiter=sep)
    head = [h.strip().lower() for h in next(r)]

    def trova(*chiavi):
        for ch in chiavi:
            for i, h in enumerate(head):
                if ch in h:
                    return i
        return None

    i_cod = trova("codice comune formato alfanumerico", "codice istat", "pro_com_t",
                  "codice comune")
    i_nome = trova("denominazione in italiano", "denominazione (italiana e straniera)",
                   "denominazione comune", "comune", "denominazione")
    i_prov = trova("sigla automobilistica", "sigla provincia", "provincia")
    i_reg = trova("denominazione regione", "regione")
    if i_cod is None or i_nome is None:
        log("ATTENZIONE: nell'elenco comuni non trovo codice e/o denominazione: ignorato")
        return {}
    out = {}
    for row in r:
        if len(row) <= max(i_cod, i_nome):
            continue
        cod = row[i_cod].strip()
        if cod.isdigit():
            cod = cod.zfill(6)
        out[cod] = (row[i_nome].strip(),
                    row[i_prov].strip() if i_prov is not None and i_prov < len(row) else "",
                    row[i_reg].strip() if i_reg is not None and i_reg < len(row) else "")
    log(f"Elenco comuni: {len(out):,} voci")
    return out


STATI_PNRR = {"E": "PNRR completato (erogato)", "A": "PNRR finanziato, non ancora erogato",
              "R": "PNRR rinuncia", "": "Non aderente al PNRR ANNCSU"}
PRIORITA_STATO = {"E": 3, "A": 2, "R": 1}


def leggi_pnrr(path):
    """Legge candidature_finanziate_131.csv (open data PA digitale 2026:
    github.com/teamdigitale/padigitale2026-opendata) e tiene solo l'avviso ANNCSU.
    Restituisce {codice_istat: dict}."""
    raw = open(path, "rb").read()
    try:
        testo = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        testo = raw.decode("latin-1")
    prima = testo.splitlines()[0]
    sep = max([",", ";", "\t"], key=prima.count)
    out = {}
    for r in csv.DictReader(io.StringIO(testo), delimiter=sep):
        if "ANNCSU" not in (r.get("avviso") or "").upper():
            continue
        if (r.get("tipologia_ente") or "").strip().lower() not in ("comuni", "comune"):
            continue
        cod = (r.get("cod_comune") or "").strip()
        if cod.isdigit():
            cod = cod.zfill(6)
        stato = (r.get("stato_candidatura") or "").strip().upper()
        ipa = (r.get("codice_ipa") or "").strip()
        voce = {
            "belfiore": ipa[2:].upper() if ipa.lower().startswith("c_") else "",
            "stato": stato,
            "data_stato": (r.get("data_stato_candidatura") or "").strip(),
            "data_finanziamento": (r.get("data_finanziamento") or "").strip(),
            "importo": (r.get("importo_finanziamento") or "").strip(),
            "finestra": (r.get("numero_finestra_temporale") or "").strip(),
            "comune": (r.get("comune") or "").strip(),
            "provincia": (r.get("provincia") or "").strip(),
            "regione": (r.get("regione") or "").strip(),
        }
        vecchia = out.get(cod)
        if vecchia is None or PRIORITA_STATO.get(stato, 0) > PRIORITA_STATO.get(vecchia["stato"], 0):
            out[cod] = voce
    log(f"PNRR ANNCSU: {len(out):,} comuni nell'elenco "
        + ", ".join(f"{k}={v}" for k, v in sorted(Counter(x['stato'] for x in out.values()).items())))
    return out


# ------------------------------------------------------------------- analisi
def risolvi_comuni(valori, comuni, stats, anagr, pnrr):
    """Trasforma codici ISTAT, codici catastali o nomi in codici ISTAT presenti."""
    presenti = set(comuni)
    bf2istat = {v[0].upper(): istat for (d, istat), v in stats.items() if v[0]}
    nomi = defaultdict(set)
    for cod, (nome, _, _) in anagr.items():
        nomi[nome.lower()].add(cod)
    for cod, v in pnrr.items():
        if v.get("comune"):
            nomi[v["comune"].lower()].add(cod)
    scelti = []
    for val in valori:
        v = val.strip()
        if v.isdigit() and v.zfill(6) in presenti:
            trovati = {v.zfill(6)}
        elif v.upper() in bf2istat:
            trovati = {bf2istat[v.upper()]}
        else:
            trovati = {c for c in nomi.get(v.lower(), set()) if c in presenti}
            if not trovati:
                simili = sorted(n for n in nomi if v.lower() in n)
                if simili:
                    log(f"'{val}': nome non esatto. Forse: " + ", ".join(simili[:10]))
        if not trovati:
            sys.exit(f"Comune '{val}' non trovato. Usa il codice ISTAT (6 cifre) o il "
                     f"codice catastale (es. H501); i nomi funzionano solo con --pnrr "
                     f"(comuni aderenti) o --elenco-comuni.")
        if len(trovati) > 1:
            sys.exit(f"'{val}' e' ambiguo ({', '.join(sorted(trovati))}): usa il codice ISTAT.")
        scelti.extend(trovati)
    return sorted(set(scelti))


def analizza(con, date, criterio, anagr, outdir, soglia_sistemica, pnrr=None,
             selezione=None):
    pnrr = pnrr or {}
    pnrr_non_abbinati = []
    periodi = list(zip(date, date[1:]))
    stats = {}
    for d, istat, bf, n, nc, m1, m2, m3, m4, m5, mx in con.execute(
            f"SELECT * FROM stats WHERE data IN ({','.join('?' * len(date))})", date):
        stats[(d, istat)] = (bf, n, nc, (m1, m2, m3, m4, m5, mx))
    diff = {}
    for row in con.execute("SELECT * FROM diff"):
        if (row[0], row[1]) in periodi:
            diff[(row[0], row[1], row[2])] = row[3:]

    comuni = sorted({k[1] for k in stats})

    # Abbinamento PNRR: prima per codice ISTAT, poi per codice catastale (Belfiore,
    # ricavato dal codice IPA c_XXXX). Serve quando i codici ISTAT sono cambiati
    # (es. riordino delle province sarde) e le due fonti usano versioni diverse.
    if pnrr:
        bf2istat = {}
        for (d, istat), v in stats.items():
            if v[0]:
                bf2istat[v[0].upper()] = istat
        presenti = set(comuni)
        rimappa, non_abbinati = {}, []
        for cod, v in pnrr.items():
            if cod in presenti:
                dest = cod
            elif v.get("belfiore") in bf2istat:
                dest = bf2istat[v["belfiore"]]
            else:
                non_abbinati.append(cod)
                continue
            vecchia = rimappa.get(dest)
            if vecchia is None or PRIORITA_STATO.get(v["stato"], 0) > PRIORITA_STATO.get(vecchia["stato"], 0):
                rimappa[dest] = v
        n_bf = sum(1 for cod in pnrr if cod not in presenti and cod not in non_abbinati)
        log(f"PNRR: {len(rimappa):,} comuni abbinati ({n_bf:,} tramite codice catastale), "
            f"{len(non_abbinati):,} non trovati in ANNCSU")
        pnrr_non_abbinati = non_abbinati
        pnrr = rimappa
    if selezione:
        comuni = risolvi_comuni(selezione, comuni, stats, anagr, pnrr)
        pnrr_non_abbinati = []
        outdir = os.path.join(outdir, "comune_" + "_".join(comuni[:5])
                              + ("_ecc" if len(comuni) > 5 else ""))
        os.makedirs(outdir, exist_ok=True)
        log(f"Analisi limitata a: {', '.join(comuni)} -> risultati in {outdir}")
    linee = []

    def out(s=""):
        linee.append(s)
        print(s)

    # --- variazioni per periodo
    righe_periodo, agg_periodo = [], []
    for da, a in periodi:
        presenti = [c for c in comuni if (da, c) in stats and (a, c) in stats]
        cnt = Counter()
        for c in presenti:
            ag, rm, mc, mv, mo, mr, ax, ca = diff.get((da, a, c), (0, 0, 0, 0, 0, 0, 0, 0))
            strutt = ag + rm > 0
            qualsiasi = strutt or mr > 0
            cnt["presenti"] += 1
            cnt["con_variazioni"] += qualsiasi
            cnt["strutturali"] += strutt
            cnt["mod_coord"] += mc > 0
            cnt["solo_coord"] += (mc > 0 and not strutt and mv == 0 and mo == 0)
            righe_periodo.append([da, a, c, ag, ax, rm, mc, ca, mv, mo, mr,
                                  "SI" if qualsiasi else "NO"])
        quota_coord = cnt["mod_coord"] / cnt["presenti"] if cnt["presenti"] else 0
        quota_var = cnt["con_variazioni"] / cnt["presenti"] if cnt["presenti"] else 0
        sistemico = cnt["presenti"] >= 50 and (quota_coord >= soglia_sistemica
                                                  or quota_var >= soglia_sistemica)
        agg_periodo.append((da, a, cnt, sistemico))

    # --- per comune
    righe_comune = []
    classi = Counter()
    per_dim = defaultdict(Counter)
    per_reg = defaultdict(Counter)
    gruppi_pnrr = defaultdict(list)
    for c in comuni:
        oss = []  # periodi osservati
        for da, a in periodi:
            if (da, c) in stats and (a, c) in stats:
                ag, rm, mc, mv, mo, mr, ax, ca = diff.get((da, a, c), (0, 0, 0, 0, 0, 0, 0, 0))
                attivo = (ag + rm > 0) if criterio == "strutturali" else (ag + rm + mr > 0)
                oss.append((da, a, attivo, ag, rm, mc, mv, mo, mr, ax, ca))
        presenze = [d for d in date if (d, c) in stats]
        ultima_d = presenze[-1]
        bf, n, nc, met = stats[(ultima_d, c)]
        n_primo = stats[(presenze[0], c)][1]
        n_att = sum(1 for o in oss if o[2])
        if not oss:
            classe = "NON CLASSIFICABILE"   # presente in una sola estrazione
        elif n_att == 0:
            classe = "STATICO"
        elif n_att / len(oss) > 0.5:
            classe = "RICORRENTE"
        else:
            classe = "OCCASIONALE"
        ultima_var = max((o[1] for o in oss if o[2]), default="")
        tot = [sum(o[i] for o in oss) for i in range(3, 11)]
        nome, prov, reg = anagr.get(c, ("", "", ""))
        pv = pnrr.get(c, {})
        if pv and not nome:
            nome, prov, reg = pv["comune"], pv["provincia"], pv["regione"]
        stato_p = pv.get("stato", "")
        # periodi che iniziano dopo l'erogazione PNRR (progetto gia' chiuso)
        dopo, dopo_var, ag_post, ax_post, ca_post = "", "", "", "", ""
        if stato_p == "E" and pv.get("data_stato"):
            d_er = pv["data_stato"].replace("-", "")[:8]
            post = [o for o in oss if o[0] >= d_er]
            if post:
                dopo = len(post)
                dopo_var = sum(1 for o in post if o[2])
                ag_post = sum(o[3] for o in post)    # civici nuovi dopo l'erogazione
                ax_post = sum(o[9] for o in post)    # ... di cui gia' con coordinate
                ca_post = sum(o[10] for o in post)   # coordinate date a civici esistenti
        gruppi_pnrr[stato_p if stato_p in STATI_PNRR else ""].append(
            (classe, n, nc, dopo, dopo_var, ag_post, ax_post, ca_post))
        dim = classe_dim(n)
        classi[classe] += 1
        per_dim[dim][classe] += 1
        if anagr:
            per_reg[reg or "(non trovato in elenco)"][classe] += 1
        righe_comune.append([
            c, bf, nome, prov, reg, classe, len(oss), n_att, ultima_var,
            presenze[0], ultima_d, n_primo, n, n - n_primo, dim,
            nc, f"{100.0 * nc / n:.1f}" if n else "", *met, *tot,
            STATI_PNRR.get(stato_p, stato_p) if pnrr else "",
            pv.get("importo", ""), pv.get("data_finanziamento", ""),
            pv.get("data_stato", "") if stato_p == "E" else "", dopo, dopo_var,
            ag_post, ax_post, ca_post])

    # --- scrittura file
    def scrivi(nome, intest, righe):
        p = os.path.join(outdir, nome)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(intest)
            w.writerows(righe)
        return p

    p1 = scrivi("comuni_riepilogo.csv",
                ["codice_istat", "codice_belfiore", "comune", "provincia", "regione",
                 "classe", "periodi_osservati", "periodi_con_variazioni",
                 "ultima_variazione_entro", "prima_estrazione", "ultima_estrazione",
                 "accessi_prima", "accessi_ultima", "delta_accessi", "classe_dimensione",
                 "accessi_con_coord", "perc_con_coord",
                 "metodo_1", "metodo_2", "metodo_3", "metodo_4", "metodo_5",
                 "metodo_vuoto_altro",
                 "tot_aggiunti", "tot_rimossi", "tot_mod_coord", "tot_mod_civico",
                 "tot_mod_odonimo", "tot_righe_modificate",
                 "tot_aggiunti_con_coord", "tot_coord_aggiunte_a_civici_esistenti",
                 "pnrr_anncsu", "pnrr_importo", "pnrr_data_finanziamento",
                 "pnrr_data_erogazione", "periodi_dopo_erogazione",
                 "periodi_dopo_erogazione_con_variazioni",
                 "civici_aggiunti_dopo_erogazione", "di_cui_con_coord",
                 "coord_aggiunte_dopo_erogazione"],
                righe_comune)
    p2 = scrivi("variazioni_per_periodo.csv",
                ["da", "a", "codice_istat", "aggiunti", "aggiunti_con_coord", "rimossi",
                 "mod_coord", "coord_aggiunte", "mod_civico", "mod_odonimo",
                 "righe_modificate", "variazione"],
                righe_periodo)
    p3 = scrivi("periodi.csv",
                ["da", "a", "comuni_presenti", "comuni_con_variazioni",
                 "comuni_con_aggiunti_o_rimossi", "comuni_con_mod_coord",
                 "comuni_solo_mod_coord", "possibile_intervento_massivo"],
                [[da, a, c["presenti"], c["con_variazioni"], c["strutturali"],
                  c["mod_coord"], c["solo_coord"], "SI" if s else "NO"]
                 for da, a, c, s in agg_periodo])

    # --- riepilogo a video
    snaps = con.execute(
        f"SELECT data, righe, duplicati FROM snapshot WHERE data IN "
        f"({','.join('?' * len(date))}) ORDER BY data", date).fetchall()
    out("=" * 72)
    out("ANNCSU - attivita' dei comuni tra estrazioni successive")
    out("=" * 72)
    out(f"Estrazioni analizzate: {len(date)}  (criterio: {criterio})")
    for d, r, dup in snaps:
        nc = sum(1 for (dd, _) in stats if dd == d)
        out(f"  {d[:4]}-{d[4:6]}-{d[6:]}  {r:>12,} accessi  {nc:>6,} comuni"
            + (f"  ({dup:,} chiavi duplicate)" if dup else ""))
    out()
    out("Variazioni per periodo:")
    for da, a, c, s in agg_periodo:
        out(f"  {da} -> {a}: {c['con_variazioni']:,}/{c['presenti']:,} comuni con "
            f"variazioni ({pct(c['con_variazioni'], c['presenti'])}); "
            f"aggiunti/rimossi {c['strutturali']:,}; solo coordinate {c['solo_coord']:,}")
        if s:
            out("    !! quota molto alta di comuni modificati nello stesso periodo: "
                "probabile intervento massivo lato ANNCSU (ricalcolo/riformattazione)."
                " Valuta --criterio strutturali.")
    out()
    if len(date) == 1:
        out("(una sola estrazione: classi di attivita' non calcolabili)")
    tot_c = sum(classi.values())
    out(f"Comuni presenti nei dati: {tot_c:,}")
    for k in ["STATICO", "OCCASIONALE", "RICORRENTE", "NON CLASSIFICABILE"]:
        if classi[k]:
            out(f"  {k:<20} {classi[k]:>6,}  {pct(classi[k], tot_c):>6}")
    out()
    if len(date) > 1:
        out("Per dimensione (numero di accessi nell'ultima estrazione):")
        out(f"  {'accessi':<15}{'comuni':>8}{'statici':>10}{'occasion.':>11}{'ricorr.':>10}"
            f"{'% statici':>11}")
        for _, etich in CLASSI_DIM:
            cc = per_dim.get(etich)
            if not cc:
                continue
            n = sum(cc.values())
            out(f"  {etich:<15}{n:>8,}{cc['STATICO']:>10,}{cc['OCCASIONALE']:>11,}"
                f"{cc['RICORRENTE']:>10,}{pct(cc['STATICO'], n):>11}")
    if pnrr:
        out()
        out("Per adesione al PNRR ANNCSU (misura 1.3.1, avviso maggio 2025):")
        out("  (copertura = quota di civici con coordinate nell'ultima estrazione)")
        out(f"  {'gruppo':<38}{'comuni':>7}{'cop.100%':>10}{'cop.>=99%':>11}{'cop.<50%':>10}"
            + (f"{'statici':>9}{'attivi':>8}" if len(date) > 1 else ""))
        for k in ["E", "A", "R", ""]:
            g = gruppi_pnrr.get(k, [])
            if not g:
                continue
            n_g = len(g)
            pieni = sum(1 for x in g if x[1] and x[2] == x[1])
            quasi = sum(1 for x in g if x[1] and x[2] / x[1] >= 0.99)
            scarsi = sum(1 for x in g if x[1] and x[2] / x[1] < 0.5)
            stat = sum(1 for x in g if x[0] == "STATICO")
            att = sum(1 for x in g if x[0] in ("OCCASIONALE", "RICORRENTE"))
            out(f"  {STATI_PNRR[k]:<38}{n_g:>7,}{pct(pieni, n_g):>10}{pct(quasi, n_g):>11}"
                f"{pct(scarsi, n_g):>10}"
                + (f"{pct(stat, n_g):>9}{pct(att, n_g):>8}" if len(date) > 1 else ""))
        g = [x for x in gruppi_pnrr.get("E", []) if x[3]]
        out()
        if g:
            con_var = sum(1 for x in g if x[4])
            out(f"  Comuni con PNRR erogato osservabili DOPO l'erogazione: {len(g):,}")
            out(f"    con almeno una variazione successiva:   {con_var:>6,}  {pct(con_var, len(g))}")
            out(f"    senza alcuna variazione successiva:     {len(g) - con_var:>6,}  "
                f"{pct(len(g) - con_var, len(g))}  <- nessun segnale di gestione continua")
            nuovi = [x for x in g if x[5]]
            if nuovi:
                tutti = sum(1 for x in nuovi if x[6] == x[5])
                nessuno = sum(1 for x in nuovi if x[6] == 0)
                tot_n = sum(x[5] for x in nuovi)
                tot_xy = sum(x[6] for x in nuovi)
                out(f"  Di questi, comuni che hanno AGGIUNTO civici dopo l'erogazione: {len(nuovi):,}")
                out(f"    tutti i nuovi civici gia' con coordinate:  {tutti:>6,}  {pct(tutti, len(nuovi))}"
                    "  <- comportamento da flusso integrato")
                out(f"    nessun nuovo civico con coordinate:        {nessuno:>6,}  {pct(nessuno, len(nuovi))}"
                    "  <- comportamento da conferimento una tantum")
                out(f"    in parte:                                  {len(nuovi) - tutti - nessuno:>6,}")
                out(f"    civici nuovi in totale: {tot_n:,}, con coordinate: {tot_xy:,} ({pct(tot_xy, tot_n)})")
        else:
            out("  Nessun periodo di confronto inizia dopo un'erogazione PNRR: servono "
                "estrazioni successive alle date di erogazione.")
        if pnrr_non_abbinati:
            out(f"  Comuni PNRR non trovati in ANNCSU: {len(pnrr_non_abbinati):,} "
                f"({', '.join(pnrr_non_abbinati[:10])}{'...' if len(pnrr_non_abbinati) > 10 else ''})")
    if per_reg:
        out()
        out("Per regione:")
        out(f"  {'regione':<32}{'comuni':>8}{'statici':>10}{'% statici':>11}")
        for reg in sorted(per_reg):
            cc = per_reg[reg]
            n = sum(cc.values())
            out(f"  {reg[:31]:<32}{n:>8,}{cc['STATICO']:>10,}{pct(cc['STATICO'], n):>11}")
        assenti = sorted(set(anagr) - set(comuni))
        out()
        out(f"Comuni dell'elenco assenti da ANNCSU in tutte le estrazioni: {len(assenti):,}")
        if assenti:
            scrivi("comuni_assenti.csv", ["codice_istat", "comune", "provincia", "regione"],
                   [[c, *anagr[c]] for c in assenti])
    if selezione:
        for c in comuni:
            pv = pnrr.get(c, {})
            nome = anagr.get(c, (pv.get("comune", ""),))[0] or pv.get("comune", "")
            out()
            out("-" * 72)
            out(f"SCHEDA {c} {nome}".rstrip())
            if pnrr:
                st = pv.get("stato", "")
                out(f"  PNRR: {STATI_PNRR.get(st, st)}"
                    + (f", importo {pv['importo']} euro" if pv.get("importo") else "")
                    + (f", erogato il {pv['data_stato']}" if st == "E" else ""))
            for d in date:
                if (d, c) in stats:
                    bf, n, nc, met = stats[(d, c)]
                    out(f"  {d[:4]}-{d[4:6]}-{d[6:]}: {n:,} civici, {nc:,} con coordinate "
                        f"({pct(nc, n)})")
            for da, a in periodi:
                if (da, c) in stats and (a, c) in stats:
                    ag, rm, mc, mv, mo, mr, ax, ca = diff.get((da, a, c), (0,) * 8)
                    out(f"  {da} -> {a}: aggiunti {ag} (con coord {ax}), rimossi {rm}, "
                        f"coord modificate {mc} (di cui nuove {ca}), civico mod. {mv}, "
                        f"odonimo mod. {mo}")
    out()
    out("NB: 'variazione' = qualcosa e' cambiato nei dati del comune; il dataset non")
    out("dice se e' arrivato via PDND, portale web o caricamento massivo.")
    out()
    out(f"File: {p1}\n      {p2}\n      {p3}")
    with open(os.path.join(outdir, "riepilogo.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(linee) + "\n")
    return comuni, outdir, {c: (anagr.get(c, ("",))[0] or pnrr.get(c, {}).get("comune", ""))
                            for c in comuni}


# ------------------------------------------------- dettaglio civico per civico
def leggi_comuni_da_snapshot(snap, codici):
    """Rilegge un'estrazione tenendo solo le righe dei comuni indicati.
    Restituisce {istat: {chiave: {campo: valore}}}."""
    enc, sep = rileva_formato(snap)
    fb, z = snap.apri_binario()
    tw = io.TextIOWrapper(fb, encoding=enc, errors="replace", newline="")
    try:
        prima = tw.readline()
        header = [c.strip().strip('"').lstrip("\ufeff").upper()
                  for c in next(csv.reader([prima], delimiter=sep))]
        righe = tw
        if "CODICE_ISTAT" not in header:  # niente intestazione: la prima riga e' un dato
            header = CAMPI
            righe = _con_prima(prima, tw)
        idx = {c: header.index(c) for c in CAMPI_LETTI if c in header}
        aghi = [f"{sep}{c}{sep}" for c in codici] + [f'"{c}"' for c in codici]
        ris = {c: {} for c in codici}
        for line in righe:
            if not any(a in line for a in aghi):
                continue
            row = next(csv.reader([line], delimiter=sep))
            g = {c: (row[i].strip() if i < len(row) else "") for c, i in idx.items()}
            istat = g.get("CODICE_ISTAT", "")
            istat = istat.zfill(6) if istat.isdigit() else istat
            if istat not in ris:
                continue
            pa = g.get("PROGRESSIVO_ACCESSO", "")
            k = int(pa) if pa.isdigit() else "h" + str(h64(
                [g.get(c, "") for c in ["PROGRESSIVO_NAZIONALE"] + G_CIVICO]))
            ris[istat][k] = g
    finally:
        tw.close()
        if z is not None:
            z.close()
    return ris


def _norm_gruppi(g):
    return (
        (num(g.get("COORD_X_COMUNE", ""), 6), num(g.get("COORD_Y_COMUNE", ""), 6),
         num(g.get("QUOTA", ""), 1), g.get("METODO", "")),
        tuple(g.get(c, "") for c in G_CIVICO),
        tuple(g.get(c, "").upper() for c in G_ODONIMO),
    )


def dettaglio(snaps, codici, nomi, outdir, max_video=15):
    log(f"Dettaglio civico per civico: rileggo {len(snaps)} estrazioni "
        f"(circa 1 minuto ciascuna per il nazionale)")
    dati = []
    for s in snaps:
        t0 = time.time()
        dati.append(leggi_comuni_da_snapshot(s, codici))
        log(f"  {s.etichetta}: letta ({time.time() - t0:.0f}s)")
    righe = []
    for i in range(1, len(snaps)):
        da, a = snaps[i - 1].data, snaps[i].data
        for c in codici:
            A, B = dati[i - 1][c], dati[i][c]
            for k in sorted(set(A) | set(B), key=str):
                ga, gb = A.get(k), B.get(k)
                if ga is None:
                    tipo, cambi = "AGGIUNTO", ""
                elif gb is None:
                    tipo, cambi = "RIMOSSO", ""
                else:
                    na, nb = _norm_gruppi(ga), _norm_gruppi(gb)
                    if na == nb:
                        continue
                    tipo = "MODIFICATO"
                    cambi = ", ".join(n for n, x, y in zip(
                        ["coordinate", "civico", "odonimo"], na, nb) if x != y)
                    if na[0] != nb[0] and not ga.get("COORD_X_COMUNE") and gb.get("COORD_X_COMUNE"):
                        cambi = cambi.replace("coordinate", "coordinate aggiunte")
                g = gb or ga
                civ = g.get("CIVICO", "") + (("/" + g["ESPONENTE"]) if g.get("ESPONENTE") else "")
                if g.get("PROGRESSIVO_SNC"):
                    civ += f" (SNC {g['PROGRESSIVO_SNC']})"
                v = lambda x, c: (x or {}).get(c, "")
                righe.append([da, a, c, nomi.get(c, ""), tipo, cambi,
                              g.get("PROGRESSIVO_ACCESSO", ""), g.get("ODONIMO", ""),
                              g.get("LOCALITA'", ""), civ,
                              v(ga, "COORD_X_COMUNE"), v(ga, "COORD_Y_COMUNE"), v(ga, "METODO"),
                              v(gb, "COORD_X_COMUNE"), v(gb, "COORD_Y_COMUNE"), v(gb, "METODO")])
    p = os.path.join(outdir, "dettaglio_civici.csv")
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["da", "a", "codice_istat", "comune", "tipo", "cosa_cambia",
                    "progressivo_accesso", "odonimo", "localita", "civico",
                    "x_prima", "y_prima", "metodo_prima", "x_dopo", "y_dopo", "metodo_dopo"])
        w.writerows(righe)
    print()
    print("=" * 72)
    print("DETTAGLIO DELLE VARIAZIONI")
    for c in codici:
        mie = [r for r in righe if r[2] == c]
        print(f"\n{c} {nomi.get(c, '')}: {len(mie)} variazioni")
        for r in mie[:max_video]:
            coord = f"  [{r[13]}, {r[14]}]" if r[13] else ("  [senza coordinate]" if r[4] != "RIMOSSO" else "")
            print(f"  {r[0]}->{r[1]} {r[4]:<10} {r[7]} {r[9]}{coord}"
                  + (f"  ({r[5]})" if r[5] else ""))
        if len(mie) > max_video:
            print(f"  ... altre {len(mie) - max_video}: vedi il file")
    print(f"\nFile: {p}")


# ---------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(
        description="Misura quali comuni aggiornano ANNCSU nel tempo confrontando "
                    "le estrazioni INDIR_<AMBITO>_yyyymmdd.csv (anche zippate).")
    ap.add_argument("input", nargs="+", help="cartelle, file .zip o .csv")
    ap.add_argument("--out", default="anncsu_out", help="cartella dei risultati")
    ap.add_argument("--ambito", help="ITA (nazionale, predefinito) o codice regionale "
                    "come VALL, LOMB... come nel nome INDIR_<AMBITO>_yyyymmdd.csv")
    ap.add_argument("--elenco-comuni", help="CSV ISTAT 'Elenco comuni italiani' "
                    "(facoltativo: aggiunge nome, provincia, regione)")
    ap.add_argument("--pnrr", help="candidature_finanziate_131.csv degli open data PA "
                    "digitale 2026 (facoltativo: incrocia con i comuni finanziati)")
    ap.add_argument("--comune", action="append", metavar="COMUNE",
                    help="limita l'analisi a un comune: codice ISTAT (es. 058091), "
                         "codice catastale (es. H501) o nome (con --pnrr o "
                         "--elenco-comuni). Ripetibile. Aggiunge l'elenco dei singoli "
                         "civici cambiati.")
    ap.add_argument("--criterio", choices=["tutte", "strutturali"], default="tutte",
                    help="tutte = qualsiasi modifica; strutturali = solo civici "
                         "aggiunti/rimossi")
    ap.add_argument("--soglia-massiva", type=float, default=0.6,
                    help="quota di comuni modificati oltre cui un periodo e' segnalato "
                         "come possibile intervento massivo (default 0.6)")
    args = ap.parse_args()

    snaps = trova_snapshot(args.input, args.ambito.upper() if args.ambito else None)
    if not snaps:
        sys.exit("Nessuna estrazione INDIR_<AMBITO>_yyyymmdd.csv trovata.")
    if len(snaps) == 1:
        log("ATTENZIONE: una sola estrazione: calcolo solo copertura coordinate, "
            "senza confronti nel tempo")
    log(f"Trovate {len(snaps)} estrazioni: " + ", ".join(s.etichetta for s in snaps))

    os.makedirs(args.out, exist_ok=True)
    con = apri_db(os.path.join(args.out, "anncsu.sqlite"))
    for s in snaps:
        if gia_caricato(con, s.data):
            log(f"{s.etichetta} gia' in cache")
        else:
            carica(con, s)
    date = [s.data for s in snaps]
    for da, a in zip(date, date[1:]):
        confronta(con, da, a)

    anagr = leggi_elenco_comuni(args.elenco_comuni) if args.elenco_comuni else {}
    pnrr = leggi_pnrr(args.pnrr) if args.pnrr else {}
    comuni, outdir, nomi = analizza(con, date, args.criterio, anagr, args.out,
                                    args.soglia_massiva, pnrr, args.comune)
    con.close()
    if args.comune and len(snaps) > 1:
        if len(comuni) > 50:
            log("Dettaglio civico per civico saltato: piu' di 50 comuni selezionati")
        else:
            dettaglio(snaps, comuni, nomi, outdir)


if __name__ == "__main__":
    main()
