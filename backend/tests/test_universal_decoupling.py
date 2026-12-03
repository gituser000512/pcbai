"""Multi-board and synthetic tests for the Universal Decoupling Intelligence Engine."""
from pathlib import Path
from types import SimpleNamespace

from app.pcb.parser import PCBParser
from app.pcb.rule_resolution import resolve_decoupling_pairs
from app.rules.manager import EngineeringRule, RuleManager


def test_bulk_vs_local_vs_rf_capacitors():
    board = SimpleNamespace(
        footprints=[
            SimpleNamespace(
                ref="U1",
                pads=[
                    SimpleNamespace(id="1", x=10.0, y=10.0, net_name="+3V3", net_id=3),
                    SimpleNamespace(id="2", x=10.0, y=12.0, net_name="GND", net_id=1),
                    SimpleNamespace(id="3", x=12.0, y=10.0, net_name="XTAL_IN", net_id=4),
                ],
            ),
            SimpleNamespace(
                ref="C1",
                value="100nF",
                pads=[
                    SimpleNamespace(id="1", x=11.0, y=10.0, net_name="+3V3", net_id=3),
                    SimpleNamespace(id="2", x=11.0, y=11.0, net_name="GND", net_id=1),
                ],
            ),
            SimpleNamespace(
                ref="C2",
                value="10uF",
                pads=[
                    SimpleNamespace(id="1", x=13.0, y=10.0, net_name="+3V3", net_id=3),
                    SimpleNamespace(id="2", x=13.0, y=11.0, net_name="GND", net_id=1),
                ],
            ),
            SimpleNamespace(
                ref="C3",
                value="22pF",
                pads=[
                    SimpleNamespace(id="1", x=12.5, y=10.0, net_name="+3V3", net_id=3),
                    SimpleNamespace(id="2", x=12.5, y=11.0, net_name="GND", net_id=1),
                ],
            ),
        ]
    )
    pairs = resolve_decoupling_pairs(board)
    by_cap = {p["cap_ref"]: p for p in pairs}
    assert "C1" in by_cap and by_cap["C1"]["classification"] == "local_decoupling"
    assert "C2" in by_cap and by_cap["C2"]["classification"] == "bulk_decoupling"
    assert "C3" not in by_cap  # 22pF RF/crystal cap excluded


def test_multiple_ics_sharing_one_supply_and_nonstandard_net():
    setup_cfg = SimpleNamespace(net_types={"RAIL_CORE_A": "power"})
    board = SimpleNamespace(
        footprints=[
            SimpleNamespace(
                ref="U1",
                pads=[
                    SimpleNamespace(id="1", x=0.0, y=0.0, net_name="RAIL_CORE_A", net_id=2),
                    SimpleNamespace(id="2", x=0.0, y=1.0, net_name="GND", net_id=1),
                    SimpleNamespace(id="3", x=1.0, y=0.0, net_name="SIG1", net_id=3),
                ],
            ),
            SimpleNamespace(
                ref="U2",
                pads=[
                    SimpleNamespace(id="1", x=20.0, y=0.0, net_name="RAIL_CORE_A", net_id=2),
                    SimpleNamespace(id="2", x=20.0, y=1.0, net_name="GND", net_id=1),
                    SimpleNamespace(id="3", x=21.0, y=0.0, net_name="SIG2", net_id=4),
                ],
            ),
            SimpleNamespace(
                ref="C10",
                value="100n",
                pads=[
                    SimpleNamespace(id="1", x=1.5, y=0.0, net_name="RAIL_CORE_A", net_id=2),
                    SimpleNamespace(id="2", x=1.5, y=1.0, net_name="GND", net_id=1),
                ],
            ),
            SimpleNamespace(
                ref="C20",
                value="100n",
                pads=[
                    SimpleNamespace(id="1", x=18.5, y=0.0, net_name="RAIL_CORE_A", net_id=2),
                    SimpleNamespace(id="2", x=18.5, y=1.0, net_name="GND", net_id=1),
                ],
            ),
        ]
    )
    pairs = resolve_decoupling_pairs(board, setup_cfg=setup_cfg)
    by_cap = {p["cap_ref"]: p for p in pairs}
    assert by_cap["C10"]["ic_ref"] == "U1"
    assert by_cap["C20"]["ic_ref"] == "U2"


def test_board_without_decoupling_capacitors_returns_empty():
    board = SimpleNamespace(
        footprints=[
            SimpleNamespace(
                ref="R1",
                value="10k",
                pads=[
                    SimpleNamespace(id="1", x=0.0, y=0.0, net_name="+3V3", net_id=2),
                    SimpleNamespace(id="2", x=1.0, y=0.0, net_name="GND", net_id=1),
                ],
            )
        ]
    )
    assert resolve_decoupling_pairs(board) == []


def test_real_boards_strf_and_stm32():
    strf = Path("data/validation_dataset/STRF_v6_compat_project/STRF_v6_compat.kicad_pcb")
    if strf.is_file():
        b = PCBParser.from_file(str(strf))
        pairs = resolve_decoupling_pairs(b)
        assert len(pairs) > 0
        for p in pairs:
            assert p["cap_pad_id"] != ""
            assert p["ic_pad_id"] != ""
            assert p["cap_pos"]["x"] != 0.0 or p["cap_pos"]["y"] != 0.0
            assert p["ic_pos"]["x"] != 0.0 or p["ic_pos"]["y"] != 0.0
            assert p["distance_mm"] > 0.0
            assert "classification" in p and "confidence" in p and "evidence" in p

    stm32 = Path("data/validation_dataset/STM32F103_CAN/unrouted/STM32_CAN_USB_unrouted.kicad_pcb")
    if stm32.is_file():
        b = PCBParser.from_file(str(stm32))
        pairs = resolve_decoupling_pairs(b)
        assert isinstance(pairs, list)
