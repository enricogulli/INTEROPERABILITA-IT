# INTEROPERABILITA-IT

Serie di script per valutare, a partire dai dati aperti, se e come le pubbliche
amministrazioni usano e mantengono aggiornate le banche dati nazionali. Gli script
non osservano direttamente i flussi di interoperabilità (es. le chiamate PDND), ma
ne misurano gli effetti sui dati pubblicati.

Tutti gli script usano solo la libreria standard di Python e funzionano senza rete.

## Indice

1. **[ANNCSU-INTEROPERABILITY-MODEL](https://github.com/enricogulli/INTEROPERABILITA-IT/tree/main/ANNCSU-INTEROPERABILITY-MODEL)**:
   confronta più estrazioni successive dell'indirizzario open data ANNCSU e misura,
   comune per comune, se i civici vengono aggiornati nel tempo (aggiunti, rimossi,
   georeferenziati) o se sono fermi a un unico conferimento. Può incrociare i
   risultati con i comuni finanziati dal PNRR (misura 1.3.1, avviso ANNCSU) per
   vedere cosa succede dopo l'erogazione del contributo.

2. **[ANNCSU-ADDRESS-VERIFICATION](https://github.com/enricogulli/INTEROPERABILITA-IT/tree/main/ANNCSU-ADDRESS-VERIFICATION)**:
   verifica se gli indirizzi di un dataset qualsiasi (es. open data MEF sugli
   immobili pubblici) corrispondono ai civici ANNCSU. Calcola la quota di indirizzi
   allineati, scritti diversamente (es. "Via M. Rossi" invece di "VIA MARIO ROSSI")
   o assenti da ANNCSU, e classifica i tipi di differenza: da qui si capisce se il
   dataset usa davvero l'indirizzario nazionale.
