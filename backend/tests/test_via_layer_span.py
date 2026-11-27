from app.pcb.layer_span import via_copper_layers


def test_through_via_expands_outer_layers_on_multilayer_board():
    layers = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    assert via_copper_layers(["F.Cu", "B.Cu"], layers) == set(layers)


def test_two_and_six_layer_through_vias():
    assert via_copper_layers(["F.Cu", "B.Cu"], ["F.Cu", "B.Cu"]) == {"F.Cu", "B.Cu"}
    layers = ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]
    assert via_copper_layers(["In1.Cu", "B.Cu"], layers) == set(layers[1:])


def test_blind_buried_and_microvia_ranges_are_inclusive():
    layers = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    assert via_copper_layers(["F.Cu", "In1.Cu"], layers) == {"F.Cu", "In1.Cu"}
    assert via_copper_layers(["In1.Cu", "In2.Cu"], layers) == {"In1.Cu", "In2.Cu"}
    assert via_copper_layers(["F.Cu"], layers) == {"F.Cu"}


def test_wildcard_and_invalid_span_are_safe():
    layers = ["F.Cu", "In1.Cu", "B.Cu"]
    assert via_copper_layers(["*.Cu"], layers) == set(layers)
    assert via_copper_layers(["NotACopperLayer", "B.Cu"], layers) == {"B.Cu"}
