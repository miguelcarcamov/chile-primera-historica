"""Spanish Wikipedia parser, page->tournament mapping and referee identity."""
from collections import Counter

from scraper import es
from scraper.referees import build

SHEET = """== Fecha 1 ==
{{Partido
|fecha         = {{fecha|4|2|2022}}, 20:00
|local         = [[Club Deportivo O'Higgins|O'Higgins]] [[Archivo:Flag blue HEX-99CBFF.svg|18px]]
|resultado     = 3:1''' (3:0)
|visita        = [[File:Flag maroon HEX-7B1018.svg|18px]] [[Club de Deportes La Serena|Deportes La Serena]]
|goleslocal    = [[Facundo Barceló|Barceló]] {{gol|4}} <br> [[Pedro Pablo Hernández|Hernández]] {{gol|28|pen.}}, {{gol|90+2}}
|golesvisita   = [[Juan Pérez|Pérez]] {{gol|60|a.g.}}
|estadio       = [[Estadio El Teniente|El Teniente]]
|asistencia    = 4.270
|refe          = Nicolás Millas<ref name=a>{{Cita web|url=x}}</ref>
}}
"""

TABLE = """{|class="wikitable"
!colspan=6|Fecha 3
|-
!Local!!Resultado!!Visita!!Estadio!!Fecha!!Hora
|-
|Magallanes||0-1||bgcolor=#def|'''O'Higgins||Luis Navarro||20 de enero||18:00
|}"""


def test_match_sheet():
    [m] = es.parse_es_page("Primera División de Chile 2022", SHEET)
    assert (m.home_label, m.away_label, m.home_goals, m.away_goals, m.ht_home, m.ht_away) == \
        ("O'Higgins", "Deportes La Serena", 3, 1, 3, 0)
    assert (m.date, m.stadium, m.referee, m.attendance, m.round) == ("2022-02-04", "El Teniente", "Nicolás Millas", 4270, "1")
    assert [(g.side, g.player, g.minute, g.penalty, g.own_goal) for g in m.goals] == [
        ("home", "Barceló", "4", False, False), ("home", "Hernández", "28", True, False),
        ("home", "Hernández", "90+2", False, False), ("away", "Pérez", "60", False, True)]


def test_fixture_table():
    [m] = es.parse_es_page("Primera División de Chile 2023", TABLE)
    assert (m.home_label, m.away_label, m.home_goals, m.away_goals, m.round) == ("Magallanes", "O'Higgins", 0, 1, "3")


def test_targets():
    assert es.target("Torneo Apertura 2007 (Chile)") == ("2007", 2007, "Apertura")
    assert es.target("Torneo Apertura 2014 (Chile)") == ("2014-15", 2014, "Apertura")
    assert es.target("Anexo:Torneo Clausura 2014 (Chile) - Detalle de resultados") == ("2013-14", 2013, "Clausura")
    assert es.target("Torneo de Transición 2013 (Chile)") == ("2013", 2013, "Transición")
    assert es.target("Liga de Primera 2025") == ("2025", 2025, "Campeonato")


def test_referee_identity():
    rid, table = build(Counter({"Eduardo Gamboa": 450, "E. Gamboa": 6, "Julio Bascuñán": 300, "Julio Bascuñan": 4,
                                "Juan Lara": 70, "Juan Ignacio Lara": 30, "Jaime Toro": 17, "Jorge Toro": 1,
                                "J. Toro": 1, "13.918": 1}))
    assert rid["E. Gamboa"] == rid["Eduardo Gamboa"] == "eduardo-gamboa"
    assert rid["Julio Bascuñan"] == rid["Julio Bascuñán"]
    assert rid["Juan Ignacio Lara"] == rid["Juan Lara"]
    assert len({rid["Jaime Toro"], rid["Jorge Toro"], rid["J. Toro"]}) == 3      # ambiguous: kept apart
    assert "13.918" not in rid
