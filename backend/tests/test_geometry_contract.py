"""Regression test for the geometry API-to-frontend data contract."""
from types import SimpleNamespace
from app.pcb.rule_resolution import resolve_decoupling_pairs as _resolve_decoupling_pairs


def test_resolve_decoupling_pairs_excludes_non_power_caps():
    """Only 2-pad capacitors bridging a power net and ground net are resolved."""
    board = SimpleNamespace(
        footprints=[
            SimpleNamespace(
                ref="U1",
                pads=[
                    SimpleNamespace(id="1", x=10.0, y=10.0, net_name="+3V3", net_id=3),
                    SimpleNamespace(id="2", x=10.0, y=12.0, net_name="GND", net_id=1),
                    SimpleNamespace(id="3", x=12.0, y=10.0, net_name="NRST", net_id=4),
                ],
            ),
            SimpleNamespace(
                ref="C1",
                pads=[
                    SimpleNamespace(id="1", x=11.0, y=10.0, net_name="+3V3", net_id=3),
                    SimpleNamespace(id="2", x=11.0, y=11.0, net_name="GND", net_id=1),
                ],
            ),
            SimpleNamespace(
                ref="C2",
                pads=[
                    SimpleNamespace(id="1", x=13.0, y=10.0, net_name="NRST", net_id=4),
                    SimpleNamespace(id="2", x=13.0, y=11.0, net_name="GND", net_id=1),
                ],
            ),
        ]
    )
    pairs = _resolve_decoupling_pairs(board)
    assert len(pairs) == 1
    dp = pairs[0]
    assert dp["cap_ref"] == "C1"
    assert dp["ic_ref"] == "U1"
    assert dp["ic_pad_id"] == "1"
    assert dp["power_net"] == "+3V3"
    assert dp["source"] == "inferred"
