"""Replay every indexed demo and inspect rendered text and visible href/src values.

Allowlist: the ordinary prose phrase 'null hypothesis'; explicit technical prose
about null/missing values is not a displayed value. Hidden DOM is ignored, while
scrollable content is included. Fragment links such as # are valid UI actions.
"""
import argparse
import json
import re
import sys
from pathlib import Path

if __package__:
    from .ui_smoke import ROOT, serve
else:
    from ui_smoke import ROOT, serve


def broken(value, attribute=False):
    if attribute:
        return not value.strip() or bool(re.search(r"/(undefined|null)(?:[?#].*)?$", value, re.I))
    value = re.sub(r"\bnull hypothesis\b", "", value, flags=re.I)
    return bool(re.search(r"\b(?:undefined|NaN|Infinity)(?=\b|(?:ms|s|m|km|px|k|M)\b)|\[object Object\]|"
                          r"\(\s*null\s*\)|:\s*null\b|\bnull\s+(?:m|km|places|rows|years|%)\b|^\s*null\s*$", value))


COLLECT = r"""() => {
  const visible = e => e.checkVisibility({checkVisibilityCSS:true}) && !!e.getClientRects().length;
  const result = [], name = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') +
      (e.classList.length ? '.' + [...e.classList].join('.') : '');
  for (const e of document.querySelectorAll('body *')) {
    if (!visible(e) || ['SCRIPT','STYLE','NOSCRIPT'].includes(e.tagName)) continue;
    // Read text nodes individually: parent innerText would repeat whole cards and
    // conflate legitimate dataset prose with a nearby malformed numeric value.
    for (const n of e.childNodes) if (n.nodeType === Node.TEXT_NODE && n.textContent.trim())
      result.push({value:n.textContent.trim(), element:name(e), attribute:false});
    for (const a of ['href','src']) if (e.hasAttribute(a))
      result.push({value:e.getAttribute(a), element:name(e)+' ['+a+']', attribute:true});
  }
  return result;
}"""


def scan(page, demo, tab):
    return [(demo, tab, r['value'], r['element']) for r in page.evaluate(COLLECT)
            if broken(r['value'], r['attribute'])]


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('--demo', help='inspect one demo while developing')
    ap.add_argument('--shots', type=Path, help='save Frame desktop and phone shots for mobility_health and foottraffic')
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright
    base, _ = serve()
    cases = json.loads((ROOT / 'static/demos/index.json').read_text(encoding='utf-8'))['cases']
    if args.demo and args.demo not in {c['id'] for c in cases}:
        ap.error('unknown demo: ' + args.demo)
    findings = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
        for case in cases:
            demo = case['id']
            if args.demo and demo != args.demo:
                continue
            ctx = browser.new_context(viewport={'width':1440, 'height':950}, reduced_motion='reduce')
            ctx.add_init_script("window.YF_TEST=true; sessionStorage.setItem('yf_demo_speed','100'); localStorage.setItem('yf_explore_auto','0')")
            page = ctx.new_page()
            page.on('pageerror', lambda err, d=demo: findings.append((d, 'script', err.stack or str(err), 'pageerror')))
            # A recording must never accidentally issue a live chat/refine request.
            page.route('**/api/chat', lambda r: r.abort())
            page.route('**/api/refine', lambda r: r.abort())
            try:
                page.goto(base + '?demo=' + demo)
                page.wait_for_selector('.demo-end', state='attached', timeout=180_000)
                page.wait_for_function('!YF.state.busy')
                for tab in ('chat','frame','data','insights'):
                    page.click(f'.tabs button[data-tab="{tab}"]')
                    page.locator(f'#tab-{tab} details').evaluate_all('(els) => els.forEach(e => e.open=true)')
                    if tab == 'data':
                        page.locator('#tab-data .dcard:not(.open) .t').evaluate_all('(els) => els.forEach(e => e.click())')
                    findings.extend(scan(page, demo, tab))
                page.click('#btnLayers')
                page.locator('#layerPanel details').evaluate_all('(els) => els.forEach(e => e.open=true)')
                findings.extend(scan(page, demo, 'Layers'))
                page.click('#btnLayers')
                if args.shots and demo in ('mobility_health','foottraffic'):
                    args.shots.mkdir(parents=True, exist_ok=True)
                    page.click('.tabs button[data-tab="frame"]')
                    for label, width, height in [('desktop',1440,950),('phone',390,844)]:
                        if label == 'phone' and page.locator('body').evaluate("e=>e.classList.contains('wide')"):
                            page.click('#btnWide')
                        page.set_viewport_size({'width':width,'height':height})
                        if label == 'phone':
                            page.click('#btnWide')
                        if page.locator('#btnHist').get_attribute('aria-expanded') == 'true':
                            page.click('#btnHist')
                        page.locator('#graphReading').scroll_into_view_if_needed()
                        page.wait_for_timeout(500)
                        page.screenshot(path=str(args.shots / f'{demo}-{label}.png'))
                print(f'checked {demo}', flush=True)
            except Exception as err:
                findings.append((demo, 'replay', str(err).splitlines()[0], 'browser'))
            finally:
                ctx.close()
        browser.close()
    unique = list(dict.fromkeys(findings))
    print('demo | tab | text / target | element')
    for row in unique:
        print(' | '.join(v.replace('\n', ' ') for v in row))
    print(f'{len(unique)} issue(s); {len(cases) if not args.demo else 1} demo(s)')
    return bool(unique)


if __name__ == '__main__':
    sys.exit(main())
