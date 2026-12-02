# Scale dei valori nella GUI di voce immersiva

Questo documento descrive, valore per valore, i numeri che la GUI mostra nel pannello di destra: che scala usano, qual è il minimo e il massimo reale, come vengono trasformati in barre e perché una parola come «triste» non arriva al massimo. Contiene anche una proposta per rendere la scala più leggibile, con le alternative e i compromessi, da discutere in riunione.

Versione: 1.0 · 2 dicembre 2026

## 1. Perché questo documento

La GUI mostra quattro famiglie di numeri che **non sono confrontabili tra loro**: similarità coseno (0–1), giudizi su scala Likert (1–9), frequenze logaritmiche (zipf 0–8) e proporzioni (0–1). In più, le barre delle emozioni sono **relative alla parola**, non assolute. Il risultato è che un valore “medio” può sembrare pieno e un valore “alto” può sembrare basso.

L’obiettivo della riunione è decidere se:

1. lasciare i numeri come sono e aggiungere solo una legenda;
2. passare a barre assolute con una scala fissa;
3. normalizzare i valori (0–100, percentile o fasce) e con quale criterio.

## 2. Le scale in gioco

| scala | range | unità | significato | dove appare |
|---|---|---|---|---|
| similarità ItEM | 0,00–1,00 | coseno | vicinanza della parola al centroide di un’emozione | barre emozioni, chip, salienza |
| norme ANEW-It | 1–9 | Likert | valenza, arousal, dominanza, concretezza, immaginabilità, familiarità | norme parola, gauge frase |
| frequenza SUBTLEX | 0–8 | zipf (log) | frequenza d’uso; più alto = più comune | norma «frequenza zipf», chip «raro» |
| fonologia | 0,00–1,00 | proporzione | quota di consonanti dure o sonore | norme «durezza», «morbidezza» |
| latenza | millisecondi | ms | ritardo di comparsa di una parola | norme «ritardo», barre tempi |
| qualità ASR | variabile | — | lp, p_ns, cr, voc, rms | riga qualità della frase |

**Regola generale:** solo le norme ANEW e la frequenza zipf hanno un massimo “naturale” che una parola può raggiungere. Il coseno ItEM e le proporzioni fonologiche sono misure relative: il loro massimo teorico (1,0) non è raggiungibile nella pratica.

## 3. Pannello «parola»

### 3.1 Le otto emozioni: numeri assoluti, barre relative

Per ogni parola la GUI mostra le otto emozioni di Plutchik ordinate per intensità. Il numero accanto è il **coseno ItEM assoluto** (0–1). La barra, invece, è **normalizzata sul massimo di quella parola**:

```
larghezza_barra(emozione) = score(emozione) / max(score della parola)
```

Conseguenza: **l’emozione dominante ha sempre la barra al 100%**, qualunque sia il suo valore assoluto. Se una parola ha come massimo 0,49, la barra piena rappresenta 0,49, non 1,0. È la principale fonte di fraintendimento.

| campo | range | lettura |
|---|---|---|
| `emotions.<nome>` | 0,00–1,00 | coseno ItEM assoluto |
| barra | 0–100% | **relativa** al massimo della parola |
| chip nel testo | colore 0–1 | `(score − 0,30) / 0,40`, tagliato a 0–1 |
| chip «raro» | classe | `zipf < 3,6` |

Soglie pratiche del coseno ItEM, usate nel resto del documento:

| valore | classe | lettura |
|---|---|---|
| < 0,30 | rumore | non è un’emozione, il chip resta grigio |
| 0,30–0,45 | debole | associazione tenue |
| 0,45–0,60 | moderata | associazione presente |
| 0,60–0,75 | chiara | associazione forte |
| 0,75–0,90 | forte | parola chiaramente emotiva |
| > 0,90 | prototipica | quasi assente nel lessico |

### 3.2 Norme psicologiche e fonologia

| riga | range | lettura |
|---|---|---|
| salienza | 0,00–1,00 | coseno dell’emozione dominante |
| distacco | 0,00–1,00 | dominante − seconda: 0 = ambigua, > 0,15 = dominante netta |
| valenza | 1–9 | 1 negativa, 5 neutra, 9 positiva |
| arousal | 1–9 | 1 calma, 9 eccitata |
| dominanza | 1–9 | 1 subita, 9 controllata |
| concretezza | 1–9 | 1 astratta, 9 concreta |
| immaginabilità | 1–9 | 1 difficile da rappresentare, 9 vivida |
| frequenza zipf | 0–8 | log-frequenza: 4–5 comune, 6–7 molto comune |
| durezza | 0,00–1,00 | quota di occlusive/affricate sulle consonanti |
| morbidezza | 0,00–1,00 | quota di liquide/nasali sulle consonanti |
| ritardo | ms | latenza di comparsa della parola |
| confidenza | 0,00–1,00 | probabilità del token secondo Whisper |

Note importanti:

- **familiarità** è presente nei dati e nei segnali OSC/MIDI, ma **non è mostrata** nel pannello parola. Lo stesso vale per dominanza e immaginabilità nel pannello frase.
- **ANEW-It copre solo 1.121 parole**: molte parole comuni non hanno valenza/arousal e la GUI mostra `—`. «triste» non c’è; «felice» sì.
- Il **ritardo** di una parola è `latenza_finale + (fine_frase − inizio_parola)`: la prima parola di una frase lunga paga tutta l’attesa.

## 4. Pannello «frase»

| campo | range | lettura |
|---|---|---|
| emozione dominante + numero | 0,00–1,00 | **media** dei coseni delle parole con emozione |
| gauge valenza | 0–9 (display) | media ANEW delle parole che hanno il dato |
| gauge arousal | 0–9 | idem |
| gauge concretezza | 1–9 | idem |
| parole note | conteggio | parole di contenuto note / parole di contenuto |
| qualità `lp` | ≈ −1,5…0 | log-prob media: meglio vicino a 0; soglia −0,85 |
| qualità `p_ns` | 0–1 | probabilità di non-parlato: meglio bassa; soglia 0,60 |
| qualità `cr` | 1–5 | compressione: > 2,4 = testo ripetitivo, scartato |
| qualità `voc` | 0–1 | parole fuori vocabolario; soglia 0,20 se `lp < −0,55` |
| qualità `rms` | 0–1 | energia del segnale; soglia 0,004 |
| ritardi | ms | tacche a 1 s, 2 s, 3 s; etichetta «peggiore» |

La media della frase è **più bassa** del picco della singola parola, perché mescola parole con emozioni diverse (e parole senza emozione non contano).

## 5. Barra superiore

| metrica | range | lettura |
|---|---|---|
| parziale | ms | primo testo durante la frase; obiettivo < 1.000 ms |
| finale | ms (media) | testo finale dopo la chiusura; obiettivo < 300 ms |
| rtf | 0–1 | tempo di calcolo / tempo di parlato; < 0,1 = oltre 10× real time |
| frasi | conteggio | frasi accettate |
| scarti | conteggio | frasi rifiutate dal filtro |

## 6. Pannello instradamento (OSC/MIDI)

Se per «barra a destra» si intende il pannello di instradamento, i range dei segnali sono questi (sono i range di **mappatura**, non i valori mostrati):

| segnale | range sorgente |
|---|---|
| `sentence.emotion.*` | 0–1 |
| `sentence.valence/arousal/dominance/concreteness/imageability/familiarity` | 1–9 |
| `sentence.known_ratio` | 0–1 |
| `word.salience` | 0–1 |
| `word.gap` | 0–0,6 |
| `word.emotion.*` | 0–1 |
| `word.valence…familiarity` | 1–9 |
| `word.zipf` | 0–8 |
| `word.hardness`, `word.sonority` | 0–1 |
| `word.delay_ms` | 0–15.000 |
| `word.p` | 0–1 |
| `engine.final_ms`, `final_ms_avg`, `partial_ms` | 0–2.000 |
| `engine.rtf` | 0–1 |
| `engine.utterances` | 0–500 |
| `engine.rejected` | 0–200 |

Ogni segnale viene poi rimappato su OSC (0–1) o MIDI (1–127) e tagliato agli estremi.

## 7. Il caso «triste»: cosa dicono i dati

| parola | emozioni principali (coseno, quota) | somma | distacco | emozioni ≥ 0,30 | ANEW | zipf |
|---|---|---|---|---|---|---|
| **triste** | attese 0,487 (15%) · tristezza 0,451 (14%) · disgusto 0,410 (13%) | 3,177 | **0,036** | 7/8 | assente | 4,74 |
| **tristezza** | tristezza 0,813 (19%) · gioia 0,642 (15%) · rabbia 0,573 (13%) | 4,381 | **0,171** | 8/8 | assente | 3,94 |
| **felice** | fiducia 0,406 (18%) · gioia 0,350 (15%) · tristezza 0,317 (14%) | 2,260 | 0,056 | 3/8 | valenza 8,2 | 5,32 |
| **felicità** | gioia 0,759 (19%) · tristezza 0,597 (15%) · fiducia 0,507 (13%) | 3,924 | 0,162 | 8/8 | assente | 4,36 |

Perché «triste» non è al massimo:

1. **Il coseno non è un’intensità.** 1,0 significherebbe “identico al centroide dell’emozione”; nel lessico il massimo osservato per la tristezza è 0,813 («tristezza»). Un valore di 0,45 è nella parte alta della distribuzione, non al massimo.
2. **«triste» è una parola ambigua.** La dominante è *attese* (0,487), la tristezza è seconda (0,451) con distacco 0,036: sette emozioni su otto superano 0,30. Non è “tristezza altissima”, è un profilo diffuso.
3. **La barra è normalizzata.** La barra della tristezza è al 93% della barra più alta (0,451 / 0,487), ma il valore assoluto resta 0,45. La barra piena rappresenta 0,45, non 1,0.
4. **La parola prototipica è il sostantivo.** «tristezza» ha 0,813 e distacco 0,171: lì il colore è pieno e il numero è alto.

## 8. La distribuzione reale dei punteggi ItEM

Su 29.999 lemmi, per ogni emozione:

| emozione | p50 | p90 | p99 | massimo |
|---|---|---|---|---|
| gioia | 0,272 | 0,385 | 0,493 | 0,827 |
| tristezza | 0,244 | 0,358 | 0,483 | 0,813 |
| rabbia | 0,247 | 0,385 | 0,526 | 0,748 |
| paura | 0,268 | 0,385 | 0,516 | 0,829 |
| fiducia | 0,233 | 0,382 | 0,547 | 0,782 |
| disgusto | 0,251 | 0,380 | 0,523 | 0,859 |
| sorpresa | 0,234 | 0,347 | 0,471 | 0,844 |
| attese | 0,251 | 0,373 | 0,500 | 0,852 |

Due conseguenze che contano per la decisione:

- **La scala è compressa in basso.** Metà delle parole sta sotto ~0,25; il 99° percentile è ~0,50; i massimi sono 0,75–0,86. Per questo 0,45 sembra “medio” ma è già nel 2% più alto.
- **Il percentile satura.** «triste» (0,451) è al **98° percentile** della tristezza; «tristezza» al 100°. Una scala percentile direbbe “98% triste”, che è più fuorviante del coseno grezzo, perché il lessico è pieno di parole non emotive.

Per confronto, le norme ANEW (1–9) e la frequenza zipf non hanno questo problema:

| norma | min | p50 | max | media |
|---|---|---|---|---|
| valenza | 1,10 | 5,60 | 8,90 | 5,28 |
| arousal | 1,50 | 5,30 | 8,17 | 5,29 |
| dominanza | 1,92 | 5,42 | 8,00 | 5,39 |
| concretezza | 2,40 | 6,05 | 9,00 | 6,21 |
| immaginabilità | 3,40 | 7,05 | 9,00 | 6,98 |
| familiarità | 2,80 | 6,70 | 8,85 | 6,63 |
| zipf (lemmi) | 1,19 | 2,35 | 7,26 | — |

## 9. Come migliorare la scala

### 9.1 Obiettivi

- **Confrontabilità**: lo stesso valore deve significare la stessa cosa su parole diverse.
- **Onestà**: una parola ambigua non deve sembrare “al massimo”.
- **Leggibilità**: chi guarda deve capire in due secondi se 0,45 è tanto o poco.
- **Nessun cambiamento al motore**: la modifica deve restare nella GUI, se possibile.

### 9.2 Le opzioni

| opzione | come funziona | «triste» → tristezza | «tristezza» → tristezza | pro | contro |
|---|---|---|---|---|---|
| **A. Coseno grezzo** | barra assoluta 0–1 con zone fisse | 0,451 (barra 45%) | 0,813 (81%) | semplice, onesto, nessun dato in più | 0,45 “sembra” basso |
| **B. Normalizzazione fissa** | `(score − 0,30) / (0,90 − 0,30)` → 0–100 | **25** | **86** | confrontabile, niente distribuzioni | la scala 0,30–0,90 è una convenzione |
| **C. Fasce calibrate** | p50/p90/p99/max → 0–100 | **69** | **100** | statisticamente ancorata al lessico | soglie diverse per emozione, più complessa |
| **D. Percentile** | rango nella distribuzione dell’emozione | **98** | **100** | “più del 98% delle parole” | satura: il lessico è pieno di non-emotive |
| **E. Quota di dominanza** | `score / somma(8 emozioni)` + distacco | 14% + 0,036 | 19% + 0,171 | mostra l’ambiguità | non è un’intensità |
| **F. Relativa al massimo** | `score / max(parola)` (attuale) | 93% | 100% | mostra il profilo della parola | la dominante è sempre 100%, fuorvia |

La tabella mostra il punto: la stessa tristezza di «triste» vale **0,45** (grezzo), **25** (fissa), **69** (calibrata), **98** (percentile), **14%** (quota) o **93%** (relativa, attuale). Sono tutte “corrette” rispetto a una definizione, ma dicono cose diverse.

### 9.3 Proposta

**Barre assolute (B) + valore grezzo (A) + ambiguità (E) + classi qualitative.**

In concreto, per ogni emozione:

1. barra **assoluta 0–100** con la normalizzazione fissa 0,30–0,90;
2. numero grezzo (coseno) accanto, sempre visibile;
3. una zona grigia 0–30% che rappresenta il rumore (sotto 0,30 = non emozione);
4. etichetta qualitativa: rumore / debole / moderata / chiara / forte / prototipica;
5. per la parola, **distacco** e **numero di emozioni ≥ 0,30** (es. «7/8»), così l’ambiguità è esplicita;
6. il chip nel testo continua a usare la salienza assoluta `(score − 0,30) / 0,40`, che è già coerente con B;
7. una **legenda** nel pannello con le zone e i range.

Per le altre scale:

- **ANEW**: restare su 1–9, con etichette (negativo/neutro/positivo; calmo/eccitato; astratto/concreto) e il punto neutro a 5. Non normalizzare: il giudizio Likert è già interpretabile.
- **zipf**: restare su 0–8, con la classe «raro» sotto 3,6.
- **frase**: mostrare la media con la stessa scala B, ma etichettarla «media»; il percentile non serve.

### 9.4 Impatto tecnico

- **A, B, E, F**: solo `app/static/app.js` e `style.css`. Il payload contiene già `emotions` (assoluto), `emotion.score` e `emotion.gap`; il numero di emozioni ≥ 0,30 si calcola in JS. Nessuna modifica al motore, nessuna nuova dipendenza.
- **C, D**: richiedono di precalcolare le soglie o la distribuzione per emozione. Si può fare in `Lexicon.load` (array ordinati, ~2 MB) e aggiungere `percentile`/`fascia` al payload, oppure salvare le quantili in un JSON accanto ai lessici. È un lavoro piccolo ma non nullo.
- **Test**: una funzione pura `intensity(score)` e `emotion_class(score)` con test su limiti e monotonia; nessun test hardware.

## 10. Decisioni da prendere in riunione

| domanda | opzione consigliata | alternativa |
|---|---|---|
| Barre assolute o relative? | **assolute (B)** | relative (F) solo come secondo indicatore |
| Mostrare il coseno grezzo? | **sì, sempre** | solo nel tooltip |
| Classi qualitative? | **sì** (5 classi) | solo numero |
| Distacco e «N/8»? | **sì** | solo distacco |
| Percentile? | **no come scala primaria**; eventualmente nel tooltip | sì, ma satura |
| ANEW: 1–9 o 0–100? | **1–9 con etichette** | 0–100 lineare |
| Legenda nel pannello? | **sì** | solo documentazione |
| Se serve un solo numero 0–100: B o C? | **B** (semplice e stabile) | C se serve calibrazione statistica |

## 11. Glossario

- **Coseno / similarità**: misura 0–1 di quanto due vettori puntano nella stessa direzione; qui, quanto una parola è vicina al centroide di un’emozione.
- **Centroide**: il vettore medio delle parole seme di un’emozione.
- **Distacco (gap)**: differenza tra l’emozione dominante e la seconda.
- **p50 / p90 / p99**: mediane e percentili della distribuzione dei punteggi.
- **Zipf**: scala logaritmica di frequenza; +1 ≈ dieci volte più frequente.
- **Likert 1–9**: giudizio umano su scala ordinale, con 5 come punto neutro.
- **RTF**: tempo di calcolo diviso tempo di parlato; < 0,1 significa oltre 10× real time.
- **dBFS**: livello digitale in decibel rispetto al fondo scala; −60 è silenzio, 0 è saturazione.

## 12. Allegato: valori di esempio

| parola | emozione top | coseno | distacco | N ≥ 0,30 | valenza | arousal | zipf | sillabe | durezza | morbidezza |
|---|---|---|---|---|---|---|---|---|---|---|
| triste | attese | 0,487 | 0,036 | 7/8 | — | — | 4,74 | 2 | 0,50 | 0,25 |
| tristezza | tristezza | 0,813 | 0,171 | 8/8 | — | — | 3,94 | 3 | 0,67 | 0,17 |
| felice | fiducia | 0,406 | 0,056 | 3/8 | 8,2 | 6,9 | 5,32 | 3 | 0,33 | 0,33 |
| felicità | gioia | 0,759 | 0,162 | 8/8 | — | — | 4,36 | 4 | 0,50 | 0,25 |
