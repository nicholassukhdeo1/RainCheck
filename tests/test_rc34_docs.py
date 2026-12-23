"""RC-34a: the privacy rule's step in the first-time AWS upload (docs/specs/RC-34-website.md, "Privacy")."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_rc34_privacy_the_first_time_aws_upload_empties_the_website_listings_of_the_copy_first():
    text = (ROOT / "docs" / "aws-operations.md").read_text(encoding="utf-8")
    section = text.split("### Production preflight and initial upload", 1)[1].split("\n### ", 1)[0]
    emptying = section.find("DELETE FROM website_listings")
    upload = section.find("s3api put-object")
    assert emptying != -1, "the upload steps do not empty website_listings"
    assert emptying < section.find("VACUUM;") < upload  # without VACUUM the deleted IDs stay in the file
    assert '--body "$UPLOAD_PATH"' in section and '--body "$BACKUP_PATH"' not in section
