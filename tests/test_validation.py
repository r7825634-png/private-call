from phantom import parse_international_number, flag_for_region


def test_detects_yemen_from_country_code():
    number, region, country = parse_international_number("+967712345678")
    assert number == "+967712345678"
    assert region == "YE"
    assert country == "اليمن"


def test_detects_saudi_arabia_from_country_code():
    number, region, country = parse_international_number("+966506265310")
    assert number == "+966506265310"
    assert region == "SA"
    assert country == "المملكة العربية السعودية"


def test_normalizes_arabic_indic_digits_and_hidden_direction_marks():
    number, region, _ = parse_international_number("\u200f+٩٦٦٥٠٦٢٦٥٣١٠")
    assert number == "+966506265310"
    assert region == "SA"


def test_rejects_missing_plus():
    try:
        parse_international_number("967712345678")
    except ValueError:
        pass
    else:
        raise AssertionError("Expected invalid international format")


def test_rejects_invalid_number():
    try:
        parse_international_number("+123")
    except ValueError:
        pass
    else:
        raise AssertionError("Expected invalid number")


def test_country_flag():
    assert flag_for_region("YE") == "🇾🇪"
