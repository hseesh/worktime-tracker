"""Keep mobile.html portable when shared or deployed without sibling files."""
from pathlib import Path

WEB = Path(__file__).resolve().parent
START = '<script id="english-journal">'
END = '</script><!-- end english-journal -->'


def render():
    page = (WEB / 'mobile.html').read_text(encoding='utf8')
    script = (WEB / 'english.js').read_text(encoding='utf8').rstrip()
    if '</script' in script.lower():
        raise ValueError('Unsafe inline script terminator')
    before, rest = page.split(START)
    _, after = rest.split(END)
    return before + START + '\n' + script + '\n' + END + after


if __name__ == '__main__':
    (WEB / 'mobile.html').write_text(render(), encoding='utf8')
