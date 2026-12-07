"""Save/share browser checks used by ui_smoke. Only local APIs and recorded demos."""
import json
from pathlib import Path


def project_checks(browser, base, errors, check, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    source = browser.new_context(viewport={'width': 1440, 'height': 950}, permissions=['clipboard-write', 'clipboard-read'])
    source.add_init_script("window.YF_TEST=true; sessionStorage.setItem('yf_demo_speed','100')")
    page = source.new_page()
    page.on('pageerror', lambda e: errors.append('projects: ' + str(e)))
    sizes = {}
    for demo in ('az_snowbirds', 'beijing_olympics', 'yale_trees'):
        page.goto(base + '?demo=' + demo)
        page.wait_for_selector('.demo-end', state='attached', timeout=180_000)
        page.wait_for_function('!YF.state.busy')
        if demo == 'yale_trees':
            page.evaluate("""() => {
              YF.state.studies = [{question:YF.state.graph.question, studies:[{title:'Trees and summer heat',
                authors:['A Researcher'],year:2020,venue:'Research Journal',doi:'10.1234/example',url:'https://doi.org/10.1234/example',
                data:[{name:'Landsat'}],methods:'Regression',found_on:['OpenAlex']}],groups:[{name:'Landsat',count:1}],warnings:[],elapsed:1,cost_usd:.01}];
              YF.state.explore = {status:'done',findings:[{id:'f1',kind:'describe',headline:'Saved canopy insight',detail:'A computed finding.',factors:[]}],skipped:[]};
              YF.state.conv.had_uploads = true;
            }""")
        page.click('#btnProject')
        with page.expect_download() as dl:
            page.click('[data-project=save]')
        file = Path(dl.value.path())
        raw = file.read_bytes()
        sizes[demo] = len(raw)
        check(dl.value.suggested_filename.endswith('.yfinder.json'), demo + ': project download has the right extension')
        project = json.loads(raw)
        check(project['format'] == 'yfinder-project' and project['version'] == 1, demo + ': valid project envelope')
    (out / 'project-sizes.json').write_text(json.dumps(sizes, indent=2) + '\n', encoding='utf-8')
    print('      project file bytes: ' + json.dumps(sizes))
    page.click('#btnProject')
    page.screenshot(path=str(out / 'save-menu-desktop.png'))
    page.keyboard.press('Escape')
    check(page.locator('#projectMenu').is_hidden() and page.locator('#btnProject').evaluate('b=>b===document.activeElement'), 'Escape closes save menu and returns focus')
    page.focus('#btnProject')
    page.keyboard.press('ArrowDown')
    check(page.locator('[data-project=share]').evaluate('b=>b===document.activeElement'), 'save menu supports keyboard entry')
    page.keyboard.press('Escape')
    for action, extension in (('csv', '.csv'), ('ris', '.ris'), ('notebook', '.ipynb'), ('graph', '.graphml')):
        page.click('#btnProject')
        with page.expect_download() as dl:
            page.click('[data-project=' + action + ']')
        check(dl.value.suggested_filename.endswith(extension) and Path(dl.value.path()).stat().st_size > 0, action + ': real export download')

    # Crafted fields must not select a model, set an access code, or draw a layer.
    project['conversation']['model'] = 'untrusted-model'
    project['conversation']['code'] = 'untrusted-code'
    project['conversation']['sid'] = 'untrusted-session'
    project['conversation']['turns'].append({'q': None, 'ev': [
        {'type': 'session', 'sid': 'injected-session'},
        {'type': 'layer', 'layer': {'id': 'evil', 'title': 'Untrusted layer', 'kind': 'geojson', 'url': 'https://evil.example/attack.geojson', 'data': {'features': [1]}}}]})
    fresh = browser.new_context(viewport={'width': 1440, 'height': 950})
    fresh.add_init_script('window.YF_TEST=true')
    imported = fresh.new_page()
    imported.on('pageerror', lambda e: errors.append('project file: ' + str(e)))
    preview, forbidden, restored = [], [], []

    def observe(request):
        if '/previews' in request.url:
            preview.append(request.method)
        if any(s in request.url for s in ('/api/chat', '/api/studies', '/api/refine', 'evil.example')):
            forbidden.append(request.url)
        if request.url.endswith('/api/session/restore'):
            restored.append(request.post_data_json)

    imported.on('request', observe)
    imported.route('**/previews', lambda r: r.fulfill(json={'items': {}, 'running': False}))
    imported.goto(base + '?test=1')
    imported.wait_for_function('window.YF')
    payload = {'name': 'test.yfinder.json', 'mimeType': 'application/json', 'buffer': json.dumps(project).encode()}
    imported.set_input_files('#projectFile', payload)
    imported.wait_for_function('YF.state.conv?.portable && YF.state.sid && !YF.state.restoring')
    first = imported.evaluate('YF.state.conv.id')
    check(imported.locator('.msg.bot').count() > 0 and imported.evaluate('!!YF.state.graph && YF.state.picks.length > 0'), 'file open restores messages, graph and datasets')
    check(imported.locator('.study-card').count() == 1 and 'Saved canopy insight' in imported.locator('#insList').inner_text(), 'file open restores studies and insights')
    check(restored and restored[-1]['layers'] == [] and not restored[-1].get('model') and not restored[-1].get('prev_response_id'), 'file open restores a server session with no layers or imported model')
    check(not preview and not forbidden and imported.evaluate("YF.state.code !== 'untrusted-code' && [...YF.state.layers.values()].every(e => e.d.style === 'scope' && e.d.data)"), 'file open makes no preview, imported layer, model or study request')
    check('Opened from a saved project' in imported.locator('#projectPreviewChat').inner_text(), 'a saved file says so in the chat')
    try:
        imported.wait_for_function("YF.state.layers.has('project-scope')", timeout=30_000)
    except Exception:
        pass
    check(imported.evaluate("YF.state.layers.has('project-scope')"), 'an opened project draws its study area box from the saved scope')
    imported.click('.tabs [data-tab=data]')
    check('Uploaded files are not saved' in imported.locator('#projectPreviewData').inner_text(), 'uploaded file omission is explained')
    imported.locator('#projectPreviewData [data-redraw]').click()
    imported.wait_for_timeout(300)
    check(preview == ['POST'], 'only Load map layers starts the preview request')
    imported.set_input_files('#projectFile', payload)
    imported.wait_for_function('(id)=>YF.state.conv.id!==id && !YF.state.restoring', arg=first)
    check(imported.evaluate("JSON.parse(localStorage.getItem('yf_conversations_v1')).length") == 2, 'importing twice creates two conversation IDs')

    page.click('#btnProject')
    page.click('[data-project=share]')
    page.wait_for_selector('#shareConfirm')
    page.screenshot(path=str(out / 'share-confirmation.png'))
    page.click('#shareConfirm')
    page.wait_for_function("Object.keys(JSON.parse(localStorage.getItem('yf_share_links_v1') || '{}')).length > 0")
    own = page.evaluate("JSON.parse(localStorage.getItem('yf_share_links_v1'))[YF.state.conv.id]")
    page.wait_for_timeout(300)
    copied = page.evaluate('navigator.clipboard.readText()')
    check('?p=' + own['id'] in copied, 'Copy link writes the actual share URL to the clipboard')
    shared = browser.new_context(viewport={'width': 1440, 'height': 950})
    shared.add_init_script('window.YF_TEST=true')
    link = shared.new_page()
    link.on('pageerror', lambda e: errors.append('project link: ' + str(e)))
    link_requests = []
    link.on('request', lambda r: link_requests.append(r.url) if any(x in r.url for x in ('/previews', '/api/chat', '/api/studies')) else None)
    link.goto(copied)
    link.wait_for_function('YF.state.conv?.portable && YF.state.sid && !YF.state.restoring')
    check('Opened from a shared link' in link.locator('#projectPreviewChat').inner_text() and link.locator('#projectPreviewChat [data-redraw]').is_visible(), 'a shared link says so in the chat, with Load map layers')
    inside = "(()=>{const c=YF.map.getCenter(), b=YF.state.scope && YF.state.scope.bbox; return !!b && c.lng>=b[0]&&c.lng<=b[2]&&c.lat>=b[1]&&c.lat<=b[3]})()"
    try:
        link.wait_for_function(inside + " && YF.state.layers.has('project-scope')", timeout=30_000)
    except Exception:
        pass
    check(link.evaluate(inside) and link.evaluate("YF.state.layers.has('project-scope')"), 'a shared link zooms the map to the study area and draws its box')
    link.click('.tabs [data-tab=data]')
    check(link.locator('.study-card').count() == 1 and link.evaluate('YF.state.picks.length > 0 && !!YF.state.graph') and not link_requests, 'share link restores the project without previews or billable requests')
    link.screenshot(path=str(out / 'project-opened-from-link.png'))
    page.click('#btnProject')
    page.click('[data-project=share]')
    page.wait_for_function("document.querySelector('#toast').textContent === 'Link copied and updated.'")
    check(page.evaluate("JSON.parse(localStorage.getItem('yf_share_links_v1'))[YF.state.conv.id].id") == own['id'], 'Copy link updates the existing share without another confirmation')

    phone = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    phone.add_init_script('window.YF_TEST=true')
    pp = phone.new_page()
    pp.on('pageerror', lambda e: errors.append('project phone: ' + str(e)))
    pp.goto(copied)
    pp.wait_for_function('YF.state.conv?.portable && !YF.state.restoring')
    pp.click('#btnProject')
    box = pp.locator('#projectMenu').bounding_box()
    check(box['x'] >= 0 and box['x'] + box['width'] <= 390 and box['y'] >= 0 and box['y'] + box['height'] <= 844, 'save menu fits a 390px phone')
    pp.screenshot(path=str(out / 'save-menu-phone.png'))
    pp.click('#q')
    check(pp.locator('#projectMenu').is_hidden(), 'outside click closes save menu')
    page.click('#btnProject')
    page.click('[data-project=delete]')
    page.wait_for_function("document.querySelector('#toast').textContent === 'Link deleted.'")
    link.reload()
    link.wait_for_function("document.querySelector('#msgs').textContent.includes('This link is gone')")
    check('This link is gone' in link.locator('#msgs').inner_text(), 'deleted link shows a plain gone message')
    for ctx in (phone, shared, fresh, source):
        ctx.close()
