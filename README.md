# Primera División de Chile: datos abiertos desde 1933

Base de datos abierta, reproducible y verificada de **todos los partidos y tablas de la
Primera División de Chile desde 1933**, con un sitio en GitHub Pages para filtrar,
calcular estadísticas y consultar con SQL en el navegador.

No existía nada abierto y completo: los repositorios grandes (openfootball, footballcsv,
engsoccerdata) no incluyen Chile, y los datasets disponibles parten en 2008 o 2014.

- **Sitio:** `https://<usuario>.github.io/chile-primera-historica/`
- **Datos:** [`data/`](data/): CSV normalizados, `primera.sqlite` y `datapackage.json` con el esquema
- **Licencias:** datos CC BY-SA 4.0 (derivados de Wikipedia) · código MIT

## Qué contiene

~23.000 partidos y ~2.500 filas de tablas de posiciones, 1933–2026. Desde 1992 (y en 1933–34),
fecha, estadio, **árbitro**, público y **goles con minuto, penal y autogol** para unos 7.000 partidos.

Esquema **v2** (3FN, claves foráneas, `CHECK`, `UNIQUE` y *triggers* verificados en cada build):

```
seasons ─< tournaments ─< stages ─< matches >─ clubs ─< club_names / club_eras
                              │        │  ├─ stadiums
                              │        │  ├─ referees ─< referee_names
                              │        │  └─< goals >─ players
                              └─< standing_tables ─< standings
sources (revisión exacta de cada página)        discrepancies · crosschecks
```

| Tabla | Una fila es |
|---|---|
| `matches` | un partido: local, visita, marcador, jornada, entretiempo, alargue/penales, **`match_date` (ISO 8601)**, `date_text` (texto original si no era ISO), `stadium_id`, `referee_id`, **`attendance`** (0 = a puertas cerradas), fuente y resultado del contraste |
| `goals` | un gol: club, jugador, minuto, penal, autogol |
| `standing_tables` | una tabla de posiciones (clase, fuente) y su validación contra la suma de los partidos |
| `standings` | un club en una tabla de posiciones, tal como la publica la fuente |
| `stages` / `tournaments` / `seasons` | la fase, el torneo (Campeonato, Apertura, Clausura, ...) y la temporada |
| `clubs` / `club_names` / `club_eras` | un club (`club_id` estable), cada nombre con su período |
| `stadiums` | un estadio canónico (`config/stadiums.yaml` unifica variantes) con su ciudad |
| `referees` / `referee_names` | un árbitro y cada variante de escritura (una por fila) |
| `players` | un jugador (por artículo de Wikipedia) |
| `crosschecks` / `discrepancies` | el contraste English vs Spanish Wikipedia, por torneo y partido a partido |
| `sources` | una revisión exacta de una página de Wikipedia |

### Qué cambió de v1 a v2 (`PRAGMA user_version = 2`, `datapackage` 2.0.0)

- **Fechas**: `date` pasa a `match_date` en ISO; lo que no era ISO se convirtió (`12 April 1984`, `1 de abril de 1976`),
  o se infirmó el año con la temporada cuando solo traía día y mes. Lo que no es una fecha (`Dom`, `Cancelado`) queda solo en `date_text`.
- **Público**: `attendance` es entero (0 = sin público, 2020–21); cifras que estaban en el campo árbitro se movieron.
- **1FN/2FN/3FN**: `referees.variants` → `referee_names`; `table_kind`/`source_id` salen de `standings` hacia `standing_tables`
  (que absorbe `validation`); estadio y ciudad salen de `matches` hacia `stadiums`; las columnas derivadas
  (`n_seasons`, `n_matches`, …) ya no se guardan: son las vistas `v_clubs`, `v_seasons`, `v_referees`, `v_players`.
- **`match_id` estable**: hash de la etapa y los equipos, ya no depende del orden de construcción. El id viejo queda en `legacy_match_id`.
- `stages.ord` → `position`; `crosscheck` → `crosschecks`; `goals.player` → `goals.player_name`.
- **Integridad**: `NOT NULL`, `CHECK` (goles ≥ 0, local ≠ visita, booleanos, fecha ISO, público 0–250 000), `UNIQUE`, claves compuestas y
  *triggers*: un gol solo puede ser de un club del partido, la fecha debe caer en la temporada, el `match_id` no cambia.
- **Índices** en las claves foráneas más consultadas (parciales cuando la columna es mayormente nula) y `ANALYZE` al construir.

`primera.sqlite` trae las mismas tablas y vistas listas para usar: `v_matches`, `v_standings`, `v_seasons`,
`v_clubs`, `v_referees` y `v_players` (con nombres, temporada, torneo y totales). El diccionario de columnas está en
[`data/datapackage.json`](data/datapackage.json) ([Frictionless Data](https://specs.frictionlessdata.io/)).

## Cómo se garantiza la calidad

1. **Revisiones fijadas.** `raw/manifest.json` y `raw/es/manifest.json` guardan el `revid` de cada
   página. Cualquiera puede reconstruir exactamente los mismos datos con `python -m scraper.fetch --pin`.
2. **Validación contra la tabla oficial.** Para cada tabla de posiciones se suman los partidos de la
   misma fase (o de todo el torneo, si la tabla incluye interzonales) y se comparan G/E/P/GF/GC club
   por club. Estados: `ok` (cuadra exacto), `goals_only` (G/E/P cuadran, los goles no),
   `mismatch`, `no_matches`.
3. **Dos fuentes.** Cada partido de fase regular se contrasta con la Wikipedia en español (fichas de
   partido y tablas por fecha):
   - si coinciden, el partido gana fecha, estadio, árbitro, público y goles;
   - si difieren, **la tabla oficial arbitra**: se prueba cuál de los dos marcadores la reproduce y se
     publica ese. La diferencia queda en `discrepancies` (`table_supports`, `published`);
   - si falta en una y está en la otra, se agrega solo cuando el torneo está incompleto, y luego se
     valida contra la tabla como cualquier otro partido (así se recuperaron 2007 y 2015–16 completos:
     sus 210 y 120 partidos reproducen las tablas publicadas).
4. **Tercera fuente, solo para verificar: RSSSF.** Las páginas por temporada de la
   [RSSSF](https://www.rsssf.org/tablesc/chilehist.html) (Eduardo Espina, Juan Pablo Andrés y otros
   autores) se comparan partido a partido con la base (`python -m scraper.rsssf`). ~18.000 partidos
   coinciden exactamente. Como sus páginas son "todos los derechos reservados" (se permite copiar con
   crédito), **no se incorporan a la base**: solo se publica el contraste (`crosscheck_rsssf*.csv`,
   con crédito al autor de cada página) y su "voto" en cada discrepancia en/es
   (`discrepancies_rsssf_vote.csv`). En todos los casos en que la tabla oficial decidió una
   discrepancia y la RSSSF tiene el partido, la RSSSF coincide con esa decisión.
   **Orden de confianza:** [CFDB](https://www.cfdb.cl) > RSSSF > es.wikipedia > en.wikipedia. La tabla
   oficial desempata entre las dos Wikipedias cuando ni CFDB ni RSSSF tienen el partido, y sirve de
   control: un marcador de RSSSF que rompe una tabla que hoy cuadra exacto (y que CFDB no respalda) no se
   aplica. Las discrepancias se contrastan a mano con CFDB (consultas puntuales, sin extraer su base) y
   RSSSF, y cada veredicto queda en `config/external_checks.yaml` con su evidencia. Cuando la base está
   mal y ninguna Wikipedia trae el dato correcto, se corrige ese partido puntual (columna
   `matches.correction` con fuente y evidencia).
5. **Partidos adjudicados.** Cuando en trae un 3-0 oficial, es el marcador jugado y la tabla confirma el
   3-0, el partido queda con `awarded = 1`, el oficial en `home_goals/away_goals` y el jugado en
   `played_home/played_away` (confirmado en prensa, p. ej. Everton–La Calera 2026, Colo-Colo–Cobresal 2011).
   Para análisis de arbitraje usa el marcador jugado.
6. **Identidad de clubes por artículo, no por texto.** Cada nombre se resuelve al artículo de Wikipedia
   al que enlaza (siguiendo redirecciones y enlaces entre idiomas), así "Magallanes", "C.D. Magallanes"
   y "Deportes Magallanes" son el mismo `club_id`. Las decisiones manuales van en
   [`config/teams.yaml`](config/teams.yaml).
7. **Árbitros unificados** de forma conservadora (tildes, iniciales, segundos nombres, erratas); los
   casos ambiguos (J. Toro) quedan separados. Ver `scraper/referees.py`.
8. **Tests** sobre wikitext real y sintético de cada formato (`tests/`).

## Limitaciones conocidas (léelas antes de sacar conclusiones)

- **Antes de 1992 hay una sola fuente** (salvo 1933–34): sin árbitros ni goles, y sin contraste
  partido a partido. En esas décadas, 36 tablas no cuadran con sus partidos y 13 solo difieren en goles (`standing_tables`):
  pueden ser errores de Wikipedia, partidos adjudicados o resultados que faltan. Los detalles están
  en `standing_tables.validation_detail`.
- **Árbitros y goles**: casi completos en 1992–94, 1997, 2005 y 2007–2026; fuera de eso, escasos.
  **Tarjetas** no hay de forma sistemática: cualquier análisis de arbitraje debe usar penales y
  resultados, no expulsiones.
- **Localía.** En las temporadas a una rueda Wikipedia en inglés no dice quién fue local; cuando la
  ficha en español lo dice, se corrige. Si no, `venue_known = 0`. Además, muchos clubes de Santiago
  compartían estadio, así que la "localía" de esas décadas es nominal.
- **Partidos adjudicados.** Se registran con el marcador que publica la fuente; si tiene nota al pie,
  `has_note = 1`. Revisa la fuente antes de usarlos.
- **Fusiones históricas** (p. ej. Green Cross de Santiago y Green Cross-Temuco) siguen los artículos de
  Wikipedia; si tu análisis las necesita distintas o unidas, usa `merge` en `config/teams.yaml`.
- Wikipedia tiene errores. La validación detecta los que rompen la tabla, no los que la dejan cuadrar.

## Uso

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m scraper.fetch          # baja en + es (o --pin para las revisiones fijadas)
.venv/bin/python -m scraper.build          # genera data/ (CSV, SQLite, datapackage) y la validación
.venv/bin/python -m scraper.rsssf          # contraste con RSSSF (baja sus páginas a raw/rsssf/, no versionado)
.venv/bin/python -m pytest -q tests
# sitio local:
mkdir -p _site/data && cp -r site/* _site/ && cp data/* _site/data/ && python -m http.server -d _site
```

```python
import sqlite3, pandas as pd
con = sqlite3.connect("data/primera.sqlite")
pd.read_sql("""SELECT year, home, home_goals, away_goals, away, referee
               FROM v_matches
               WHERE 'colo-colo' IN (home_club_id, away_club_id)
                 AND 'club-universidad-de-chile' IN (home_club_id, away_club_id)
               ORDER BY year""", con)
```

## Puesta en marcha en GitHub

1. Sube el repo y en **Settings → Pages** elige *Source: GitHub Actions*.
2. En **Actions**, ejecuta *Actualizar datos desde Wikipedia*: baja las páginas, genera los datos,
   corre los tests y hace commit de `raw/` y `data/`. Al terminar se publica el sitio.
3. Después se actualiza solo una vez al mes.

## Cómo corregir un dato

El dato vive en Wikipedia: **corrígelo allá** (con fuente) y la próxima actualización lo trae, con su
revisión registrada. `discrepancies.csv` y `standing_tables.csv` son una buena lista de pendientes. Si el
problema es de interpretación (un club mal unido, una sección mal clasificada), abre un issue o un PR
sobre `config/teams.yaml` o el parser.

## Hoja de ruta

- Página de análisis: ventaja de local, penales y arbitraje por club y época, con intervalos de
  confianza (los datos de árbitros y penales ya están).
- Resolver con prensa (o CFDB, consulta puntual) las discrepancias que ni la tabla ni la RSSSF deciden.
- Primera B y Copa Chile con el mismo esquema. Rating Elo histórico.

## Citar

Si usas estos datos, cita el repositorio y "Contribuyentes de Wikipedia" (CC BY-SA 4.0).


## Copa Chile, jugadores y árbitros

- **Copa Chile** (48 páginas de English Wikipedia, 1958–2026) entra en `matches` con `phase = 'cup'`; el torneo es el nombre de la copa (Copa Chile, Copa Polla Gol, Copa Digeder…). Sin tabla de posiciones, así que no hay validación contra tabla. Algunas ediciones antiguas no traen cuadro de resultados y quedan fuera.
- **`players`**: la identidad de un goleador es el artículo de Wikipedia al que enlaza la ficha del partido (`goals.player_id`). Si la ficha no enlaza al jugador, el gol queda sin identidad. Los homónimos se distinguen por el título completo del artículo; un mismo jugador con título distinto en en/es podría aparecer duplicado.
- El sitio suma las pestañas **Copa Chile**, **Jugadores** y **Árbitros** (con la prueba de «¿favorece a un equipo?», que corrige por comparaciones múltiples).
- `data/crosscheck_referees_cup.csv`: contraste del árbitro de cada partido de Copa Chile entre en y es (anexos con fichas de partido, `python -m scraper.fetch --es-cups` y `python -m scraper.cup_referees`). Solo mide acuerdo; no cambia la base.
