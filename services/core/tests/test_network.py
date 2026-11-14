"""Step 11: line numbers carried through bends, tees, symbols and straight breaks on one sheet."""

from drawingiq.pipeline.network import assign_lines, build_network


def pipe(i, p, run=None, label=None):
    return {"id": i, "p": list(p), "run": i if run is None else run, "line_number": label,
            "labelled_here": label is not None}


def items(pipes, valves=(), fittings=()):
    return {"pipes": pipes, "valves": [dict(v) for v in valves], "fittings": list(fittings), "stats": {}}


def lines(it):
    return {p["id"]: (p["line_number"], p["line_source"]) for p in it["pipes"]}


def test_round_a_bend_and_down_into_a_branch():
    it = assign_lines(items([
        pipe(0, (0, 0, 100, 0), label="L-1"),          # labelled header
        pipe(1, (100, 0, 100, 50)),                    # bend: same line
        pipe(2, (50, 0, 50, 30)),                      # tee: an unlabelled branch takes the header's number
    ]))
    assert lines(it) == {0: ("L-1", "label"), 1: ("L-1", "bend"), 2: ("L-1", "tee")}


def test_a_labelled_branch_keeps_its_own_number():
    it = assign_lines(items([pipe(0, (0, 0, 100, 0), label="L-1"), pipe(1, (50, 0, 50, 30), label="L-2")]))
    assert lines(it)[1] == ("L-2", "label")


def test_a_branch_number_does_not_climb_into_the_header_and_reach_its_siblings():
    # a tank's top outline with two nozzles: only one nozzle is labelled
    it = assign_lines(items([
        pipe(0, (0, 0, 100, 0)),                        # outline / header, unlabelled
        pipe(1, (20, 0, 20, -30), label="N-1"),         # labelled nozzle
        pipe(2, (80, 0, 80, -30)),                      # its sibling
    ]))
    assert lines(it)[0] == (None, "none") and lines(it)[2] == (None, "none")


def test_two_labels_at_the_same_distance_give_none():
    it = assign_lines(items([
        pipe(0, (0, 0, 50, 0), label="A"), pipe(1, (50, 0, 50, 40)),      # A turns down...
        pipe(2, (50, 40, 100, 40), label="B"),                              # ... into B: pipe 1 is between
    ]))
    assert lines(it)[1] == (None, "ambiguous")


def test_closed_shapes_are_not_pipes():
    box = [pipe(0, (0, 0, 40, 0), label="L-1"), pipe(1, (40, 0, 40, 20)), pipe(2, (40, 20, 0, 20)),
           pipe(3, (0, 20, 0, 0))]
    assert build_network(box)["closed"] == {0, 1, 2, 3}
    it = assign_lines(items(box + [pipe(4, (20, 20, 20, 60))]))
    assert lines(it)[4] == (None, "none")


def test_straight_breaks_and_symbols_are_crossed():
    it = assign_lines(items(
        [pipe(0, (0, 0, 40, 0), label="L-1"), pipe(1, (46, 0, 90, 0)),        # a 6 pt break in the line
         pipe(2, (90, -3, 90, -40)),                                          # past an angle valve
         pipe(3, (200, 0, 240, 0))],                                          # far away: not this line
        valves=[{"rect": [88, -3, 93, 2], "pipes": []}]))
    assert lines(it)[1] == ("L-1", "bend") and lines(it)[2] == ("L-1", "bend") and lines(it)[3][0] is None
    assert it["valves"][0]["line_number"] == "L-1"


def test_valves_take_their_pipes_number_and_conflicts_give_none():
    it = assign_lines(items(
        [pipe(0, (0, 0, 40, 0), label="L-1"), pipe(1, (50, 0, 90, 0), label="L-2")],
        valves=[{"rect": [40, -3, 50, 3], "pipes": [{"line": 0, "run": 0}, {"line": 1, "run": 1}]},
                {"rect": [10, -3, 16, 3], "pipes": [{"line": 0, "run": 0}]}]))
    assert [(v["line_number"], v["line_source"]) for v in it["valves"]] == [(None, "conflict"), ("L-1", "label")]


def test_running_twice_gives_the_same_result():
    it = assign_lines(items([pipe(0, (0, 0, 100, 0), label="L-1"), pipe(1, (100, 0, 100, 50))]))
    first = lines(it)
    assert lines(assign_lines(it)) == first
