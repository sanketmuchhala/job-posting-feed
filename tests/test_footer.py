"""Every page carries the same grouped footer (ingest/seo.py FOOTER_GROUPS), so it cannot drift page to page."""
import re
from pathlib import Path

import pytest

from ingest import seo

WEB = Path(__file__).resolve().parent.parent / "web"
STATIC = ["index.html", "import.html", "spec/index.html", "about/index.html"]


def _links(html: str) -> list[str]:
    footer = html[html.index('<footer class="site-footer">'):html.index("</footer>")]
    grid = footer[:footer.index("footer-popular")] if "footer-popular" in footer else footer
    return re.findall(r'href="([^"]+)"', grid)


EXPECTED = [h for links in seo.FOOTER_GROUPS.values() for h, _ in links]


@pytest.mark.parametrize("name", STATIC)
def test_static_pages_share_the_footer(name):
    assert _links((WEB / name).read_text()) == EXPECTED


def test_generated_pages_use_the_same_footer():
    assert _links(seo.page("t", "d", "/x/", "<p>body</p>")) == EXPECTED


def test_stats_page_uses_the_same_footer_and_not_the_board_stats_class():
    import sys
    sys.path.insert(0, str(WEB.parent / "scripts"))
    import weekly_stats  # noqa: E402
    src = (WEB.parent / "scripts" / "weekly_stats.py").read_text()
    assert 'class="stats-page"' in src and "site_footer()" in src and weekly_stats.site_footer is seo.site_footer


def test_board_stats_grid_is_scoped_so_it_cannot_match_the_stats_page_body():
    css = (WEB / "assets" / "styles.css").read_text()
    assert not re.search(r"(^|\n)\s*\.stats\s*[{:]", css)


def test_code_blocks_are_styled_as_blocks():
    css = (WEB / "assets" / "styles.css").read_text()
    assert re.search(r"\npre \{", css) and "pre code {" in css
