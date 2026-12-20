"""Tests for the static sample diagnostic in site/diagnostic-sample/index.html."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PAGE_PATH = REPO_ROOT / "site" / "diagnostic-sample" / "index.html"
INDEX_PATH = REPO_ROOT / "site" / "index.html"
README_PATH = REPO_ROOT / "README.md"
SUMMARY_PATH = (
    REPO_ROOT / "examples" / "retry-duplicates" / "evidence" / "summary.json"
)

BANNER = "Demo on synthetic data. Not a client engagement."
HEADINGS = [
    "Summary",
    "Impact",
    "Evidence",
    "Likely cause",
    "Recommended fix",
    "Verification",
    "Ruled out",
]


def _page() -> str:
    return PAGE_PATH.read_text(encoding="utf-8")


def _summary() -> dict:
    return json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))


def test_page_exists_with_banner_and_metadata():
    html = _page()

    assert BANNER in html
    assert "<title>" in html
    assert 'name="description"' in html
    assert (
        'href="https://willowvibe.github.io/pipelineprobe/diagnostic-sample/"'
        in html
    )


def test_seven_h2_headings_appear_in_order():
    headings = re.findall(r"<h2>(.*?)</h2>", _page())

    assert headings == HEADINGS


def test_evidence_numbers_come_from_summary_json():
    html = _page()
    summary = _summary()

    for key in ("buggy_rows", "buggy_distinct", "fixed_rows"):
        assert re.search(rf"\b{summary[key]}\b", html), key


def test_pipelineprobe_score_appears():
    score = _summary()["pipelineprobe"]["score"]

    assert f"scored them <strong>{score} with 0 issues</strong>" in _page()


def test_landing_page_links_to_the_sample_diagnostic():
    html = INDEX_PATH.read_text(encoding="utf-8")

    assert 'href="diagnostic-sample/"' in html


class _DiagnosticPage(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.videos: list[dict[str, str]] = []
        self.sources: list[dict[str, str]] = []
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name.lower(): (value or "") for name, value in attrs}
        if "id" in attributes:
            self.ids.add(attributes["id"])
        if tag == "video":
            self.videos.append(attributes)
        elif tag == "source":
            self.sources.append(attributes)


def _parse_page() -> _DiagnosticPage:
    page = _DiagnosticPage()
    page.feed(_page())
    page.close()
    return page


def test_walkthrough_video_has_required_player_attributes():
    page = _parse_page()

    assert "demo" in page.ids
    assert len(page.videos) == 1
    video = page.videos[0]
    for attribute in ("muted", "playsinline", "controls"):
        assert attribute in video
    assert video["poster"] == "../assets/diagnostic-poster.jpg"


def test_walkthrough_video_sources_prefer_pages_copy_then_release():
    sources = [source.get("src") for source in _parse_page().sources]

    assert sources == [
        "../assets/pipelineprobe-diagnostic-demo.mp4",
        "https://github.com/willowvibe/pipelineprobe/releases/download/v0.3.2/"
        "pipelineprobe-diagnostic-demo.mp4",
    ]


def test_readme_references_the_diagnostic_gif_absolute_url():
    readme = README_PATH.read_text(encoding="utf-8")

    assert (
        "https://raw.githubusercontent.com/willowvibe/pipelineprobe/main/"
        "docs/assets/pipelineprobe-diagnostic-demo.gif"
    ) in readme
    assert "https://willowvibe.github.io/pipelineprobe/diagnostic-sample/#demo" in readme
    assert (
        "https://github.com/willowvibe/pipelineprobe/tree/main/examples/retry-duplicates"
    ) in readme
