"""Crawler for the package windows (P_*): forms that open from inside another module.

  python3 tools/crawl_plugins.py <out.json> <P_Module1,P_Module2> [base-url]

Every package is started as its host does it: LoadPlugin(Name.bpl, Param) on the opened host form, with
the parameters found in the menu files (bin/*.ini) and in the sources. The buttons, tabs, grids and grid
menus of the window that opens are then pressed, as in crawl.py.
"""
import glob
import json
import os
import re
import sys

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.join(HERE, '..', 'src', 'generated')
REPO = os.path.join(HERE, '..', '..')
OUT, ONLY = sys.argv[1], sys.argv[2].split(',')
BASE = sys.argv[3] if len(sys.argv) > 3 else 'http://localhost:5173/'
MAX_ACTIONS = int(os.environ.get('MAX_ACTIONS', '25'))
MAX_PARAMS = int(os.environ.get('MAX_PARAMS', '20'))
HOSTS = os.environ.get('HOSTS', 'XCreditsMgrSB,XCreditArchive,XDepositsMgr,XDepositsMgrNew,XNewDeposits,XNewDepositsArchive,PCustService,XCalcRateAccount,XInvestment').split(',')
# packages whose InitPlugin takes more than the parameter: (host, further arguments)
ARGS = {'P_Sb_General': ('PCustService', ['1', '1']), 'P_PcustXohks': ('PCustService', ['Name 1', '1']),
        'P_TransInfoPack': ('PCustService', [])}
# {host: [package, param]}: fills the main grid of the host first (the user does it with a filter)
FILL = {'XCreditsMgrSB': ['CMSYSTEM.bpl', 'REFRESHDATA']}
SKIP = re.compile(r'çap|print|bağla|çıxış|exit|close|excel|export|word|sil\b|delete', re.I)

menu = json.load(open(os.path.join(GEN, 'menu.json'), encoding='utf-8'))


def manifest(name):
    t = open(os.path.join(GEN, 'modules', name, 'index.js'), encoding='utf-8').read()
    return json.loads(t[t.index('export default') + 14:].rstrip().rstrip(';'))


def text(path):
    b = open(path, 'rb').read()
    try:
        return b.decode('utf-8-sig')
    except UnicodeDecodeError:
        return b.decode('cp1251', 'replace')


def leaf(mod):
    def walk(nodes, path):
        for i, n in enumerate(nodes):
            if n['children']:
                r = walk(n['children'], path + [i])
                if r:
                    return r
            elif menu['actions'].get(str(n['action'])) == mod:
                return '.'.join(map(str, path + [i])), n['caption']
    return walk(menu['tree'], [])


def host_of(name):
    for h in [ARGS[name][0]] if name in ARGS else HOSTS:
        for bpl, p in manifest(h)['plugins'].items():
            if p == name:
                return h, bpl
    return None, None


_calls = None


def params_of(name, bpl):
    """Parameters used for a package: menu files, LoadPlugin(...) calls, comparisons in InitPlugin."""
    global _calls
    if _calls is None:
        _calls = []
        for f in glob.glob(os.path.join(HERE, '..', 'bin', '*.ini')):
            for sec in re.split(r'(?m)^\[', text(f)):
                p = re.search(r'(?im)^Plugin=(.+)$', sec)
                a = re.search(r'(?im)^PluginParam=(.*)$', sec)
                if p:
                    _calls.append((p[1].strip().lower(), a[1].strip().strip("'") if a else ''))
        for d in os.listdir(os.path.join(GEN, 'modules')):
            for u in manifest(d)['units']:
                for p, a in re.findall(r"(?i)LoadPlugin\w*\(\s*'([^']+\.bpl)'\s*,\s*'([^']*)'", text(os.path.join(REPO, u['source']))):
                    _calls.append((p.lower(), a))
    out = [a for p, a in _calls if p == bpl]
    for u in manifest(name)['units']:
        m = re.search(r'(?is)procedure\s+(?:initplugin|exportproc)\b[^;]*?(?:\(([^)]*)\))?\s*;\s*(?:stdcall;|export;|cdecl;)*\s*'
                      r'(?:var|const|type|procedure|function|begin|resourcestring)\b.*?\nend;', text(os.path.join(REPO, u['source'])))
        if m and m[1]:
            arg = re.split(r'[,:;]', re.sub(r'(?i)^\s*(const|var)\s+', '', m[1]))[0].strip()
            out += re.findall(r"(?i)\b" + re.escape(arg) + r"\s*\)?\s*=\s*'([^']*)'", m[0])
            consts = dict((k.lower(), v) for k, v in re.findall(r"(\w+)\s*=\s*'([^']*)'\s*;", m[0]))
            for c in re.findall(r"(?i)\b" + re.escape(arg) + r"\s*\)?\s*=\s*(\w+)", m[0]):
                if c.lower() in consts:
                    out.append(consts[c.lower()])
    seen = {}
    for a in out or ['']:
        seen.setdefault(a.lower(), a)
    if os.environ.get('PARAMS'):  # only these
        return os.environ['PARAMS'].split(',')
    return list(seen.values())[:MAX_PARAMS]


START = """async ([bpl, param, more = []]) => {
  window.__plg = 'running';
  const forms = [...window.__sbWindows.list].map(w => w.form).filter(f => f.__cls);
  const f = forms.find(f => f.__cls.findMethod('loadplugin')) || forms[0];
  const ext = more.length && forms.find(f => f.__cls.findMethod('loadplugin' + (more.length + 1)));
  if (ext) {
    Promise.resolve(ext.__cls.findMethod('loadplugin' + (more.length + 1))(ext, bpl, param, ...more)).then(() => window.__plg = 'done', e => window.__plg = 'error: ' + (e.ClassName || '') + ' ' + (e.message || e));
    return;
  }
  const m = f && f.__cls.findMethod('loadplugin');
  const g = !m && f && await f.__cls.env.lookup('loadplugin');  // CommonDecls.LoadPlugin
  if (!m && typeof g !== 'function') { window.__plg = 'no LoadPlugin'; return; }
  // CU_*.bpl are opened from the credit list of a customer (SBGeneral, TCreditFrm), which sets this variable
  const cu = f.__cls.env.findUnit('cucommondecls'), cm = f.__cls.env.findUnit('commondecls');
  if (cu && cm) await cu.pset('cucommondbgrid', await cm.pget('commondbgrid'));
  Promise.resolve(m ? m(f, bpl, param) : g(bpl, param)).then(() => window.__plg = 'done', e => window.__plg = 'error: ' + (e.ClassName || '') + ' ' + (e.message || e));
}"""

# the controls of the window on top that a user can reach
TARGETS = """(main) => {
  const m = [...document.querySelectorAll('.modal-backdrop')].pop();
  const w = m || (main ? null : document.querySelector('section.win:not(.inactive)'));
  if (!w) return [];
  document.querySelectorAll('[data-crawl]').forEach(e => e.removeAttribute('data-crawl'));
  const seen = el => { const r = el.getBoundingClientRect(), t = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return !!t && el.contains(t); };
  const vis = el => { const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2 && !el.disabled && !el.classList.contains('disabled') && seen(el); };
  const out = []; let n = 0; const count = {};
  for (const [kind, sel] of [['tab', '.v-tab'], ['tb', '.tb-btn'], ['btn', 'button.v-btn'], ['grid', '.v-grid']])
    w.querySelectorAll(sel).forEach((el) => {
      const c = kind === 'grid' ? el.querySelector('tbody tr td:nth-child(2)') : el;
      if (!c || !vis(c)) return;
      const label = kind === 'grid' ? el.dataset.name : (el.title || el.innerText || '').trim().slice(0, 40);
      const k = kind + label; count[k] = (count[k] || 0) + 1;
      c.setAttribute('data-crawl', n); out.push([kind, n++, label, count[k]]);
    });
  return out;
}"""


def main():
    res = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for name in ONLY:
            host, bpl = host_of(name)
            rec = {'module': name, 'host': host, 'params': {}, 'errors': [], 'dialogs': [], 'steps': 0}
            res.append(rec)
            if not host:
                rec['errors'].append('no host form')
            for param in params_of(name, bpl) if host else []:
                pg = b.new_page(viewport={'width': 1440, 'height': 900})
                perr = []
                pg.on('pageerror', lambda e: perr.append(str(e)[:300]))
                pg.on('dialog', lambda d: d.dismiss())
                try:
                    crawl(pg, perr, rec, host, bpl, param, ARGS.get(name, (0, []))[1])
                except Exception as e:  # noqa
                    rec['errors'].append(f'{param}: crawler: {str(e)[:200]}')
                pg.close()
            rec['errors'] = list(dict.fromkeys(rec['errors']))
            rec['dialogs'] = list(dict.fromkeys(rec['dialogs']))
            json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            print(name, rec['params'], 'steps', rec['steps'], 'errors', len(rec['errors']), flush=True)
        b.close()


def crawl(pg, perr, rec, host, bpl, param, more=()):
    tag = param or '-'

    def collect(where):
        for l in pg.evaluate('() => { const l = window.__sbLog(); window.__sbLogClear(); return l; }'):
            if l['level'] in ('warn', 'error'):
                rec['errors'].append(f"{tag}|{where}: [{l['level']}] {l['msg'][:260]}")
        while perr:
            rec['errors'].append(f'{tag}|{where}: [pageerror] {perr.pop(0)}')

    def depth():
        return pg.locator('.modal-backdrop').count()

    def messages(where):
        for _ in range(8):
            if not pg.locator('.dlg').count():
                return
            rec['dialogs'].append(f"{tag}|{where}: " + pg.locator('.dlg').last.inner_text()[:200].replace('\n', ' '))
            btns = pg.locator('.dlg .dlg-buttons button')
            names = [btns.nth(i).inner_text().strip().lower() for i in range(btns.count())]
            pick = next((i for i, t in enumerate(names) if t in ('xeyr', 'no', 'imtina', 'i̇mtina', 'cancel')), len(names) - 1)
            btns.nth(pick).click(timeout=2000)
            pg.wait_for_timeout(250)

    def back_to(n, where):
        for _ in range(8):
            messages(where)
            if pg.locator('.dropdown').count():
                pg.keyboard.press('Escape')
                pg.wait_for_timeout(80)
            if depth() <= n:
                return
            pg.locator('.modal-backdrop .win-title .wbtn.close').last.click(timeout=2000)
            pg.wait_for_timeout(300)

    def open_plugin(where):
        pg.evaluate(START, [bpl, param, list(more)])
        pg.wait_for_timeout(1300)
        state = pg.evaluate('() => window.__plg')
        if state.startswith(('error', 'no ')):
            rec['errors'].append(f'{tag}|{where}: {state[:260]}')

    pg.goto(BASE)
    pg.fill('input[autocomplete=username]', 'sabuhi')
    pg.fill('input[type=password]', 'x')
    pg.click('button.primary')
    pg.wait_for_timeout(700)
    if pg.locator('text=Şirkəti seçin').count():
        pg.click('button.primary')
    pg.wait_for_selector('.tree', timeout=15000)
    path, caption = leaf(host)
    pg.locator('.tree-head input').fill(caption.lower())
    pg.wait_for_timeout(150)
    pg.locator(f'.tnode[data-path="{path}"]').click()
    pg.wait_for_selector('.win h2', timeout=15000)
    pg.wait_for_timeout(1500)
    if host in FILL:
        pg.evaluate(START, FILL[host])
        pg.wait_for_timeout(800)
    back_to(0, 'host')
    pg.evaluate('() => window.__sbLogClear()')
    wins = pg.locator('section.win').count()

    if bpl.startswith('cu_'):  # the first call loads cuCommonDecls, see START
        pg.evaluate(START, [bpl, param, list(more)])
        pg.wait_for_timeout(1000)
        back_to(0, 'load')
        pg.evaluate('() => window.__sbLogClear()')
    open_plugin('open')
    messages('open')
    collect('open')
    base = depth()
    child = base == 0 and pg.locator('section.win').count() > wins
    rec['params'][tag] = 'modal' if base else 'window' if child else 'no window (' + pg.evaluate('() => window.__plg') + ')'
    if not base and not child:
        return
    done = set()

    def step(where, act):
        rec['steps'] += 1
        try:
            act()
            pg.wait_for_timeout(600)
        except Exception as e:  # noqa
            lines = str(e).splitlines()
            over = next((x.strip(' -') for x in lines if 'intercepts pointer' in x or 'not visible' in x), '')
            rec['errors'].append(f'{tag}|{where}: [click] {lines[0][:80]} {over[:140]}')
        messages(where)
        collect(where)
        back_to(base, where)
        collect(where + ' (close)')
        if base and depth() < base:  # the button closed the window
            open_plugin('reopen')
            back_to(base, 'reopen')

    while len(done) < MAX_ACTIONS:
        t = next((x for x in pg.evaluate(TARGETS, bool(base)) if (x[0], x[2], x[3]) not in done), None)
        if not t:
            break
        kind, n, label, nth = t
        done.add((kind, label, nth))
        if SKIP.search(label) and kind in ('tb', 'btn'):
            continue
        el = pg.locator(f'[data-crawl="{n}"]')
        if kind != 'grid':
            step(f'{kind}:{label}', lambda: el.click(timeout=2000))
            continue
        step(f'grid:{label}', lambda: el.dblclick(timeout=2000))

        def menu_items():
            pg.locator(f'[data-name="{label}"] tbody tr td:nth-child(2)').first.click(button='right', timeout=1500)
            pg.wait_for_timeout(200)
            return pg.locator('.dropdown[role=menu] > .dd-item')
        try:
            m = menu_items()
            items = [(i, m.nth(i).inner_text().strip()[:40]) for i in range(m.count()) if m.nth(i).is_enabled()]
            pg.keyboard.press('Escape')
        except Exception:  # noqa
            items = []
        for i, cap in items[:12]:
            if not SKIP.search(cap):
                step(f'menu:{cap}', lambda: menu_items().nth(i).click(timeout=1500))


if __name__ == '__main__':
    main()
