import pytest

from drawingiq.packs import load_template
from drawingiq.pipeline.line_number import find_all, parse, size_to_inches

PACK = load_template("kaneka")


def test_basic_line_number():
    ln = parse('M99-3"-D9-III-C35-702004', PACK)
    assert ln is not None
    assert (ln.fluid, ln.size, ln.material, ln.temp_class) == ("M99", '3"', "D9", "III")
    assert (ln.insulation, ln.insulation_mm, ln.line_no) == ("C", 35, "702004")
    assert (ln.origin_series, ln.origin_sheet) == ("700", "02")
    assert ln.is_valid, ln.issues
    assert ln.canonical == 'M99-3"-D9-III-C35-702004'


def test_legend_example_with_ocr_style_temp_class():
    # The legend's own example prints the class as "111"; it must read as III.
    ln = parse('ACL-3"-D1-111-C35-101001', PACK)
    assert ln.temp_class == "III"
    assert ln.corrections == ["temp_class '111' -> 'III'"]
    assert ln.is_valid


def test_jacketed_line():
    ln = parse('M99/RW-2"/3"-J1-IV-C35-702008', PACK)
    assert (ln.fluid, ln.jacket_fluid, ln.size, ln.material) == ("M99", "RW", '2"/3"', "J1")
    assert ln.size_in == 2.0
    assert ln.is_valid, ln.issues


@pytest.mark.parametrize(
    "size,inches",
    [('3"', 3.0), ('1.1/2"', 1.5), ('1/2"', 0.5), ('4"x6"', 4.0), ('2"/3"', 2.0), ('0.75"', 0.75)],
)
def test_sizes(size, inches):
    assert size_to_inches(size) == inches


def test_fractional_size_line():
    ln = parse('A15-1.1/2"-D1-III-C25-301012', PACK)
    assert ln.size_in == 1.5 and ln.is_valid


def test_uninsulated_line():
    ln = parse('IA-1"-A1-III-610003', PACK)
    assert ln.insulation is None and ln.is_valid


def test_unknown_codes_are_reported_not_rejected():
    ln = parse('XYZ-2"-Z9-II-Q10-702001', PACK)
    assert ln is not None
    assert "fluid 'XYZ' not in legend" in ln.issues
    assert "material 'Z9' not in legend" in ln.issues
    assert "insulation 'Q' not in legend" in ln.issues


def test_invalid_temp_class():
    ln = parse('CW-2"-A1-IIII-702001', PACK)
    assert any("temp_class" in i for i in ln.issues)


def test_not_a_line_number():
    assert parse("PIC-1711") is None
    assert parse("KMS-PR-PID-700-02") is None


def test_find_all_in_free_text():
    text = 'feed M99-3"-D9-III-C35-702004 to T-1711; return CWR-2"-A1-III-H25-605012 end'
    found = [ln.canonical for ln in find_all(text, PACK)]
    assert found == ['M99-3"-D9-III-C35-702004', 'CWR-2"-A1-III-H25-605012']


@pytest.mark.parametrize(
    "raw,size,inches",
    [
        ('FW-2 1/2"-A1-III-702039', '2.1/2"', 2.5),
        ('FW-21/2"-A1-III-702039', '2.1/2"', 2.5),   # space too narrow to see
        ('FW-11/2"-A1-III-702037', '1.1/2"', 1.5),
        ('FW-1/2"-A1-III-702037', '1/2"', 0.5),
        ('M99/RW-2"/3"-J1-IV-C35-702008', '2"/3"', 2.0),
    ],
)
def test_mixed_number_sizes(raw, size, inches):
    ln = parse(raw, PACK)
    assert (ln.size, ln.size_in) == (size, inches)


def test_legend_codes_repair_lookalike_slips():
    ln = parse('M99-1"-09-IV-C30-702022', PACK)
    assert ln.material == "D9" and ln.is_valid
    assert ln.corrections == ["material '09' -> 'D9' (legend code)"]
    assert ln.canonical == 'M99-1"-D9-IV-C30-702022'


def test_no_repair_without_a_unique_legend_code():
    ln = parse('M99-1"-07-IV-C30-702022', PACK)
    assert ln.material == "07" and not ln.is_valid
