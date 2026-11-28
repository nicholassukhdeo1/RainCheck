"""RC-24a dependency pin contracts (criteria 48-50)."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_rc24a_c48_exact_pydantic_pins_are_in_production_requirements():
    lines = (ROOT / "requirements.txt").read_text().splitlines()
    expected = [
        "annotated-types==0.8.0", "pydantic==2.14.3",
        "pydantic_core==2.50.4", "typing-inspection==0.4.5",
    ]
    assert [line for line in lines if line in expected] == expected
    assert [line for line in lines if line.startswith((
        "annotated-types", "pydantic==", "pydantic_core", "typing-inspection"
    ))] == expected
    active_names = [line.split("==", 1)[0].lower().replace("_", "-") for line in lines]
    assert active_names == sorted(active_names)
    cli = (ROOT / "requirements-cli.txt").read_text()
    for package in ("annotated-types", "pydantic", "pydantic_core", "typing-inspection"):
        assert not any(line.split("==", 1)[0] == package for line in cli.splitlines())
    for filename in ("requirements.txt", "requirements-cli.txt", "requirements-dev.txt"):
        for raw_line in (ROOT / filename).read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith("-r "):
                continue
            assert "==" in line, f"{filename} has unpinned requirement: {line}"


def test_rc24a_c49_test_environment_uses_pinned_pydantic_version():
    import pydantic

    assert pydantic.VERSION == "2.14.3"
