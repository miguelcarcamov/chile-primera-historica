from pathlib import Path

from scraper.rsssf import parse

PAGE = """<pre>
First Division. Campeonato de Apertura.
Round 1
Colo Colo		3-0 Magallanes
Campeonato Oficial
Round 1
Lota Schwager		2-1 Magallanes
Universidad de Chile	3-2 Everton
  [Juan Perez 23, Pedro Soto 51pen]
Santiago Wanderers	2-2 Colo Colo
Prov. Osorno relegated, Santiago Morning promoted.
Second Division. Campeonato Oficial
Round 1
Linares		1-0 Santa Cruz
Author: Eduardo Espina (x at chile.com)
</pre>"""


def test_parse_skips_cup_and_second_division(tmp_path):
    p = tmp_path / "chile75.html"
    p.write_text(PAGE, encoding="latin-1")
    ms, author = parse(p, 1975)
    assert [(m["home"], m["hg"], m["ag"], m["away"]) for m in ms] == [
        ("Lota Schwager", 2, 1, "Magallanes"), ("Universidad de Chile", 3, 2, "Everton"),
        ("Santiago Wanderers", 2, 2, "Colo Colo")]
    assert author == "Eduardo Espina"
