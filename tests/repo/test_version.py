from check_version import versions


def test_one_version_everywhere():
    found = versions()
    # asterisk, trunksim, api, prov, web
    assert sum("docker-compose" in where for where in found) == 5
    assert len(set(found.values())) == 1, found
