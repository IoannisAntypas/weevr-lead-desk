from lead_desk.auth import authenticate, hash_password, session_is_expired, verify_password


def test_password_check():
    stored = hash_password("correct horse battery")
    assert verify_password("correct horse battery", stored)
    assert not verify_password("wrong horse battery", stored)
    assert not verify_password("", stored)
    assert not verify_password("correct horse battery", "not-a-hash")
    assert not verify_password("correct horse battery", "")

    users = [
        {
            "email": "yiannis@weevr.example",
            "name": "Yiannis Antypas",
            "password_hash": stored,
            "role": "admin",
        }
    ]
    found = authenticate("Yiannis@weevr.example", "correct horse battery", users)
    assert found is not None
    assert found["name"] == "Yiannis Antypas"
    assert found["role"] == "admin"
    assert authenticate("yiannis@weevr.example", "nope", users) is None
    assert authenticate("other@weevr.example", "correct horse battery", users) is None
    assert authenticate("", "correct horse battery", users) is None


def test_session_timeout():
    assert session_is_expired(0, 120 * 60, 120) is False
    assert session_is_expired(0, 120 * 60 + 1, 120) is True
    assert session_is_expired(0, 10_000, 0) is False
