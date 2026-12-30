from webcall import ROOM_TTL_SECONDS, ROOMS, create_web_call


def test_create_web_call_returns_two_distinct_https_links():
    ROOMS.clear()
    owner_url, guest_url = create_web_call(12345, "https://example.onrender.com/")
    assert owner_url.startswith("https://example.onrender.com/call/")
    assert "role=owner" in owner_url
    assert guest_url.startswith("https://example.onrender.com/call/")
    assert "role=guest" in guest_url
    assert owner_url != guest_url


def test_create_web_call_rejects_non_https_public_url():
    try:
        create_web_call(12345, "http://example.com")
    except ValueError as exc:
        assert "HTTPS" in str(exc)
    else:
        raise AssertionError("Expected HTTPS validation failure")


def test_create_web_call_limits_active_rooms_per_owner():
    ROOMS.clear()
    for _ in range(3):
        create_web_call(777, "https://example.com")
    try:
        create_web_call(777, "https://example.com")
    except ValueError as exc:
        assert "ثلاث غرف" in str(exc)
    else:
        raise AssertionError("Expected active-room limit")


def test_room_ttl_is_fifteen_minutes():
    assert ROOM_TTL_SECONDS == 15 * 60
