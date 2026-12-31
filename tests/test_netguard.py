import pytest

from app.netguard import UnsafeTarget, is_public_ip, normalize_domain


@pytest.mark.parametrize("raw", ["example.com", "HTTPS://www.Example.com/a?b=1", " example.com. "])
def test_the_same_company_always_gets_the_same_key(raw):
    assert normalize_domain(raw) == "example.com"


@pytest.mark.parametrize("raw", [
    "", "localhost", "http://127.0.0.1", "169.254.169.254", "http://[::1]/", "file:///etc/passwd",
    "example.com:5432", "not a website", "intranet",
])
def test_unsafe_addresses_are_refused(raw):
    with pytest.raises(UnsafeTarget):
        normalize_domain(raw)


def test_private_ranges_are_not_public():
    for ip in ("10.0.0.1", "192.168.1.1", "169.254.169.254", "::1", "fd00::1"):
        assert not is_public_ip(ip)
    assert not is_public_ip("[::1]") and not is_public_ip("[fd00::1]")
    assert is_public_ip("8.8.8.8") and is_public_ip("[2606:4700:4700::1111]")
