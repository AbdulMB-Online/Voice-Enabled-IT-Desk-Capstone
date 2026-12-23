import pytest

from deskagent.policy.sections import section_hash, split_sections

TEXT = (
    "# Title\nPolicy ID: DESK-T-2026.\nEffective 2026-07-01.\n\n"
    "## 1. First\nOne.\n\n## 2. Second\nTwo.\nMore two.\n"
)


def test_split_sections_header_is_section_zero() -> None:
    assert split_sections(TEXT)["0"] == "# Title\nPolicy ID: DESK-T-2026.\nEffective 2026-07-01."


def test_split_sections_keys_follow_the_heading_numbers() -> None:
    assert list(split_sections(TEXT)) == ["0", "1", "2"]


def test_split_sections_section_runs_to_the_next_heading() -> None:
    assert split_sections(TEXT)["2"] == "## 2. Second\nTwo.\nMore two."


def test_split_sections_heading_text_is_kept_in_the_section() -> None:
    assert split_sections(TEXT)["1"] == "## 1. First\nOne."


def test_split_sections_text_without_headings_is_only_a_header() -> None:
    assert list(split_sections("# Only a title\nPolicy ID: X.")) == ["0"]


def test_split_sections_repeated_number_is_refused() -> None:
    with pytest.raises(ValueError, match="twice"):
        split_sections("# T\n\n## 1. A\na\n\n## 1. B\nb\n")


def test_section_hash_is_a_sha256_hex_digest() -> None:
    assert len(section_hash("## 1. A\nbody")) == 64


def test_section_hash_ignores_windows_line_endings() -> None:
    assert section_hash("## 1. A\r\nbody\r\n") == section_hash("## 1. A\nbody\n")


def test_section_hash_ignores_trailing_whitespace() -> None:
    assert section_hash("## 1. A  \nbody \n\n") == section_hash("## 1. A\nbody")


@pytest.mark.parametrize("changed", ["## 1. A\nbodY", "## 1. A\nbody.", "## 1. A\n body"])
def test_section_hash_changes_when_the_words_change(changed: str) -> None:
    assert section_hash(changed) != section_hash("## 1. A\nbody")
