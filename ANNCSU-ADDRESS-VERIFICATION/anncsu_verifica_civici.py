#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
anncsu_verifica_civici.py - Verifica se gli indirizzi di un dataset (CSV qualsiasi)
corrispondono ai civici dell'Archivio Nazionale dei Numeri Civici delle Strade
Urbane (ANNCSU).

Per ogni riga del dataset lo script cerca la strada e il numero civico in ANNCSU e
assegna un esito:

  CODICE ANNCSU         la riga contiene un identificativo ANNCSU (progressivo
                        accesso) coerente con il comune: il dato e' agganciato
                        ad ANNCSU
  IDENTICO AD ANNCSU    strada scritta esattamente come in ANNCSU e civico esistente
  CORRISPONDENTE        strada e civico esistono in ANNCSU, ma la strada e' scritta
                        in modo diverso (abbreviazioni, nomi omessi, accenti...):
                        l'indirizzo e' giusto ma non e' stato preso da ANNCSU
  CIVICO NON IN ANNCSU  la strada esiste ma quel numero civico no
  CIVICO NON INDICATO   la strada esiste ma la riga non ha un numero civico (o ha "snc")
  STRADA NON TROVATA    nessuna strada di quel comune corrisponde
  INDIRIZZO GENERICO O MANCANTE
                        vuoto, segnaposto (".", "N.A."), "territorio comunale",
                        solo il nome del comune
  NON VERIFICABILE      comune non riconosciuto

Il riepilogo raggruppa gli esiti in: ALLINEATI (codice o identico), DIVERSI
(corrispondente: l'indirizzo esiste ma la strada e' scritta in altro modo) e NON
PRESENTI (strada o civico assenti), e classifica le differenze di scrittura:
iniziale al posto del nome (Via M. Rossi / VIA MARIO ROSSI), parte del nome
omessa, tipo di strada abbreviato o diverso, San/Santa abbreviato, titoli
abbreviati, numeri scritti diversamente, articoli, accenti, errori di battitura.

Se il dataset ha coordinate, lo script misura anche la distanza dal civico ANNCSU
e segnala le coordinate identiche a quelle ANNCSU.

Solo libreria standard. Python >= 3.8. Funziona senza rete.

USO
  python3 anncsu_verifica_civici.py DATASET.csv --anncsu INDIR_ITA.zip
  python3 anncsu_verifica_civici.py scuole.csv --anncsu dati/ --col-comune COMUNE \\
          --col-indirizzo INDIRIZZO
  python3 anncsu_verifica_civici.py defibrillatori.csv --anncsu INDIR_ITA.zip \\
          --comune "Montelupo Fiorentino"

  La prima volta lo script costruisce un indice di ANNCSU (5-10 minuti per
  l'estrazione nazionale), salvato nella cartella --cache e riusato per tutti i
  dataset successivi.
"""

import argparse
import codecs
import csv
import difflib
import io
import math
import os
import re
import sqlite3
import sys
import time
import unicodedata
import zipfile
from collections import Counter, defaultdict
from datetime import datetime

csv.field_size_limit(50 * 1024 * 1024)
QUI = os.path.dirname(os.path.abspath(__file__))
VERSIONE_INDICE = "3"
RE_NOME = re.compile(r"INDIR_([A-Z]+)_(\d{8})\.csv$", re.IGNORECASE)


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", file=sys.stderr, flush=True)


# =========================================================================
# Normalizzazione dei testi
# =========================================================================
def senza_accenti(s):
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def norm_semplice(s):
    """Maiuscolo, senza accenti, solo lettere e cifre separate da uno spazio."""
    s = senza_accenti(s.upper()).replace("`", "'").replace("\u2019", "'")
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", s).split())


def confronto_letterale(s):
    """Per l'esito IDENTICO: maiuscolo e spazi compattati, nient'altro."""
    return " ".join(s.upper().split())


# Tipi di strada (DUG) e abbreviazioni frequenti. Le chiavi sono gia' senza
# punteggiatura: "P.ZZA" diventa "P ZZA" e poi "PZZA" grazie a _COMPATTA.
DUG = {
    "V": "VIA", "VLE": "VIALE", "VL": "VIALE", "VIALE": "VIALE",
    "PZA": "PIAZZA", "PZZA": "PIAZZA", "PIAZ": "PIAZZA", "PZ": "PIAZZA", "PA": "PIAZZA",
    "PLE": "PIAZZALE", "PZLE": "PIAZZALE", "PZZLE": "PIAZZALE", "PZZALE": "PIAZZALE",
    "PTTA": "PIAZZETTA", "PZTTA": "PIAZZETTA", "PZZTTA": "PIAZZETTA", "PZZETTA": "PIAZZETTA",
    "CSO": "CORSO", "CO": "CORSO", "LGO": "LARGO", "LG": "LARGO",
    "VLO": "VICOLO", "VCLO": "VICOLO", "VIC": "VICOLO", "VCO": "VICO",
    "STR": "STRADA", "STRD": "STRADA", "LOC": "LOCALITA", "LOCAL": "LOCALITA",
    "FRAZ": "FRAZIONE", "FR": "FRAZIONE", "FZ": "FRAZIONE",
    "CDA": "CONTRADA", "CTR": "CONTRADA", "CONTR": "CONTRADA", "C DA": "CONTRADA",
    "BGO": "BORGO", "BG": "BORGO", "BGTA": "BORGATA", "TRAV": "TRAVERSA", "TRV": "TRAVERSA",
    "SAL": "SALITA", "LUNGOM": "LUNGOMARE", "LMARE": "LUNGOMARE", "CIRC": "CIRCONVALLAZIONE",
    "CIRCONV": "CIRCONVALLAZIONE", "GALL": "GALLERIA", "QRE": "QUARTIERE", "QUART": "QUARTIERE",
    "VILL": "VILLAGGIO", "RG": "REGIONE", "REG": "REGIONE", "VOC": "VOCABOLO",
    "SS": "STRADA STATALE", "SP": "STRADA PROVINCIALE", "SR": "STRADA REGIONALE",
    "SC": "STRADA COMUNALE", "SV": "STRADA VICINALE",
}
# Parole che indicano "San/Santa/Santo/Santi": ridotte tutte a S
SANTI = {"S", "SAN", "SANTA", "SANTO", "SANTI", "SANT", "SS", "STA", "STO"}
ALTRE = {"FLLI": "FRATELLI", "FILLI": "FRATELLI", "F LLI": "FRATELLI", "MONS": "MONSIGNOR",
         "MONSIGNORE": "MONSIGNOR", "DOTT": "DOTTOR", "DOTTORE": "DOTTOR", "DR": "DOTTOR",
         "PROF": "PROFESSOR", "PROFESSORE": "PROFESSOR", "AVV": "AVVOCATO", "ING": "INGEGNERE",
         "GEN": "GENERALE", "CAP": "CAPITANO", "CAV": "CAVALIERE", "ON": "ONOREVOLE",
         "MAD": "MADONNA", "MADDONNA": "MADONNA", "BEATA": "BEATO", "CARD": "CARDINALE",
         "ST": "STRADA", "NAZ": "NAZIONALE", "PROV": "PROVINCIALE", "COM": "COMUNALE",
         "VIC": "VICINALE", "STAT": "STATALE", "SUP": "SUPERIORE", "INF": "INFERIORE"}
# Articoli e preposizioni: ignorati nel confronto "di forma"
VUOTE = {"DI", "DEL", "DELLA", "DELLO", "DELLE", "DEI", "DEGLI", "DE", "D", "DELL",
         "DA", "DAL", "DALLA", "DALL", "AL", "ALLA", "ALL", "ALLE", "AI", "AGLI", "A",
         "DAI", "DAGLI", "DALLE", "DALLO", "AGLI", "ALLO", "NEI", "NEGLI", "NELLE", "NELLO",
         "NELL", "SUI", "SUGLI", "SULLE", "SULLO", "SULL", "COL", "COI", "CON", "PER", "TRA",
         "FRA", "E", "ED", "IN", "NEL", "NELLA", "SUL", "SULLA", "LA", "LE", "LO", "IL", "L",
         "GLI", "I", "UN", "UNA"}
NUMERI = {}
for _i, _p in enumerate(["UNO", "DUE", "TRE", "QUATTRO", "CINQUE", "SEI", "SETTE", "OTTO",
                         "NOVE", "DIECI", "UNDICI", "DODICI", "TREDICI", "QUATTORDICI",
                         "QUINDICI", "SEDICI", "DICIASSETTE", "DICIOTTO", "DICIANNOVE",
                         "VENTI", "VENTUNO", "VENTIDUE", "VENTITRE", "VENTIQUATTRO",
                         "VENTICINQUE", "VENTISEI", "VENTISETTE", "VENTOTTO", "VENTINOVE",
                         "TRENTA", "TRENTUNO"], 1):
    NUMERI[_p] = str(_i)
for _i, _p in enumerate(["PRIMO", "SECONDO", "TERZO", "QUARTO", "QUINTO", "SESTO", "SETTIMO",
                         "OTTAVO", "NONO", "DECIMO", "UNDICESIMO", "DODICESIMO"], 1):
    NUMERI[_p] = str(_i)
    NUMERI[_p[:-1] + "A"] = str(_i)  # PRIMA, SECONDA...
_ROMANI = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII",
           "XIV", "XV", "XVI", "XVII", "XVIII", "XIX", "XX", "XXI", "XXII", "XXIII", "XXIV",
           "XXV", "XXVI", "XXVII", "XXVIII", "XXIX", "XXX", "XXXI"]
for _i, _r in enumerate(_ROMANI, 1):
    if _r not in ("V", "I"):  # V e I da soli sono troppo ambigui (V. = Via, I = articolo)
        NUMERI[_r] = str(_i)
_COMPATTA = re.compile(r"\b([A-Z])\s+(?=[A-Z]{1,4}\b)")


def norm_odonimo(s):
    """Forma normalizzata di un nome di strada, usata per confrontare dataset e ANNCSU.
    Stessa funzione applicata a entrambe le parti."""
    s = senza_accenti(s.upper()).replace("`", "'").replace("\u2019", "'")
    s = s.replace("°", " ").replace("^", " ")
    # iniziali in sequenza dopo la prima parola: "VIA J.G. MENDEL" -> "VIA J G MENDEL"
    s = re.sub(r"(?<=\w )((?:[A-Z]\.){2,})", lambda m: " ".join(m.group(1).split(".")), s)
    # abbreviazioni con punto: "P.ZZA" -> "PZZA", "F.LLI" -> "FLLI", "C/DA" -> "CDA"
    s = re.sub(r"\b([A-Z])[./]([A-Z]{1,5})\b\.?", r"\1\2", s)
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    tok = s.split()
    if not tok:
        return ""
    out = []
    for i, t in enumerate(tok):
        prec = tok[i - 1] if i else ""
        if t in DUG and i < len(tok) - 1 and \
                (i == 0 or prec in VUOTE or prec in NUMERI or prec.isdigit()):
            out.extend(DUG[t].split())
            continue
        if t in SANTI:
            out.append("S")
        elif t in ALTRE:
            out.extend(ALTRE[t].split())
        elif t in NUMERI:
            out.append(NUMERI[t])
        else:
            out.append(t)
    # "LOCALITA" senza accento e' gia' uniforme; togli DUG ripetuta ("VIA VIA ROMA")
    if len(out) > 1 and out[0] == out[1]:
        out = out[1:]
    return " ".join(out)


def forma_ridotta(n):
    """Versione ancora piu' ridotta per il confronto approssimato: senza articoli."""
    return " ".join(t for t in n.split() if t not in VUOTE)


# =========================================================================
# Civici
# =========================================================================
RE_SNC = re.compile(r"\b(S\s*N\s*C|S/N|SENZA\s+NUMERO|SENZA\s+CIVICO|SNC)\b")
RE_KM = re.compile(r"\bKM\.?\s*\d")


CIVICO_VUOTO = {"", "NA", "N A", "ND", "N D", "SN", "S N", "X", "XX", "XXX", "0", "00", "000",
                "NC", "N C", "NN", "SENZA", "NESSUNO", "NON DISPONIBILE", "NON DEFINITO",
                "NON INDICATO", "NULL", "NONE", "NAN"}
GENERICI = {"TERRITORIO COMUNALE", "INTERO TERRITORIO COMUNALE", "TERRITORIO", "VARIE", "VARI",
            "VARIE LOCALITA", "DIVERSE", "DIVERSE LOCALITA", "VIE VARIE", "STRADE VARIE",
            "NON DEFINITO", "NON DEFINITA", "SCONOSCIUTO", "SCONOSCIUTA", "ND", "NA", "N D",
            "N A", "NON DISPONIBILE", "NON INDICATO", "X", "VIA", "LOCALITA", "LOC", "FRAZIONE",
            "CENTRO", "CENTRO STORICO", "CAPOLUOGO", "COMUNE", "ZONA", "AREA", "NULL", "NONE",
            "NAN", "SENZA INDIRIZZO", "NESSUNO", "INDIRIZZO", "VIA SNC", "SNC",
            "NON IDENTIFICATO", "NON IDENTIFICATA", "DA DEFINIRE", "DA IDENTIFICARE",
            "DA ASSEGNARE", "NON ASSEGNATO", "NON PRESENTE", "VARIE VIE"}


def civico_vuoto(c):
    return norm_semplice(c) in CIVICO_VUOTO


def indirizzo_generico(via, nome_comune=""):
    """Motivo se il testo non e' un indirizzo (vuoto, segnaposto, nome del comune)."""
    n = norm_semplice(via)
    n = re.sub(r"\b(N A|N D|NA|ND|SNC)$", "", n).strip()
    if not re.search(r"[A-Z]{2}", n):
        return "indirizzo vuoto o senza testo"
    if n in GENERICI:
        return f"indirizzo generico ({n.lower()})"
    if nome_comune and n == norm_semplice(nome_comune):
        return "indirizzo uguale al nome del comune"
    if re.match(r"^(TERRITORIO|INTERO TERRITORIO|VARIE|DIVERSE)\b", n):
        return f"indirizzo generico ({n.lower()})"
    return ""


def norm_esponente(e):
    e = norm_semplice(e).replace(" ", "")
    return e


def chiavi_civico(civico, esponente="", specificita=""):
    """Chiavi con cui un civico ANNCSU puo' essere trovato."""
    c = civico.strip().lstrip("0") or civico.strip()
    e = norm_esponente(esponente)
    sp = norm_semplice(specificita)
    ch = {c + ("/" + e if e else "")}
    if sp in ("R", "ROSSO"):
        ch.add(c + "/R")
    return ch


# =========================================================================
# Indice ANNCSU (SQLite)
# =========================================================================
def trova_anncsu(percorso, ambito=None):
    """Restituisce (data, origine, membro) dell'estrazione piu' recente."""
    file_ = []
    if os.path.isdir(percorso):
        for radice, _, nomi in os.walk(percorso):
            file_ += [os.path.join(radice, n) for n in nomi]
    else:
        file_ = [percorso]
    trovati = []
    for f in file_:
        if f.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(f) as z:
                    for m in z.namelist():
                        mm = RE_NOME.search(os.path.basename(m))
                        if mm:
                            trovati.append((mm.group(1).upper(), mm.group(2), f, m))
            except zipfile.BadZipFile:
                pass
        else:
            mm = RE_NOME.search(os.path.basename(f))
            if mm:
                trovati.append((mm.group(1).upper(), mm.group(2), f, None))
    if ambito:
        trovati = [t for t in trovati if t[0] == ambito.upper()]
    elif any(t[0] == "ITA" for t in trovati):
        trovati = [t for t in trovati if t[0] == "ITA"]
    if not trovati:
        sys.exit(f"Nessun file INDIR_<AMBITO>_yyyymmdd.csv trovato in {percorso}")
    trovati.sort(key=lambda t: t[1])
    amb, data, f, m = trovati[-1]
    return amb, data, f, m


def apri_anncsu(f, m):
    if m is None:
        fb = open(f, "rb")
        z = None
    else:
        z = zipfile.ZipFile(f)
        fb = z.open(m)
    tw = io.TextIOWrapper(fb, encoding="utf-8-sig", errors="replace", newline="")
    return tw, z


def costruisci_indice(path_db, amb, data, f, m, sep=";"):
    log(f"Costruisco l'indice ANNCSU {amb} {data} (una volta sola, alcuni minuti)...")
    t0 = time.time()
    tmp = path_db + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=MEMORY;
        CREATE TABLE info(chiave TEXT PRIMARY KEY, valore TEXT);
        CREATE TABLE strade(id INTEGER PRIMARY KEY, rif INTEGER, belf TEXT, prog_naz TEXT,
                            odonimo TEXT, nome_lingua TEXT, norm TEXT, lett TEXT);
        CREATE TABLE civici(strada INTEGER, chiave TEXT, civico TEXT, esponente TEXT,
                            specificita TEXT, snc TEXT, prog_acc INTEGER, x REAL, y REAL);
    """)
    tw, z = apri_anncsu(f, m)
    r = csv.reader(tw, delimiter=sep)
    h = [c.strip().upper() for c in next(r)]
    I = {c: h.index(c) for c in h}

    def g(row, c):
        i = I.get(c)
        return row[i].strip() if i is not None and i < len(row) else ""

    strade = {}        # (belf, prog_naz, odonimo) -> id
    lotto, n = [], 0
    for row in r:
        if not row:
            continue
        belf = g(row, "CODICE_COMUNE").upper()
        pn = g(row, "PROGRESSIVO_NAZIONALE")
        od = g(row, "ODONIMO")
        loc = g(row, "LOCALITA'")
        k = (belf, pn, od, loc)
        sid = strade.get(k)
        if sid is None:
            cur = con.execute("INSERT INTO strade VALUES (NULL,NULL,?,?,?,?,?,?)",
                              (belf, pn, od, "", norm_odonimo(od), confronto_letterale(od)))
            sid = cur.lastrowid
            con.execute("UPDATE strade SET rif=? WHERE id=?", (sid, sid))
            strade[k] = sid
            # nomi in altra lingua (es. tedesco, sloveno): righe in piu' che puntano
            # alla stessa strada
            for lc in ("DIZIONE_LINGUA1", "DIZIONE_LINGUA2"):
                nome = g(row, lc)
                if nome:
                    con.execute("INSERT INTO strade VALUES (NULL,?,?,?,?,?,?,?)",
                                (sid, belf, pn, od, nome, norm_odonimo(nome),
                                 confronto_letterale(nome)))
        civ = g(row, "CIVICO")
        esp = g(row, "ESPONENTE")
        spc = g(row, "SPECIFICITA")
        snc = g(row, "PROGRESSIVO_SNC")
        pa = g(row, "PROGRESSIVO_ACCESSO")
        try:
            x = float(g(row, "COORD_X_COMUNE").replace(",", ".") or "nan")
            y = float(g(row, "COORD_Y_COMUNE").replace(",", ".") or "nan")
        except ValueError:
            x = y = float("nan")
        chiavi = chiavi_civico(civ, esp, spc) if civ else set()
        if snc or not civ:
            chiavi.add("SNC")
        for ch in chiavi:
            lotto.append((sid, ch, civ, esp, spc, snc,
                          int(pa) if pa.isdigit() else None,
                          None if x != x else x, None if y != y else y))
        n += 1
        if len(lotto) >= 100000:
            con.executemany("INSERT INTO civici VALUES (?,?,?,?,?,?,?,?,?)", lotto)
            lotto.clear()
        if n % 2000000 == 0:
            log(f"  {n:,} civici...")
    if lotto:
        con.executemany("INSERT INTO civici VALUES (?,?,?,?,?,?,?,?,?)", lotto)
    tw.close()
    if z is not None:
        z.close()
    log("  creo gli indici di ricerca...")
    con.executescript("""
        CREATE INDEX i_strade ON strade(belf, norm);
        CREATE INDEX i_civici ON civici(strada, chiave);
        CREATE INDEX i_prog ON civici(prog_acc);
    """)
    con.executemany("INSERT OR REPLACE INTO info VALUES (?,?)",
                    [("versione", VERSIONE_INDICE), ("ambito", amb), ("data", data),
                     ("civici", str(n)), ("origine", f + (" -> " + m if m else ""))])
    con.commit()
    con.close()
    os.replace(tmp, path_db)
    log(f"  indice pronto: {n:,} civici, {len(strade):,} strade ({time.time() - t0:.0f}s)")


class Anncsu:
    def __init__(self, path_db):
        self.con = sqlite3.connect(path_db)
        self.con.execute("PRAGMA cache_size=-200000")
        self._strade = {}
        info = dict(self.con.execute("SELECT chiave, valore FROM info"))
        self.data = info.get("data", "")
        self.belf = {b for (b,) in self.con.execute("SELECT DISTINCT belf FROM strade")}

    def strade_comune(self, belf):
        """[(id_strada_assoluto, odonimo, norm, lett, ridotta)] per un comune."""
        if belf not in self._strade:
            righe = []
            for rif, od, nl, norm, lett in self.con.execute(
                    "SELECT rif, odonimo, nome_lingua, norm, lett FROM strade WHERE belf=?", (belf,)):
                righe.append((rif, od, norm, lett, forma_ridotta(norm), nl))
            self._strade[belf] = righe
            if len(self._strade) > 300:
                self._strade.pop(next(iter(self._strade)))
        return self._strade[belf]

    def civici(self, sid, chiave):
        return self.con.execute(
            "SELECT civico, esponente, specificita, prog_acc, x, y FROM civici "
            "WHERE strada=? AND chiave=?", (sid, chiave)).fetchall()

    def numeri_strada(self, sid, numero):
        return self.con.execute(
            "SELECT civico, esponente, specificita, prog_acc, x, y FROM civici "
            "WHERE strada=? AND civico=?", (sid, numero)).fetchall()

    def per_progressivo(self, pa):
        return self.con.execute(
            "SELECT s.belf, s.odonimo, c.civico, c.esponente, c.x, c.y FROM civici c "
            "JOIN strade s ON s.id=c.strada WHERE c.prog_acc=? LIMIT 1", (pa,)).fetchone()


def prepara_indice(percorso, cache, ambito, sep=";"):
    amb, data, f, m = trova_anncsu(percorso, ambito)
    os.makedirs(cache, exist_ok=True)
    path_db = os.path.join(cache, f"anncsu_indice_{amb}_{data}.sqlite")
    ok = False
    if os.path.exists(path_db):
        try:
            c = sqlite3.connect(path_db)
            ok = dict(c.execute("SELECT chiave, valore FROM info")).get("versione") == VERSIONE_INDICE
            c.close()
        except sqlite3.Error:
            ok = False
    if not ok:
        costruisci_indice(path_db, amb, data, f, m, sep)
    else:
        log(f"Uso l'indice ANNCSU gia' pronto: {path_db}")
    return Anncsu(path_db), amb, data


# =========================================================================
# Comuni
# =========================================================================
def _chiave_accenti(s):
    """Come norm_semplice ma la vocale accentata diventa vocale + apostrofo, cosi'
    'Paterno'' e 'Paternò' coincidono e restano diversi da 'Paterno'."""
    s = s.upper().replace("`", "'").replace("\u2019", "'")
    s = re.sub(r"([AEIOU])'", r"\1#", s)
    s = "".join((senza_accenti(c) + "#") if senza_accenti(c) != c and c.isalpha() else c for c in s)
    return " ".join(re.sub(r"[^A-Z0-9#]+", " ", s).split())


class Comuni:
    def __init__(self, path):
        self.per_belf, self.per_istat = {}, {}
        self.per_nome = defaultdict(set)
        self.per_nome_acc = defaultdict(set)
        if not path or not os.path.exists(path):
            log("ATTENZIONE: elenco comuni non trovato: i comuni scritti per nome "
                "non saranno riconosciuti (solo codici ISTAT o catastali)")
            return
        for r in csv.DictReader(open(path, encoding="utf-8-sig"), delimiter=";"):
            b = r["codice_catastale"].upper()
            self.per_belf[b] = r
            for k in ("codice_istat", "codice_istat_alternativo"):
                if r.get(k):
                    self.per_istat[r[k].zfill(6)] = b
            for nome in [r["nome"]] + [x for x in r.get("nomi_alternativi", "").split("|") if x]:
                if nome:
                    self.per_nome[norm_semplice(nome)].add(b)
                    self.per_nome_acc[_chiave_accenti(nome)].add(b)
        log(f"Elenco comuni: {len(self.per_belf):,} comuni")

    def nome(self, b):
        r = self.per_belf.get(b)
        return r["nome"] if r else ""

    def risolvi(self, valore, provincia=""):
        """Codice catastale da un valore (nome, codice ISTAT, codice catastale)."""
        v = (valore or "").strip()
        if not v:
            return None, "vuoto"
        vv = v.upper()
        if re.fullmatch(r"[A-Z]\d{3}", vv):
            return vv, "codice catastale"
        if v.isdigit() and len(v) <= 6:
            b = self.per_istat.get(v.zfill(6))
            return (b, "codice ISTAT") if b else (None, "codice ISTAT sconosciuto")
        # "Roma (RM)" -> "Roma", sigla presa dalle parentesi
        m = re.match(r"^(.*?)\s*\(\s*([A-Za-z]{2})\s*\)\s*$", v)
        if m:
            v, provincia = m.group(1), provincia or m.group(2)
        n = norm_semplice(v)
        n = re.sub(r"^COMUNE (DI |D )?", "", n)
        cand = self.per_nome.get(n, set())
        if not cand:
            simili = difflib.get_close_matches(n, list(self.per_nome), n=1, cutoff=0.92)
            if simili:
                cand = self.per_nome[simili[0]]
        if len(cand) > 1:  # Paterno' / Paterno: decidono gli accenti
            acc = self.per_nome_acc.get(_chiave_accenti(v), set()) & cand
            if len(acc) == 1:
                cand = acc
        if len(cand) > 1 and provincia:
            filtrati = {b for b in cand
                        if self.per_belf[b]["sigla_provincia"].upper() == provincia.strip().upper()}
            if filtrati:
                cand = filtrati
        if len(cand) == 1:
            return next(iter(cand)), "nome"
        return None, ("nome ambiguo" if cand else "nome sconosciuto")


# =========================================================================
# Lettura del dataset e riconoscimento delle colonne
# =========================================================================
def leggi_dataset(path, sep=None, encoding=None):
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            interni = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt"))
                       and not os.path.basename(n).startswith(".")]
            if not interni:
                sys.exit(f"{path}: nessun file CSV nello zip")
            if len(interni) > 1:
                log(f"Lo zip contiene {len(interni)} CSV: uso {interni[0]}")
            raw = z.read(interni[0])
    else:
        raw = open(path, "rb").read()
    if encoding is None:
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                raw.decode(enc)
                encoding = enc
                break
            except UnicodeDecodeError:
                continue
    testo = raw.decode(encoding, errors="replace")
    if sep is None:
        campione = testo[:200000]
        try:
            sep = csv.Sniffer().sniff(campione, delimiters=";,\t|").delimiter
        except csv.Error:
            prima = campione.splitlines()[0] if campione else ""
            sep = max([";", ",", "\t", "|"], key=prima.count)
    r = csv.reader(io.StringIO(testo, newline=""), delimiter=sep)
    righe = [x for x in r if any(c.strip() for c in x)]
    if not righe:
        sys.exit(f"{path}: file vuoto")
    header = [h.strip() for h in righe[0]]
    log(f"Dataset {os.path.basename(path)}: {len(righe) - 1:,} righe, "
        f"codifica {encoding}, separatore {sep!r}")
    return header, righe[1:], sep, encoding


def _hn(h):
    return norm_semplice(h).replace(" ", "_").lower()


NOMI_COLONNE = {
    "codice": ["progressivo_accesso", "prog_accesso", "id_anncsu", "anncsu", "codice_anncsu",
               "id_accesso", "progressivo_civico", "anncsu_id", "id_civico_anncsu"],
    "comune": ["comune", "denominazione_comune", "nome_comune", "comune_ubicazione", "citta",
               "comune_sede", "descrizione_comune", "municipality", "city", "comune_italiano",
               "denominazione_del_comune", "comune_di_ubicazione", "localita_comune"],
    "cod_comune": ["codice_istat", "cod_istat", "istat", "codice_comune", "cod_comune",
                   "pro_com", "pro_com_t", "codice_istat_comune", "codice_catastale",
                   "cod_catastale", "belfiore", "codice_comune_istat", "istat_comune"],
    "provincia": ["provincia", "sigla_provincia", "prov", "sigla", "sigla_prov"],
    "indirizzo": ["indirizzo", "indirizzo_completo", "address", "ubicazione", "indirizzo_sede",
                  "sede", "indirizzo_scuola", "indirizzosede", "indirizzo_struttura",
                  "indirizzoscuola", "street_address", "via_e_numero", "recapito"],
    "odonimo": ["odonimo", "via", "toponimo", "denominazione_strada", "nome_via", "strada",
                "descrizione_via", "street", "nome_strada", "denominazione_via", "via_piazza"],
    "civico": ["civico", "numero_civico", "n_civico", "num_civico", "numerocivico", "nciv",
               "numero", "nr_civico", "housenumber", "n", "nr", "civ"],
    "esponente": ["esponente", "barrato", "lettera", "esp", "sub_civico", "barra"],
    "lat": ["lat", "latitudine", "latitude", "coord_y", "y", "lat_wgs84", "wgs84_lat",
            "latitudine_wgs84", "y_wgs84"],
    "lon": ["lon", "lng", "long", "longitudine", "longitude", "coord_x", "x", "lon_wgs84",
            "wgs84_lon", "longitudine_wgs84", "x_wgs84"],
    "geo": ["geo_point_2d", "geopoint", "coordinate", "coordinates", "geo_point", "posizione",
            "wkt", "geometry", "geom", "the_geom", "point", "location"],
}


def riconosci_colonne(header, righe, forzate):
    hn = [_hn(h) for h in header]
    scelte = {}
    usate = set()
    for ruolo, nomi in NOMI_COLONNE.items():
        if forzate.get(ruolo):
            v = forzate[ruolo]
            if v not in header:
                sys.exit(f"Colonna '{v}' non trovata. Colonne disponibili: {', '.join(header)}")
            scelte[ruolo] = header.index(v)
            usate.add(scelte[ruolo])
    # Punteggio per ogni colonna e ruolo: nome esatto, oppure nome che contiene
    # una delle parole note; bonus se la colonna si riferisce al luogo (bene,
    # immobile, sede...), malus se si riferisce a chi lo possiede o gestisce.
    LUOGO = {"bene", "immobile", "sede", "ubicazione", "struttura", "punto", "impianto",
             "edificio", "fabbricato", "luogo", "sito", "unita", "esercizio"}
    SOGGETTO = {"amministrazione", "ente", "proprietario", "cedente", "titolare", "gestore",
                "fornitore", "legale", "residenza", "nascita", "dichiarante", "richiedente"}

    def punteggio(h, ruolo):
        parti = set(h.split("_"))
        if ruolo == "comune" and ({"cod", "codice", "istat", "id", "catastale"} & parti
                                  or "istat" in h):
            return 0
        if ruolo == "cod_comune" and not ({"cod", "codice", "istat", "catastale",
                                            "belfiore", "pro"} & parti or "istat" in h):
            return 0
        if ruolo in ("civico", "odonimo", "indirizzo", "lat", "lon") and \
                ({"id", "cod", "codice", "progressivo", "anncsu"} & parti):
            return 0
        sc = 0
        for n in NOMI_COLONNE[ruolo]:
            if h == n:
                sc = max(sc, 100)
            elif len(n) > 2 and (h.startswith(n + "_") or h.endswith("_" + n)
                                 or ("_" + n + "_") in h):
                sc = max(sc, 50)
        if sc:
            if parti & LUOGO:
                sc += 20
            if parti & SOGGETTO:
                sc -= 30
        return sc

    ordine = ["codice", "cod_comune", "comune", "provincia", "odonimo", "civico",
              "esponente", "indirizzo", "lat", "lon", "geo"]
    for ruolo in ordine:
        if ruolo in scelte:
            continue
        cand = sorted(((punteggio(h, ruolo), -i, i) for i, h in enumerate(hn) if i not in usate),
                      reverse=True)
        if cand and cand[0][0] > 0:
            scelte[ruolo] = cand[0][2]
            usate.add(cand[0][2])
    # "via" come indirizzo completo: se c'e' un civico separato e' un odonimo,
    # altrimenti probabilmente contiene anche il numero
    if "indirizzo" not in scelte and "odonimo" in scelte and "civico" not in scelte:
        scelte["indirizzo"] = scelte.pop("odonimo")
    if "indirizzo" in scelte and "odonimo" in scelte and "civico" in scelte:
        scelte.pop("indirizzo")
    if "indirizzo" in scelte and "civico" in scelte and "odonimo" not in scelte:
        # la colonna "indirizzo" contiene solo la via, il numero e' a parte
        scelte["odonimo"] = scelte.pop("indirizzo")
    # x/y solo se sembrano gradi (non metri UTM)
    for ruolo in ("lat", "lon"):
        if ruolo in scelte and ruolo not in forzate:
            vals = [_num(r[scelte[ruolo]]) for r in righe[:200] if scelte[ruolo] < len(r)]
            vals = [v for v in vals if v is not None]
            if vals and not all(-180 <= v <= 180 for v in vals):
                log(f"  colonna '{header[scelte[ruolo]]}' non sembra in gradi (WGS84): ignorata")
                scelte.pop(ruolo)
    return scelte


def _num(s):
    try:
        return float(str(s).strip().replace(",", "."))
    except ValueError:
        return None


def leggi_coordinate(row, col):
    lat = lon = None
    if "lat" in col and "lon" in col:
        lat, lon = _num(_cella(row, col["lat"])), _num(_cella(row, col["lon"]))
    elif "geo" in col:
        v = _cella(row, col["geo"])
        if "." in v:
            nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", v)]
        else:
            nums = [float(x.replace(",", ".")) for x in re.findall(r"-?\d+(?:,\d+)?", v)]
        if len(nums) >= 2:
            if v.strip().upper().startswith("POINT"):
                lon, lat = nums[0], nums[1]     # WKT: POINT(lon lat)
            else:
                lat, lon = nums[0], nums[1]     # "lat, lon"
    if lat is None or lon is None:
        return None
    if 35 <= lon <= 48 and 6 <= lat <= 19:  # invertite
        lat, lon = lon, lat
    if not (35 <= lat <= 48 and 6 <= lon <= 19):
        return None
    return lat, lon


def _cella(row, i):
    return row[i].strip() if i is not None and i < len(row) else ""


# =========================================================================
# Scomposizione di un indirizzo completo
# =========================================================================
RE_CAP = re.compile(r"(?:^|[\s,\-])\d{5}(?=\s|,|$).*$")
RE_INTERNO = re.compile(r"(\d[A-Z]?)[\s,\-]+(INT|INTERNO|SCALA|PIANO|LOTTO|PAL|PALAZZINA|"
                        r"EDIFICIO|CASELLA)\b\.?.*$")
RE_NUMERO = re.compile(r"(?<![A-Z0-9])(\d{1,5})(?:\s*[/\-]\s*(\d{1,3})\b|"
                       r"\s*[/\-]?\s*([A-Z]{1,3})\b|\s+(BIS|TER|QUATER)\b)?")
RE_PREFISSO_NUM = re.compile(r"[\s,]+(N|N\.|NR|NR\.|NUM|NUM\.|NUMERO|CIV|CIV\.|CIVICO)\s*$")


def scomponi(indirizzo, nome_comune=""):
    """Restituisce una lista di ipotesi (via, civico, esponente, nota), dalla piu'
    probabile. Si prova ogni numero presente partendo dall'ultimo, perche' in
    'Via 4 Novembre 12' il primo numero fa parte del nome della strada."""
    s = senza_accenti(indirizzo.upper()).replace("`", "'").replace("\u2019", "'")
    s = s.replace("°", " ").replace("N.RO", "N").strip()
    s = re.sub(r"\s+", " ", s)
    if not s:
        return []
    s = RE_CAP.sub("", s).strip(" ,-")
    if nome_comune:
        nc = senza_accenti(nome_comune.upper())
        s = re.sub(r"[\s,\-]+" + re.escape(nc) + r"(\s*\(\s*[A-Z]{2}\s*\))?\s*$", "", s).strip()
    s = re.sub(r"\s*\(\s*[A-Z]{2}\s*\)\s*$", "", s).strip(" ,")
    s = RE_INTERNO.sub(r"\1", s).strip(" ,")
    if RE_KM.search(s):
        via = re.split(r"[\s,]+KM\b", s)[0].strip(" ,")
        return [(via, "", "", "civico chilometrico")]
    if RE_SNC.search(s):
        via = RE_SNC.sub("", s).strip(" ,")
        via = RE_PREFISSO_NUM.sub("", via).strip(" ,")
        return [(via, "SNC", "", "")]
    ipotesi = []
    numeri = list(RE_NUMERO.finditer(s))
    for m in reversed(numeri):
        via = RE_PREFISSO_NUM.sub("", s[:m.start()]).strip(" ,-")
        if not via or not re.search(r"[A-Z]{2}", via):
            continue
        esp = (m.group(2) or m.group(3) or m.group(4) or "").strip()
        resto = s[m.end():].strip(" ,")
        nota = ""
        if resto and re.match(r"^[\-/]\s*\d", resto):
            nota = "intervallo di civici"
        ipotesi.append((via, m.group(1), esp, nota))
        if esp.isdigit():  # "12/14" o "12-14": anche come intervallo
            ipotesi.append((via, m.group(1), "", "intervallo di civici"))
    ipotesi.append((s, "", "", ""))  # nessun civico
    return ipotesi


# =========================================================================
# Confronto di una riga
# =========================================================================
ESITI = ["CODICE ANNCSU", "IDENTICO AD ANNCSU", "CORRISPONDENTE", "CIVICO NON IN ANNCSU",
         "CIVICO NON INDICATO", "STRADA NON TROVATA", "INDIRIZZO GENERICO O MANCANTE",
         "NON VERIFICABILE"]


def distanza_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


DUG_URBANE = {"VIA", "VIALE", "PIAZZA", "PIAZZALE", "PIAZZETTA", "LARGO", "CORSO", "VICOLO",
               "VICO", "VICOLETTO", "STRADA", "SALITA", "DISCESA", "BORGO", "CALLE", "RAMPA",
               "LUNGOMARE", "LUNGOLAGO", "LUNGARNO", "PASSAGGIO", "GALLERIA", "TRAVERSA",
               "STRADELLA", "CORTE", "CORTILE", "PASSEGGIATA", "SCALINATA", "CALATA", "RUGA"}
# Tipi di strada che possono essere varianti l'uno dell'altro (Via/Viale): un
# dataset che scrive "Via" al posto di "Viale" indica con buona probabilita' la
# stessa strada; "Via" al posto di "Piazza" no.
FAMIGLIE_DUG = [{"VIA", "VIALE"}, {"PIAZZA", "PIAZZALE", "PIAZZETTA", "LARGO"},
                {"VICO", "VICOLO", "VICOLETTO", "VIUZZA"}, {"STRADA", "STRADELLA", "STRADONE"},
                {"CORTE", "CORTILE"}, {"SALITA", "SCALINATA", "RAMPA"}]


def stessa_famiglia(a, b):
    return any(a in f and b in f for f in FAMIGLIE_DUG)


DUG_TUTTE = DUG_URBANE | {
    "LOCALITA", "FRAZIONE", "CONTRADA", "BORGATA", "REGIONE", "CASCINA", "VOCABOLO", "SESTIERE",
    "RIONE", "CASE", "VILLAGGIO", "NUCLEO", "CIRCONVALLAZIONE", "PODERE", "RONCO", "CONTRA",
    "ZONA", "QUARTIERE", "TANGENZIALE", "STRADONE", "VIOTTOLO", "SENTIERO", "MULATTIERA",
    "BORGHETTO", "CAMPO", "CAMPIELLO", "FONDAMENTA", "RIVA", "RIO", "SALIZADA", "CASALE",
    "MASSERIA", "TENUTA", "VILLA", "PARCO", "PASSO", "VARIANTE", "RACCORDO", "AUTOSTRADA",
    "LUNGOFIUME", "LUNGOTEVERE", "LUNGOPO", "ALZAIA", "ARGINE", "SCALA", "SCALETTA", "VIELLA",
    "CORSIA", "ROTONDA", "TRATTURO", "CARRARECCIA", "VIOTTOLA"}
PAROLE_GENERICHE = {"COMUNALE", "PROVINCIALE", "STATALE", "VICINALE", "NAZIONALE", "REGIONALE",
                    "PRIVATA", "NUOVA", "VECCHIA", "NORD", "SUD", "EST", "OVEST", "INTERNA",
                    "INTERNO", "PRINCIPALE", "SUPERIORE", "INFERIORE", "ALTA", "BASSA",
                    "CENTRALE", "PUBBLICA", "MAESTRA", "GRANDE", "PICCOLA"}


# Parole che distinguono strade diverse con lo stesso nome (VIA ROMA / VIA ROMA NORD):
# se sono la differenza tra due nomi, i nomi non vanno considerati la stessa strada
DISTINTIVE = {"NORD", "SUD", "EST", "OVEST", "ALTO", "ALTA", "BASSO", "BASSA", "SUPERIORE",
              "INFERIORE", "VECCHIO", "VECCHIA", "NUOVO", "NUOVA", "PRIMO", "PRIMA", "SECONDO",
              "SECONDA", "INTERNO", "INTERNA", "ESTERNO", "ESTERNA", "TRAVERSA", "VICOLO",
              "PROLUNGAMENTO", "DIRAMAZIONE", "LATERALE", "PRIVATA", "VICINALE", "COMUNALE",
              "PROVINCIALE", "STATALE", "CIRCONVALLAZIONE", "LOC", "LOCALITA", "FRAZ",
              "FRAZIONE", "1", "2", "3", "4", "5", "6", "7", "8", "9"}


def parole_in_piu(corto, lungo):
    """Parole del nome lungo che non corrispondono a parole (o iniziali) del corto."""
    resto = list(lungo)
    for t in corto:
        if t in resto:
            resto.remove(t)
        elif len(t) == 1:
            m = next((x for x in resto if x.startswith(t) and len(x) > 1), None)
            if m:
                resto.remove(m)
    return resto


def _contenuto(corto, lungo):
    """Ogni parola del nome corto e' nel lungo; un'iniziale (G) vale per una parola
    che comincia con quella lettera (GIUSEPPE). S e' 'San/Santa': deve esserci."""
    resto = list(lungo)
    for t in corto:
        if t in resto:
            resto.remove(t)
            continue
        if len(t) == 1 and t != "S":
            m = next((x for x in resto if x.startswith(t) and len(x) > 1), None)
            if m:
                resto.remove(m)
                continue
        return False
    return True


class Verificatore:
    def __init__(self, anncsu, soglia_simile=0.88):
        self.a = anncsu
        self.soglia = soglia_simile
        self._cache = {}

    def cerca_strada(self, belf, via):
        """-> (livello, [righe strade]) con livello in IDENTICA, NORMALIZZATA,
        SIMILE, AMBIGUA, NESSUNA."""
        k = (belf, via)
        if k in self._cache:
            return self._cache[k]
        strade = self.a.strade_comune(belf)
        lett = confronto_letterale(via)
        norm = norm_odonimo(via)
        rid = forma_ridotta(norm)
        ris = ("NESSUNA", [])
        ident = [s for s in strade if s[3] == lett]
        if ident:
            ris = ("IDENTICA", ident)
        else:
            eq = [s for s in strade if s[2] == norm] or [s for s in strade if s[4] == rid and rid]
            if eq:
                ris = ("NORMALIZZATA", eq)
            elif rid:
                ris = self._simile(strade, rid, norm)
        self._cache[k] = ris
        if len(self._cache) > 200000:
            self._cache.clear()
        return ris

    def _simile(self, strade, rid, norm=""):
        tok = rid.split()
        numeri_rid = [t for t in tok if t.isdigit()]
        dug, corpo = tok[0], tok[1:]
        set_corpo = set(corpo)
        migliori, best = [], 0.0
        for s in strade:
            st = s[4].split()
            if len(st) < 1:
                continue
            s_corpo = st[1:]
            stessa_dug = st[0] == dug
            sc = 0.0
            if [t for t in st if t.isdigit()] != numeri_rid:
                continue   # "SP 71" non e' "SP 47": i numeri devono coincidere
            # tipo di strada mancante nel dataset ("ANTONIO PIZZUTO", "LA BOTTE")
            if dug not in DUG_TUTTE and s_corpo and " ".join(st[1:]) == rid and \
                    any(len(t) >= 4 and t not in PAROLE_GENERICHE for t in tok):
                # preferita la strada in cui coincidono anche gli articoli
                sc = 0.91 if " ".join(s[2].split()[1:]) == norm else 0.9
                if sc > best + 1e-9:
                    migliori, best = [s], sc
                elif abs(sc - best) <= 1e-9:
                    migliori.append(s)
                continue
            # nome incompleto: tutte le parole del nome piu' corto stanno nel piu' lungo
            # (VIA GRAMSCI / VIA ANTONIO GRAMSCI, VIA DANTE / VIA DANTE ALIGHIERI)
            dataset_piu_lungo = len(corpo) > len(s_corpo)
            if corpo and s_corpo:
                corto, lungo = (s_corpo, corpo) if dataset_piu_lungo else (corpo, s_corpo)
                extra = parole_in_piu(corto, lungo)
                ok_extra = not any(t in DISTINTIVE or t in DUG_TUTTE or t in DUG for t in extra)
                if stessa_dug and ok_extra and _contenuto(corto, lungo) and corto != lungo \
                        and any(len(t) >= 4 for t in corto):
                    # nome incompleto: VIA GRAMSCI / VIA ANTONIO GRAMSCI
                    sc = 0.95 if corpo[-1] == s_corpo[-1] else 0.92
                elif not stessa_dug and stessa_famiglia(dug, st[0]) and ok_extra and \
                        not dataset_piu_lungo and _contenuto(corto, lungo) and \
                        corpo[-1] == s_corpo[-1] and \
                        any(len(t) >= 4 and t not in PAROLE_GENERICHE for t in corto):
                    # VIA ALLENDE / VIALE SALVADOR ALLENDE
                    sc = 0.89
            if sc == 0.0 and (stessa_dug or stessa_famiglia(dug, st[0])) and corpo and s_corpo:
                # errori di battitura: somiglianza calcolata sul solo nome, senza il tipo di
                # strada (che la gonfierebbe), e solo tra tipi di strada compatibili
                a_, b_ = " ".join(corpo), " ".join(s_corpo)
                sm = difflib.SequenceMatcher(None, a_, b_)
                if sm.real_quick_ratio() >= self.soglia and sm.quick_ratio() >= self.soglia:
                    sc = sm.ratio()
                    if not stessa_dug:
                        sc -= 0.03
                    if sc >= self.soglia and (set(corpo) ^ set(s_corpo)) & DISTINTIVE:
                        sc = 0.0
                if not stessa_dug and s_corpo == corpo and \
                        any(len(t) >= 4 and t not in PAROLE_GENERICHE for t in corpo):
                    sc = 0.9   # stesso nome, tipo di strada della stessa famiglia (VIA/VIALE)
            if sc > best + 1e-9:
                migliori, best = [s], sc
            elif abs(sc - best) <= 1e-9 and sc > 0:
                migliori.append(s)
        if best < self.soglia:
            return ("NESSUNA", [])
        if len({m[2] for m in migliori}) > 1:
            return ("AMBIGUA", migliori)
        return ("SIMILE", migliori)

    def cerca_civico(self, strade, civico, esp):
        """-> (stato, riga) con stato ESATTO, ESPONENTE DIVERSO, ASSENTE."""
        ids = list(dict.fromkeys(s[0] for s in strade))
        if civico == "SNC":
            for sid in ids:
                r = self.a.civici(sid, "SNC")
                if r:
                    return "ESATTO", r[0]
            return "ASSENTE", None
        num = civico.lstrip("0") or civico
        e = norm_esponente(esp)
        chiave = num + ("/" + e if e else "")
        for sid in ids:
            r = self.a.civici(sid, chiave)
            if r:
                return "ESATTO", r[0]
        for sid in ids:
            r = self.a.numeri_strada(sid, num)
            if r:
                return "ESPONENTE DIVERSO", r[0]
        return "ASSENTE", None


# =========================================================================
# Tipo di differenza tra come il dataset scrive la strada e come la scrive ANNCSU
# =========================================================================
TIPI_DIFF = [
    "iniziale al posto del nome",          # Via M. Rossi / VIA MARIO ROSSI
    "parte del nome omessa",               # Via Rossi / VIA MARIO ROSSI
    "parole in piu' rispetto ad ANNCSU",
    "tipo di strada abbreviato",           # V.le / VIALE
    "tipo di strada diverso",              # Via / VIALE
    "tipo di strada mancante",             # Lucese / VIA LUCESE
    "San/Santa abbreviato",                # S. Maria / SANTA MARIA
    "titoli o parole abbreviate",          # F.lli, Dott., Prof.
    "numeri scritti diversamente",         # XX / VENTI / 20
    "articoli o preposizioni diversi",     # Via Mille / VIA DEI MILLE
    "nome e cognome invertiti",            # Via Matteucci Carlo / VIA CARLO MATTEUCCI
    "accenti, apostrofi o punteggiatura",  # Localita' / LOCALITÀ
    "grafia diversa o errore di battitura",
]
_ABBR_TITOLI = set(ALTRE)


def tipo_differenza(via, odonimo):
    """Elenco delle differenze tra il nome di strada del dataset e quello ANNCSU."""
    if confronto_letterale(via) == confronto_letterale(odonimo):
        return []
    a = senza_accenti(via.upper()).replace("`", "'").replace("\u2019", "'")
    a = re.sub(r"\b([A-Z])[./]([A-Z]{1,5})\b\.?", r"\1\2", a)
    ta = re.sub(r"[^A-Z0-9]+", " ", a).split()
    b = senza_accenti(odonimo.upper()).replace("`", "'").replace("\u2019", "'")
    b = re.sub(r"\b([A-Z])[./]([A-Z]{1,5})\b\.?", r"\1\2", b)
    tb = re.sub(r"[^A-Z0-9]+", " ", b).split()
    if ta == tb:
        return ["accenti, apostrofi o punteggiatura"]
    tipi = []
    if ta and tb and ta[0] != tb[0]:
        espanso = DUG.get(ta[0], ta[0]).split()[0]
        if espanso == tb[0]:
            tipi.append("tipo di strada abbreviato")
        elif espanso not in DUG_TUTTE and ta == tb[1:len(ta) + 1]:
            tipi.append("tipo di strada mancante")
            return tipi
        elif espanso not in DUG_TUTTE and forma_ridotta(norm_odonimo(via)) == \
                " ".join(forma_ridotta(norm_odonimo(odonimo)).split()[1:]):
            tipi.append("tipo di strada mancante")
            return tipi
        else:
            tipi.append("tipo di strada diverso")
    corpo_a, corpo_b = ta[1:], tb[1:]
    for i, t in enumerate(corpo_a):   # "Vico I di V. Roma": tipo di strada abbreviato all'interno
        prec = corpo_a[i - 1] if i else ta[0]
        if t in DUG and DUG[t] != t and i < len(corpo_a) - 1 and \
                (prec in VUOTE or prec in NUMERI or prec.isdigit()) and \
                DUG[t].split()[0] in corpo_b:
            if "tipo di strada abbreviato" not in tipi:
                tipi.append("tipo di strada abbreviato")
    if any(t in SANTI and t not in ("SAN", "SANTA", "SANTO", "SANTI", "SANT") for t in corpo_a) and \
            any(t in ("SAN", "SANTA", "SANTO", "SANTI", "SANT") for t in corpo_b):
        tipi.append("San/Santa abbreviato")
    if any(t in _ABBR_TITOLI for t in corpo_a) and not any(t in _ABBR_TITOLI for t in corpo_b):
        tipi.append("titoli o parole abbreviate")
    num_a = [NUMERI.get(t, t) for t in corpo_a if t in NUMERI or t.isdigit()]
    num_b = [NUMERI.get(t, t) for t in corpo_b if t in NUMERI or t.isdigit()]
    if num_a and num_a == num_b and [t for t in corpo_a if t in NUMERI or t.isdigit()] != \
            [t for t in corpo_b if t in NUMERI or t.isdigit()]:
        tipi.append("numeri scritti diversamente")
    # confronto delle parole significative, dopo la normalizzazione
    na = forma_ridotta(norm_odonimo(via)).split()[1:]
    nb = forma_ridotta(norm_odonimo(odonimo)).split()[1:]
    if na != nb:
        corto, lungo = (na, nb) if len(na) <= len(nb) else (nb, na)
        if na and nb and sorted(na) == sorted(nb):
            tipi.append("nome e cognome invertiti")
        elif na and nb and _contenuto(corto, lungo):
            if any(len(t) == 1 and t != "S" and t not in nb for t in na):
                tipi.append("iniziale al posto del nome")
            if len(na) < len(nb):
                tipi.append("parte del nome omessa")
            elif len(na) > len(nb):
                tipi.append("parole in piu' rispetto ad ANNCSU")
        else:
            tipi.append("grafia diversa o errore di battitura")
    else:
        art_a = [t for t in norm_odonimo(via).split()[1:] if t in VUOTE]
        art_b = [t for t in norm_odonimo(odonimo).split()[1:] if t in VUOTE]
        if art_a != art_b:
            tipi.append("articoli o preposizioni diversi")
    if not tipi:
        tipi.append("accenti, apostrofi o punteggiatura")
    return list(dict.fromkeys(tipi))


# =========================================================================
# Analisi del dataset
# =========================================================================
def cerca_colonna_codici(header, righe, col_belf, anncsu, esclusa):
    """Cerca colonne che contengono PROGRESSIVO_ACCESSO ANNCSU coerenti con il comune."""
    migliori = None
    campione = righe[:500]
    for i, h in enumerate(header):
        if i in esclusa:
            continue
        vals = [(_cella(r, i), col_belf(r)) for r in campione]
        vals = [(v, b) for v, b in vals if v.isdigit() and b]
        if len(vals) < max(5, len(campione) // 5):
            continue
        ok = 0
        for v, b in vals[:200]:
            hit = anncsu.per_progressivo(int(v))
            if hit and hit[0] == b:
                ok += 1
        quota = ok / min(len(vals), 200)
        if quota >= 0.5 and (migliori is None or quota > migliori[1]):
            migliori = (i, quota)
    return migliori


def analizza(args):
    anncsu, amb, data_anncsu = prepara_indice(args.anncsu, args.cache, args.ambito,
                                              args.sep_anncsu)
    comuni = Comuni(args.elenco_comuni)
    header, righe, sep, enc = leggi_dataset(args.dataset, args.sep, args.encoding)
    forzate = {k: getattr(args, "col_" + k) for k in NOMI_COLONNE
               if getattr(args, "col_" + k, None)}
    col = riconosci_colonne(header, righe, forzate)

    # comune fisso (dataset di un solo comune)
    belf_fisso = None
    if args.comune:
        belf_fisso, come = comuni.risolvi(args.comune)
        if not belf_fisso and re.fullmatch(r"[A-Za-z]\d{3}", args.comune.strip()):
            belf_fisso = args.comune.strip().upper()
        if not belf_fisso:
            sys.exit(f"Comune '{args.comune}' non riconosciuto ({come}). "
                     f"Usa il codice ISTAT o il codice catastale.")
        log(f"Tutte le righe sono attribuite a {belf_fisso} {comuni.nome(belf_fisso)}")
    elif "comune" not in col and "cod_comune" not in col:
        sys.exit("Non trovo una colonna con il comune. Indicala con --col-comune o "
                 "--col-cod-comune, oppure usa --comune se il dataset e' di un solo comune.\n"
                 f"Colonne disponibili: {', '.join(header)}")
    if "indirizzo" not in col and "odonimo" not in col:
        sys.exit("Non trovo una colonna con l'indirizzo. Indicala con --col-indirizzo "
                 "(indirizzo completo) oppure --col-odonimo e --col-civico.\n"
                 f"Colonne disponibili: {', '.join(header)}")

    descr = {k: header[v] for k, v in col.items()}
    log("Colonne usate: " + ", ".join(f"{k}={v!r}" for k, v in descr.items()))

    cache_comuni = {}

    def belf_riga(r):
        if belf_fisso:
            return belf_fisso
        val = _cella(r, col.get("cod_comune")) or _cella(r, col.get("comune"))
        prov = _cella(r, col.get("provincia"))
        k = (val, prov)
        if k not in cache_comuni:
            b, come = comuni.risolvi(val, prov)
            if b is None and "cod_comune" in col and "comune" in col:
                b, come = comuni.risolvi(_cella(r, col["comune"]), prov)
            if b is not None and b not in anncsu.belf:
                b, come = None, "comune assente da ANNCSU"
            cache_comuni[k] = (b, come)
        return cache_comuni[k][0]

    # colonna con identificativi ANNCSU
    if "codice" not in col:
        cc = cerca_colonna_codici(header, righe, belf_riga, anncsu, set(col.values()))
        if cc:
            col["codice"] = cc[0]
            log(f"La colonna '{header[cc[0]]}' contiene progressivi ANNCSU "
                f"({cc[1]:.0%} del campione): uso anche quella")

    ver = Verificatore(anncsu, args.soglia_simile)
    nuove = ["anncsu_esito", "anncsu_strada", "anncsu_differenza", "anncsu_civico_trovato",
             "anncsu_odonimo",
             "anncsu_civico", "anncsu_progressivo_accesso", "anncsu_distanza_m",
             "anncsu_coordinate_identiche", "anncsu_codice_catastale", "anncsu_comune",
             "anncsu_note"]
    uscita = []
    esiti = Counter()
    per_comune = defaultdict(Counter)
    per_gruppo = defaultdict(Counter)
    i_gruppo = None
    if args.gruppo:
        if args.gruppo not in header:
            sys.exit(f"Colonna '{args.gruppo}' non trovata. Colonne: {', '.join(header)}")
        i_gruppo = header.index(args.gruppo)
    strade_mancanti = Counter()
    forme_diverse = Counter()
    tipi_diff = Counter()
    esempi_diff = defaultdict(Counter)
    distanze = []
    identiche = 0
    con_coord = 0
    t0 = time.time()
    for n_riga, r in enumerate(righe, 1):
        belf = belf_riga(r)
        nome_c = comuni.nome(belf) if belf else ""
        res = dict.fromkeys(nuove, "")
        res["anncsu_codice_catastale"] = belf or ""
        res["anncsu_comune"] = nome_c
        note = []
        hit = None
        livello_s, stato_c = "", ""
        if not belf:
            val = _cella(r, col.get("cod_comune")) or _cella(r, col.get("comune"))
            esito = "NON VERIFICABILE"
            note.append(f"comune non riconosciuto: {val!r} "
                        f"({cache_comuni.get((val, _cella(r, col.get('provincia'))), (0, ''))[1]})")
        else:
            # 1. identificativo ANNCSU
            if "codice" in col and _cella(r, col["codice"]).isdigit():
                h = anncsu.per_progressivo(int(_cella(r, col["codice"])))
                if h and h[0] == belf:
                    hit = ("CODICE", h)
            # 2. indirizzo
            if "odonimo" in col:
                via = _cella(r, col["odonimo"])
                civ = _cella(r, col.get("civico"))
                esp = _cella(r, col.get("esponente"))
                ip = []
                if via:
                    m = re.match(r"^\s*(\d{1,5})\s*[/\-]?\s*([A-Za-z]{1,3}|\d{1,3})?\s*$", civ)
                    if civico_vuoto(civ):
                        civ = ""
                    if RE_SNC.search(civ.upper()):
                        ip = [(via, "SNC", "", "")]
                    elif m and civ.strip(" ,-/0"):
                        ip = [(via, m.group(1), esp or (m.group(2) or ""), "")]
                    elif civ.strip(" ,-/0"):
                        # civico non numerico (es. "km 3", "12 int. 4"): lo si legge
                        # insieme alla via
                        ip = scomponi(f"{via} {civ}", nome_c)
                    else:
                        ip = [(via, "", "", "")]
                    # la via potrebbe contenere anche il numero ("via roma 12")
                    ip += [x for x in scomponi(via, nome_c) if x[1]]
                    # localita' aggiunta in coda ("VIA DEL GIARDINO LOC. S. CONCORDIO")
                    taglio = re.split(r"[\s,\-]+(?:LOC|LOCALITA|LOCALITÀ|FRAZ|FRAZIONE)\b\.?",
                                      via.upper(), maxsplit=1)
                    if len(taglio) == 2 and re.search(r"[A-Z]{2}", taglio[0]) and \
                            len(taglio[0].split()) >= 2:
                        ip += [(taglio[0].strip(" ,-"), c, e, "localita' in coda ignorata")
                               for _, c, e, _n in ip[:1]]
            else:
                ip = scomponi(_cella(r, col["indirizzo"]), nome_c)
            testo_ind = _cella(r, col["odonimo"]) if "odonimo" in col else \
                _cella(r, col["indirizzo"])
            generico = indirizzo_generico(testo_ind, nome_c)
            if generico:
                ip = []
            scelta = None
            RANGO_S = {"IDENTICA": 3, "NORMALIZZATA": 2, "SIMILE": 1, "AMBIGUA": 0}
            RANGO_C = {"ESATTO": 2, "ESPONENTE DIVERSO": 1}
            migliore = None
            for via, civ, esp, nota in ip:
                if not via:
                    continue
                liv, strade = ver.cerca_strada(belf, via)
                if liv == "NESSUNA":
                    continue
                st_c = ""
                if civ and liv != "AMBIGUA":
                    st_c, _ = ver.cerca_civico(strade, civ, esp)
                punti = (RANGO_S[liv], RANGO_C.get(st_c, 0))
                if migliore is None or punti > migliore[0]:
                    migliore = (punti, (via, civ, esp, nota, liv, strade))
                if punti[0] >= 2 and punti[1] == 2:
                    break   # strada e civico trovati: inutile provare altre letture
            if migliore:
                scelta = migliore[1]
            if scelta is None and ip:
                via = ip[0][0]
                scelta = (via, ip[0][1], ip[0][2], ip[0][3], "NESSUNA", [])
            if scelta is None:
                esito = "INDIRIZZO GENERICO O MANCANTE" if hit is None else "CODICE ANNCSU"
                note.append(generico or "indirizzo vuoto")
            else:
                via, civ, esp, nota, livello_s, strade = scelta
                if nota:
                    note.append(nota)
                if livello_s == "NESSUNA":
                    esito = "STRADA NON TROVATA"
                    strade_mancanti[(belf, norm_odonimo(via) or via)] += 1
                elif livello_s == "AMBIGUA":
                    esito = "STRADA NON TROVATA"
                    note.append("piu' strade simili: " + " | ".join(
                        sorted({s[1] for s in strade})[:3]))
                else:
                    res["anncsu_odonimo"] = strade[0][1]
                    if livello_s != "IDENTICA":
                        forme_diverse[(confronto_letterale(via), strade[0][1])] += 1
                        diff = tipo_differenza(via, strade[0][1])
                        res["anncsu_differenza"] = ", ".join(diff)
                        for d in diff:
                            tipi_diff[d] += 1
                            esempi_diff[d][(confronto_letterale(via), strade[0][1])] += 1
                    if not civ:
                        esito = "CIVICO NON INDICATO"
                    elif civ == "SNC" and ver.cerca_civico(strade, "SNC", "")[0] != "ESATTO":
                        # "snc" nel dataset e nessun accesso senza numero su quella strada in
                        # ANNCSU: e' un indirizzo senza numero, non un civico sbagliato
                        esito = "CIVICO NON INDICATO"
                        note.append("snc nel dataset")
                    else:
                        stato_c, rc = ver.cerca_civico(strade, civ, esp)
                        if rc:
                            res["anncsu_civico"] = rc[0] + (("/" + rc[1]) if rc[1] else "") + \
                                (" rosso" if norm_semplice(rc[2] or "") in ("R", "ROSSO") else "")
                            res["anncsu_progressivo_accesso"] = rc[3] or ""
                            if hit is None:
                                hit = ("INDIRIZZO", rc)
                        if stato_c == "ASSENTE":
                            esito = "CIVICO NON IN ANNCSU"
                        elif livello_s == "IDENTICA" and stato_c == "ESATTO":
                            esito = "IDENTICO AD ANNCSU"
                        else:
                            esito = "CORRISPONDENTE"
                            if stato_c == "ESPONENTE DIVERSO":
                                note.append("esponente diverso da ANNCSU")
                                tipi_diff["esponente del civico diverso"] += 1
                                res["anncsu_differenza"] = ", ".join(
                                    [x for x in [res["anncsu_differenza"],
                                                 "esponente del civico diverso"] if x])
            if hit and hit[0] == "CODICE":
                esito = "CODICE ANNCSU"
                h = hit[1]
                res["anncsu_progressivo_accesso"] = _cella(r, col["codice"])
                res["anncsu_odonimo"] = res["anncsu_odonimo"] or h[1]
                res["anncsu_civico"] = res["anncsu_civico"] or (h[2] + (("/" + h[3]) if h[3] else ""))
        res["anncsu_strada"] = {"IDENTICA": "identica", "NORMALIZZATA": "scritta diversamente",
                                "SIMILE": "simile", "AMBIGUA": "ambigua",
                                "NESSUNA": "non trovata"}.get(livello_s, "")
        res["anncsu_civico_trovato"] = {"ESATTO": "si", "ESPONENTE DIVERSO": "esponente diverso",
                                        "ASSENTE": "no"}.get(stato_c, "")
        # coordinate
        pos = leggi_coordinate(r, col)
        if pos:
            con_coord += 1
        if pos and hit:
            x, y = hit[1][4], hit[1][5]
            if x is not None and y is not None:
                d = distanza_m(pos[0], pos[1], y, x)
                res["anncsu_distanza_m"] = f"{d:.1f}"
                distanze.append(d)
                if abs(pos[0] - y) < 5e-7 and abs(pos[1] - x) < 5e-7:
                    res["anncsu_coordinate_identiche"] = "si"
                    identiche += 1
                else:
                    res["anncsu_coordinate_identiche"] = "no"
        res["anncsu_esito"] = esito
        res["anncsu_note"] = "; ".join(note)
        esiti[esito] += 1
        per_comune[belf or "?"][esito] += 1
        if i_gruppo is not None:
            per_gruppo[_cella(r, i_gruppo) or "(vuoto)"][esito] += 1
        uscita.append(r + [""] * (len(header) - len(r)) + [res[k] for k in nuove])
        if n_riga % 10000 == 0:
            log(f"  {n_riga:,} righe verificate ({time.time() - t0:.0f}s)")

    scrivi_risultati(args, header, nuove, uscita, esiti, per_comune, strade_mancanti,
                     forme_diverse, distanze, identiche, con_coord, comuni, descr,
                     amb, data_anncsu, len(righe), sep, tipi_diff, esempi_diff,
                     per_gruppo)


# =========================================================================
# Risultati
# =========================================================================
def pct(a, b):
    return f"{100.0 * a / b:.1f}%" if b else "n/d"


def scrivi_risultati(args, header, nuove, uscita, esiti, per_comune, strade_mancanti,
                     forme_diverse, distanze, identiche, con_coord, comuni, descr,
                     amb, data_anncsu, n_tot, sep, tipi_diff, esempi_diff, per_gruppo=None):
    os.makedirs(args.out, exist_ok=True)
    base = os.path.splitext(os.path.basename(args.dataset))[0]

    def scrivi(nome, intest, righe):
        p = os.path.join(args.out, nome)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(intest)
            w.writerows(righe)
        return p

    p1 = scrivi(f"{base}_verificato.csv", header + nuove, uscita)
    p2 = scrivi(f"{base}_strade_non_trovate.csv",
                ["codice_catastale", "comune", "strada_normalizzata", "righe"],
                [[b, comuni.nome(b), v, n] for (b, v), n in strade_mancanti.most_common()])
    p3 = scrivi(f"{base}_forme_diverse.csv",
                ["come_scritto_nel_dataset", "come_in_anncsu", "tipo_differenza", "righe"],
                [[a, b, ", ".join(tipo_differenza(a, b)), n]
                 for (a, b), n in forme_diverse.most_common()])
    p4 = scrivi(f"{base}_per_comune.csv",
                ["codice_catastale", "comune", "righe", "allineati", "diversi",
                 "non_presenti_o_generici", "perc_allineati"] + ESITI,
                [[b, comuni.nome(b), sum(c.values()), al, dv, npr,
                  pct(al, al + dv + npr + c["CIVICO NON INDICATO"]).rstrip("%")]
                 + [c[e] for e in ESITI]
                 for b, c in sorted(per_comune.items(), key=lambda x: -sum(x[1].values()))
                 for al, dv, npr in [(c["CODICE ANNCSU"] + c["IDENTICO AD ANNCSU"],
                                      c["CORRISPONDENTE"],
                                      c["CIVICO NON IN ANNCSU"] + c["STRADA NON TROVATA"]
                                      + c["INDIRIZZO GENERICO O MANCANTE"])]])

    L = []

    def out(s=""):
        L.append(s)
        print(s)

    ver = n_tot - esiti["NON VERIFICABILE"]
    allineati = esiti["CODICE ANNCSU"] + esiti["IDENTICO AD ANNCSU"]
    diversi = esiti["CORRISPONDENTE"]
    assenti = esiti["CIVICO NON IN ANNCSU"] + esiti["STRADA NON TROVATA"]
    senza_civ = esiti["CIVICO NON INDICATO"]
    generici = esiti["INDIRIZZO GENERICO O MANCANTE"]
    out("=" * 74)
    out(f"VERIFICA CIVICI ANNCSU - {os.path.basename(args.dataset)}")
    out("=" * 74)
    out(f"ANNCSU: estrazione {amb} del {data_anncsu[:4]}-{data_anncsu[4:6]}-{data_anncsu[6:]}")
    out(f"Colonne usate: " + ", ".join(f"{k}={v!r}" for k, v in descr.items()))
    out(f"Righe: {n_tot:,}   verificabili: {ver:,}   non verificabili: "
        f"{esiti['NON VERIFICABILE']:,}")
    out()
    out("RISULTATO (percentuali sulle righe verificabili)")
    out(f"  Allineati ad ANNCSU               {allineati:>8,}  {pct(allineati, ver):>7}"
        f"   strada scritta come in ANNCSU e civico esistente"
        + (f" (di cui {esiti['CODICE ANNCSU']:,} con codice ANNCSU)" if esiti["CODICE ANNCSU"] else ""))
    out(f"  Diversi da ANNCSU                 {diversi:>8,}  {pct(diversi, ver):>7}"
        f"   l'indirizzo esiste ma la strada e' scritta diversamente")
    out(f"  Non presenti in ANNCSU            {assenti:>8,}  {pct(assenti, ver):>7}"
        f"   strada assente ({esiti['STRADA NON TROVATA']:,}) o civico assente "
        f"({esiti['CIVICO NON IN ANNCSU']:,})")
    if generici:
        out(f"  Indirizzo generico o mancante     {generici:>8,}  {pct(generici, ver):>7}"
            f"   vuoto, '.', 'territorio comunale', nome del comune...")
    if senza_civ:
        out(f"  Senza numero civico               {senza_civ:>8,}  {pct(senza_civ, ver):>7}"
            f"   strada trovata, civico vuoto o 'snc'")
    out(f"  {'-' * 46}")
    non_al = diversi + assenti + generici
    out(f"  NON ALLINEATI (diversi + non presenti + generici) "
        f"{non_al:>8,}  {pct(non_al, ver):>7}")

    if per_gruppo:
        out()
        out(f"PER {args.gruppo.upper()} (percentuali sulle righe verificabili del gruppo)")
        out(f"  {'valore':<34}{'righe':>8}{'allineati':>11}{'diversi':>9}{'non pres.':>11}"
            f"{'generici':>10}{'senza civ.':>11}{'NON ALL.':>10}")
        righe_g = []
        for v, c in sorted(per_gruppo.items(), key=lambda x: -sum(x[1].values())):
            vv = sum(c.values()) - c["NON VERIFICABILE"]
            al = c["CODICE ANNCSU"] + c["IDENTICO AD ANNCSU"]
            dv = c["CORRISPONDENTE"]
            npr = c["CIVICO NON IN ANNCSU"] + c["STRADA NON TROVATA"]
            gn = c["INDIRIZZO GENERICO O MANCANTE"]
            sc = c["CIVICO NON INDICATO"]
            righe_g.append([v, sum(c.values()), vv, al, dv, npr, gn, sc, dv + npr + gn])
        for rg in righe_g[:20]:
            v, tot, vv, al, dv, npr, gn, sc, na = rg
            out(f"  {v[:33]:<34}{tot:>8,}{pct(al, vv):>11}{pct(dv, vv):>9}{pct(npr, vv):>11}"
                f"{pct(gn, vv):>10}{pct(sc, vv):>11}{pct(na, vv):>10}")
        if len(righe_g) > 20:
            out(f"  ... altri {len(righe_g) - 20} valori nel file per gruppo")
        scrivi(f"{base}_per_gruppo.csv",
               [args.gruppo, "righe", "verificabili", "allineati", "diversi", "non_presenti",
                "generici", "senza_civico", "non_allineati"], righe_g)

    if tipi_diff:
        out()
        out("COME SONO SCRITTE DIVERSAMENTE LE STRADE")
        out("(righe con strada trovata ma scritta in modo diverso da ANNCSU; una riga puo' "
            "avere piu' differenze)")
        tot_diff = sum(1 for r in uscita if r[len(header) + 2])
        for t, n in tipi_diff.most_common():
            es = esempi_diff[t].most_common(1)
            esempio = f"   es. {es[0][0][0][:30]} -> {es[0][0][1][:30]}" if es else ""
            out(f"  {t:<38}{n:>7,}  {pct(n, tot_diff):>6}{esempio}")

    if con_coord:
        out()
        out(f"COORDINATE: righe con coordinate {con_coord:,}, confrontate con il civico "
            f"ANNCSU {len(distanze):,}")
        if distanze:
            ds = sorted(distanze)
            med = ds[len(ds) // 2]
            out(f"  coordinate identiche ad ANNCSU: {identiche:,} ({pct(identiche, len(ds))})")
            out(f"  distanza mediana: {med:.1f} m;  entro 10 m: "
                f"{pct(sum(d <= 10 for d in ds), len(ds))};  oltre 100 m: "
                f"{pct(sum(d > 100 for d in ds), len(ds))}")
    out()
    out("LETTURA")
    for riga in giudizio(esiti, ver, allineati, diversi, assenti + generici, identiche,
                         len(distanze), tipi_diff):
        out("  " + riga)
    out()
    out(f"  {'esito di dettaglio':<24}{'righe':>9}{'% verificabili':>16}")
    for e in ESITI:
        if esiti[e] and e != "NON VERIFICABILE":
            out(f"  {e:<24}{esiti[e]:>9,}{pct(esiti[e], ver):>16}")
    if strade_mancanti:
        out()
        out("Strade non trovate piu' frequenti:")
        for (b, v), n in strade_mancanti.most_common(8):
            out(f"  {comuni.nome(b)[:20]:<21}{v[:42]:<43}({n})")
    out()
    out(f"File: {p1}\n      {p2}\n      {p3}\n      {p4}")
    with open(os.path.join(args.out, f"{base}_riepilogo.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def giudizio(esiti, ver, allineati, diversi, assenti, identiche, n_dist, tipi_diff):
    """Poche frasi di lettura dei risultati: descrivono, non accusano."""
    if not ver:
        return ["Nessuna riga verificabile: controllare le colonne del comune e dell'indirizzo."]
    g = []
    q_al = allineati / ver
    q_non = (diversi + assenti) / ver
    if esiti["CODICE ANNCSU"] / ver >= 0.5:
        g.append("Il dataset conserva gli identificativi ANNCSU dei civici: e' agganciato "
                 "all'archivio nazionale.")
    elif q_al >= 0.9:
        g.append(f"Il {q_al:.0%} degli indirizzi e' scritto come in ANNCSU: il dataset usa "
                 "un indirizzario allineato ad ANNCSU.")
    elif q_al >= 0.5:
        g.append(f"Solo il {q_al:.0%} degli indirizzi e' scritto come in ANNCSU; il "
                 f"{q_non:.0%} e' diverso o assente: il dataset e' allineato ad ANNCSU solo "
                 "in parte.")
    else:
        g.append(f"Il {q_non:.0%} degli indirizzi e' diverso da ANNCSU o assente: il dataset "
                 "non usa ANNCSU come indirizzario.")
    if diversi + assenti:
        if diversi >= assenti:
            principale = tipi_diff.most_common(1)[0][0] if tipi_diff else ""
            g.append("La differenza prevalente e' nella scrittura delle strade"
                     + (f" (soprattutto: {principale})" if principale else "")
                     + ": indirizzi compilati a mano o presi da un'altra fonte.")
        else:
            g.append("Prevalgono strade o civici che in ANNCSU non esistono: indirizzi "
                     "sbagliati, non aggiornati, o civici mai censiti in ANNCSU.")
    q_gen = esiti["INDIRIZZO GENERICO O MANCANTE"] / ver
    if q_gen >= 0.05:
        g.append(f"Il {q_gen:.0%} delle righe non ha un indirizzo vero (vuoto, segnaposto, "
                 "'territorio comunale', solo il nome del comune).")
    q_senza = esiti["CIVICO NON INDICATO"] / ver
    if q_senza >= 0.1:
        g.append(f"Il {q_senza:.0%} delle righe ha la strada ma non il numero civico.")
    if n_dist and identiche / n_dist >= 0.5:
        g.append("Molte coordinate coincidono al centimetro con quelle ANNCSU: indizio "
                 "forte che la posizione sia stata presa da ANNCSU.")
    g.append("NB: un indirizzo scritto bene coincide con ANNCSU anche se viene da un'altra "
             "fonte; solo gli identificativi ANNCSU provano un legame diretto.")
    return g


# =========================================================================
def main():
    ap = argparse.ArgumentParser(
        description="Verifica se gli indirizzi di un CSV corrispondono ai civici ANNCSU.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", help="file CSV da verificare")
    ap.add_argument("--anncsu", required=True,
                    help="zip o CSV INDIR_<AMBITO>_yyyymmdd, o cartella che li contiene "
                         "(si usa l'estrazione piu' recente)")
    ap.add_argument("--ambito", help="ITA (predefinito) o codice regionale (VALL, LOMB...)")
    ap.add_argument("--comune", help="tutte le righe appartengono a questo comune "
                                     "(nome, codice ISTAT o codice catastale)")
    ap.add_argument("--elenco-comuni", default=os.path.join(QUI, "comuni_anncsu.csv"),
                    help="elenco comuni (predefinito: comuni_anncsu.csv accanto allo script)")
    ap.add_argument("--out", default="verifica_out", help="cartella dei risultati")
    ap.add_argument("--cache", default="anncsu_cache",
                    help="cartella dove salvare l'indice ANNCSU (riusato tra un dataset e l'altro)")
    ap.add_argument("--sep", help="separatore del CSV da verificare (predefinito: automatico)")
    ap.add_argument("--sep-anncsu", default=";",
                    help="separatore del file ANNCSU (predefinito ';', come nei file ufficiali). "
                         "Conta solo quando l'indice viene costruito")
    ap.add_argument("--encoding", help="codifica del CSV (predefinito: automatica)")
    ap.add_argument("--gruppo", metavar="COLONNA",
                    help="divide i risultati per i valori di questa colonna del dataset "
                         "(es. \"Natura del bene\", \"Tipologia Amministrazione\")")
    ap.add_argument("--soglia-simile", type=float, default=0.88,
                    help="somiglianza minima per considerare 'simile' un nome di strada (0-1)")
    g = ap.add_argument_group("colonne (se il riconoscimento automatico sbaglia)")
    g.add_argument("--col-comune", help="nome del comune")
    g.add_argument("--col-cod-comune", help="codice ISTAT o catastale del comune")
    g.add_argument("--col-provincia", help="sigla della provincia (per i comuni omonimi)")
    g.add_argument("--col-indirizzo", help="indirizzo completo (via e numero insieme)")
    g.add_argument("--col-odonimo", help="solo nome della strada")
    g.add_argument("--col-civico", help="solo numero civico")
    g.add_argument("--col-esponente", help="esponente/barrato del civico")
    g.add_argument("--col-lat", help="latitudine (gradi WGS84)")
    g.add_argument("--col-lon", help="longitudine (gradi WGS84)")
    g.add_argument("--col-geo", help="colonna unica con coordinate ('lat, lon' o POINT(lon lat))")
    g.add_argument("--col-codice", help="identificativo ANNCSU (progressivo accesso)")
    args = ap.parse_args()
    # i ruoli interni usano "cod_comune"
    analizza(args)


if __name__ == "__main__":
    main()
