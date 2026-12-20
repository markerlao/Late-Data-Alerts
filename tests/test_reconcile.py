import pytest

from feeds import reconcile
from feeds.reconcile import EcbRateSource, OpenErApiSource, RateReconciler

ECB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
 xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
  <Cube>
    <Cube time="2026-12-18">
      <Cube currency="USD" rate="1.0412"/>
      <Cube currency="JPY" rate="160.5"/>
    </Cube>
  </Cube>
</gesmes:Envelope>"""

ER_JSON = (
    '{"result": "success", "time_last_update_utc": "Fri, 18 Dec 2026 00:02:31 +0000", '
    '"rates": {"USD": 1.0398, "EUR": 1}}'
)


def test_parse_ecb():
    assert EcbRateSource().parse(ECB_XML) == ("2026-12-18", 1.0412)


def test_parse_ecb_without_usd_fails():
    with pytest.raises(ValueError):
        EcbRateSource().parse(ECB_XML.replace("USD", "CHF"))


def test_parse_er_api():
    assert OpenErApiSource().parse(ER_JSON) == ("2026-12-18", 1.0398)


def test_parse_er_api_bad_result_or_missing_usd():
    source = OpenErApiSource()
    with pytest.raises(ValueError):
        source.parse('{"result": "error"}')
    with pytest.raises(ValueError):
        source.parse(ER_JSON.replace('"USD"', '"GBP"'))


def test_gap_math_is_relative_to_primary():
    result = RateReconciler().compare(("2026-12-18", 1.0412), ("2026-12-18", 1.0398))
    assert result.gap_bps == 13.4
    assert not result.breached


def test_exactly_at_threshold_is_ok_and_above_breaches():
    reconciler = RateReconciler(threshold_bps=100)
    at_limit = reconciler.compare(("d", 1.0), ("d", 1.01))
    assert at_limit.gap_bps == 100.0
    assert not at_limit.breached
    assert reconciler.compare(("d", 1.0), ("d", 1.0101)).breached


def patch_sources(monkeypatch, secondary_rate):
    monkeypatch.setattr(EcbRateSource, "fetch", lambda self: ("2026-12-18", 1.0412))
    monkeypatch.setattr(OpenErApiSource, "fetch", lambda self: ("2026-12-18", secondary_rate))


def test_cli_ok_writes_row(monkeypatch, capsys, tmp_path):
    patch_sources(monkeypatch, 1.0398)
    out = tmp_path / "rec.csv"
    assert reconcile.main(["--out", str(out)]) == 0
    assert capsys.readouterr().out.startswith("ok ecb 2026-12-18 1.0412 vs er-api")
    reconcile.main(["--out", str(out)])
    lines = out.read_text().splitlines()
    # header once, then one row per run
    assert len(lines) == 3
    assert lines[0].startswith("checked_utc,")


def test_cli_breach_exits_2(monkeypatch, capsys):
    patch_sources(monkeypatch, 0.9)
    assert reconcile.main([]) == 2
    assert capsys.readouterr().out.startswith("BREACH")


def test_cli_fetch_failure_exits_1(monkeypatch, capsys):
    def boom(self):
        raise OSError("no network")

    monkeypatch.setattr(EcbRateSource, "fetch", boom)
    assert reconcile.main([]) == 1
    assert "no network" in capsys.readouterr().err
