"""Optional Playwright UI check with explicitly synthetic, loopback-only test data."""
import argparse
import tempfile
import threading
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from test_server import monitor, sample, seed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chromium',default=None,help='Optional local Chromium executable')
    parser.add_argument('--screenshots',type=Path,default=None)
    parser.add_argument('--offline',action='store_true',help='Render without browser network access, using isolated test fixtures')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as state:
        nodes=[monitor.Node('test-a','Test node A','127.0.0.1',443,True),monitor.Node('test-b','Test node B','192.0.2.10',443),monitor.Node('test-c','Test node C','192.0.2.11')]
        m=monitor.Monitor(nodes,state);now=time.time()
        rows=[]
        for i in range(120):
            row=sample(nodes[0],now-(119-i)*15)
            row['metrics']['cpu']=10+(i*7%40);row['metrics']['ram']=35+(i%13)*.6
            row['rx_mbps']=.3+(i*13%30)/10;row['tx_mbps']=.1+(i*7%20)/15
            rows.append(row)
        rows.extend([sample(nodes[1],now,False),dict(id='test-c',name='Test node C',ip='192.0.2.11',ts=now-180,status='unknown',agent=False,metrics=None,monitor_version=monitor.VERSION,probe_error='Test fixture')])
        seed(m,rows)
        with monitor.MonitorHTTPServer(('127.0.0.1',0),m) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with sync_playwright() as p:
                    options={'headless':True,'args':['--no-sandbox','--disable-dev-shm-usage']}
                    if args.chromium:options['executable_path']=args.chromium
                    browser=p.chromium.launch(**options)
                    page=browser.new_page(viewport={'width':1440,'height':1000},reduced_motion='reduce')
                    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    url=f'http://127.0.0.1:{server.server_port}/'
                    if args.offline:
                        # The browser receives no network access; the backend HTTP tests are separate.
                        html=(monitor.BASE/'index.html').read_text().replace('<link rel="stylesheet" href="/app.css">','').replace('<script src="/app.js" defer></script>','')
                        page.set_content(html)
                        page.add_style_tag(content=(monitor.BASE/'app.css').read_text())
                        page.evaluate(r"""data=>{window.testData=data;window.failStatus=false;window.fetch=async(path)=>{if(path==='/api/status'){if(window.failStatus)throw Error('test outage');return new Response(JSON.stringify(data.status));}const match=path.match(/\/api\/history\/([^?]+)/);if(match)return new Response(JSON.stringify(data.history[decodeURIComponent(match[1])]||[]));return new Response('',{status:404});};}""",{'status':m.status(),'history':{n.id:m.history(n.id,24) for n in nodes}})
                        page.add_script_tag(content=(monitor.BASE/'app.js').read_text())
                    else:page.goto(url,wait_until='networkidle')
                    expect(page.locator('#name')).to_have_text('Test node A')
                    expect(page.locator('#total')).to_have_text('3')
                    expect(page.locator('#degraded')).to_have_text('1')
                    expect(page.locator('#unknown')).to_have_text('1')
                    expect(page.locator('#history-status')).to_contain_text('120 samples')
                    assert page.locator('#resource-chart path.chart-line').count()==2
                    if args.screenshots:
                        args.screenshots.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(args.screenshots/'desktop.png'),full_page=True)
                    page.locator('#search').fill('node b');expect(page.locator('.node')).to_have_count(1)
                    page.locator('.node').click();expect(page.locator('#name')).to_have_text('Test node B');expect(page.locator('#issues')).to_contain_text('FAILED')
                    page.locator('#search').fill('');expect(page.locator('.node')).to_have_count(3)
                    page.locator('[data-node="test-c"]').focus();page.keyboard.press('Enter')
                    expect(page.locator('#health')).to_have_text('Stale data');expect(page.locator('#resources strong').first).to_have_text('—')
                    page.locator('[data-node="test-a"]').click();page.locator('[data-hours="6"]').click();expect(page.locator('#history-status')).to_contain_text('past 6h')
                    page.locator('#pause').click();expect(page.locator('#connection')).to_have_text('Paused');expect(page.locator('#refresh')).to_be_disabled()
                    page.locator('#pause').click();expect(page.locator('#connection')).to_contain_text('Updated');expect(page.locator('#refresh')).to_be_enabled(timeout=15000)
                    if args.offline:page.evaluate('window.failStatus=true')
                    else:page.route('**/api/status',lambda route:route.abort())
                    page.locator('#refresh').click();expect(page.locator('#connection')).to_have_text('API unavailable');expect(page.locator('#notice')).to_contain_text('last received snapshot')
                    if args.offline:page.evaluate('window.failStatus=false')
                    else:page.unroute('**/api/status')
                    page.locator('#refresh').click();expect(page.locator('#connection')).to_contain_text('Updated');expect(page.locator('#refresh')).to_be_enabled(timeout=15000)
                    for width in (320,390,768,1024,1440):
                        page.set_viewport_size({'width':width,'height':900});page.wait_for_timeout(100)
                        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1'),f'horizontal overflow at {width}px'
                        assert page.locator('#resource-chart').is_visible()
                        if width==390 and args.screenshots:page.screenshot(path=str(args.screenshots/'mobile.png'),full_page=True)
                    assert not errors,errors
                    browser.close()
                    print('Browser checks passed: 5 widths, inventory, filter, keyboard selection, missing data, graphs, history range, pause/resume, API failure/recovery, no page errors.')
            finally:server.shutdown();thread.join(3)

if __name__=='__main__':main()
