from app import normalize_name

def test_empty_input():
    assert normalize_name(None) == ""

def test_whitespace():
    assert normalize_name("  Kavin  ") == "Kavin"

def test_valid_input():
    assert normalize_name("CodeForge") == "CodeForge"
