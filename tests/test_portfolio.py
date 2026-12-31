"""Offline browser regression tests. Run with python -m unittest discover -s tests -v."""
import json
import os
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://portfolio.test"
BOOK = [
    dict(id="lot1", symbol="DEMO", action="buy", price=10, qty=2, fee=2,
         date="2026-01-01", cur="USD", type="stock"),
    dict(id="lot2", symbol="DEMO", action="buy", price=20, qty=2,
         date="2026-01-01", cur="USD", type="stock"),
    dict(id="sale", symbol="DEMO", action="sell", price=30, qty=1, fee=1,
         date="2026-01-02", cur="USD", type="stock", lots=["lot2"]),
]


class PortfolioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = getattr(cls.pw, os.getenv("BROWSER", "chromium")).launch()
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        width, height = map(int, os.getenv("VIEWPORT", "390x844").split("x"))
        self.ctx = self.browser.new_context(viewport=dict(width=width, height=height),
                                            is_mobile=width < 700, has_touch=width < 700,
                                            timezone_id="Asia/Taipei", locale="zh-TW")
        self.addCleanup(self.ctx.close)
        self.page = self.ctx.new_page()
        self.errors = []
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.set_default_timeout(6000)
        self.page.clock.set_fixed_time("2026-11-20T01:23:45+08:00")
        self.ctx.route("**/*", self.route)
        seed = {"pt_fk": "test-only", "pt_gs": ORIGIN + "/gas", "pt_t9": BOOK,
                "pt_p9": {"DEMO": {"p": 22, "pc": 21}}, "pt_ytd_2026": {"DEMO": 10},
                "pt_ct_open": True}
        self.page.add_init_script("""if(!sessionStorage.seeded){
            for(const [k,v] of Object.entries(%s))localStorage.setItem(k,JSON.stringify(v));
            sessionStorage.seeded=1;
        }""" % json.dumps(seed))
        self.page.goto(ORIGIN + "/")

    def tearDown(self):
        self.assertEqual(self.errors, [])
        self.assertNotIn("Error:", self.page.locator("#app").inner_text())

    def route(self, route):
        url = urlsplit(route.request.url)
        if url.hostname == "portfolio.test" and url.path == "/":
            return route.fulfill(content_type="text/html; charset=utf-8", body=self.html)
        if url.path == "/gas" and route.request.method == "POST":
            return route.fulfill(json=dict(ok=True, merged=True, **route.request.post_data_json))
        if url.path == "/gas" and "action=read" in url.query:
            return route.fulfill(json={"ok": True, "version": "v12", "trades": "[]"})
        return route.fulfill(json={"ok": True, "q": {}})

    def menu(self, text):
        self.page.get_by_title("選單").click()
        self.page.locator(".dd-item").filter(has_text=text).click()

    def empty_custom_book(self):
        self.page.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        self.page.evaluate("S.tr=[];S.pr={};sv(TK,[]);sv(PK,{});sv(HK,[]);S.v='home';render()")

    def set_wallet(self, amount):
        p = self.page
        p.get_by_role("button", name="修改餘額", exact=True).click()
        p.get_by_label("IBKR 目前現金餘額").fill(str(amount))
        p.get_by_role("button", name="儲存", exact=True).click()

    def test_period_pnl_compares_amounts_and_identifies_ytd_baseline(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        def history(points):
            p.evaluate("""points => {
                sv(HK, points.map(([d,pnl]) => ({d,u:1000+pnl,ci_u:1000})));
                S.cur='USD'; render();
            }""", points)

        history([["2026-02-05", 120], ["2026-11-20", 150], ["2026-12-01", 999]])
        card = p.locator(".perf-card")
        card.get_by_role("button", name="淨損益", exact=True).click()
        card.get_by_role("button", name="YTD", exact=True).click()
        expect(card.locator(".perf-chg-val")).to_have_text("+$30.00")
        expect(card).not_to_contain_text("最新累積淨損益")
        self.assertEqual(p.evaluate("getChartData('YTD').map(x=>x.v)"), [0, 30])
        expect(card).to_contain_text("缺少年初紀錄，僅比較 2026-02-05 至 2026-11-20")
        expect(card.locator("summary")).to_have_text("估算報酬率 +2.68%")
        self.assertTrue(card.evaluate("el => el.scrollWidth <= el.clientWidth"))
        card.get_by_role("button", name="ALL", exact=True).click()
        expect(card.locator(".perf-header")).to_contain_text("最新累積淨損益$999.00")
        card.get_by_role("button", name="YTD", exact=True).click()

        history([["2025-12-31", -50], ["2026-01-02", -35], ["2026-11-20", -70]])
        expect(card.locator(".perf-chg-val")).to_have_text("−$20.00")
        expect(card).to_contain_text("比較期間 2025-12-31 至 2026-11-20")
        expect(card.locator("summary")).to_have_text("估算報酬率 -2.11%")
        history([["2026-01-01", 0], ["2026-11-20", 10]])
        expect(card.locator(".perf-chg-val")).to_have_text("+$10.00")
        expect(card.locator("summary")).to_have_text("估算報酬率 +1.00%")
        card.get_by_role("button", name="投資組合淨值").click()
        expect(card.locator(".perf-chg-pct")).to_have_text("+1.00%")
        history([["2026-11-20", 50]])
        card.get_by_role("button", name="淨損益", exact=True).click()
        expect(card).to_contain_text("需要至少 2 天數據")
        expect(card.locator(".perf-header")).to_have_count(0)

    def test_dividends_add_to_cash_without_touching_trading_pnl(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        self.set_wallet(1000)
        p.evaluate("S.cur='USD';render()")
        before = p.evaluate("(()=>{snapHistory(true);const s=buildChartSeries(ld(HK,[]));return s[s.length-1].pnl})()")
        card = p.get_by_role("region", name="股息")

        def add(symbol, amount, date=None, in_cash=False, cur=None):
            card.get_by_role("button", name="登記股息").click()
            p.get_by_label("代號").fill(symbol)
            p.get_by_label("稅後實收金額").fill(str(amount))
            if cur:
                p.get_by_label("幣別").select_option(cur)
            if date:
                p.get_by_label("入帳日期").fill(date)
            if in_cash:
                p.locator("#dv_incash").check()
            p.get_by_role("button", name="儲存", exact=True).click()

        cash = "accountCash(calc().accounts,'IBKR','USD')"
        add("DEMO", 12.5)
        self.assertEqual(p.evaluate(cash), 1012.5)
        add("DEMO", 7, in_cash=True)
        self.assertEqual(p.evaluate(cash), 1012.5)
        # The balance typed today already holds a payment from an earlier day.
        add("VOO", 30, date="2026-11-01")
        self.assertEqual(p.evaluate(cash), 1012.5)
        expect(card).to_contain_text("$49.50")
        after = p.evaluate("(()=>{const s=buildChartSeries(ld(HK,[]));return s[s.length-1].pnl})()")
        self.assertAlmostEqual(before, after)

        # Edit, then delete; the deletion is a tombstone that syncs.
        card.locator("[data-key]").filter(has_text="$12.50").click()
        expect(p.get_by_label("稅後實收金額")).to_have_value("12.5")
        p.get_by_label("稅後實收金額").fill("20")
        p.get_by_role("button", name="儲存", exact=True).click()
        self.assertEqual(p.evaluate(cash), 1020)
        p.once("dialog", lambda d: d.accept())
        card.locator("[data-key]").filter(has_text="$20.00").click()
        p.get_by_role("button", name="刪除這筆股息").click()
        self.assertEqual(p.evaluate(cash), 1000)
        self.assertEqual(p.evaluate("Object.values(S.pr).filter(e=>e&&e.voided).length"), 1)
        expect(card).to_contain_text("$37.00")
        self.assertTrue(card.evaluate("el => el.scrollWidth <= el.clientWidth"))
        for bad in ["amount:0", "amount:-1", "symbol:'<b>'", "cur:'EUR'", "date:'2026-02-31'"]:
            self.assertFalse(p.evaluate("""() => validAccountEntry({kind:'dividend',broker:'IBKR',cur:'USD',symbol:'A',
                amount:1,date:'2026-11-01',tm:'00:00',at:1,%s},'@account:x')""" % bad), bad)

    def test_benchmark_is_time_weighted_and_counts_dividends(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        # 1000 -> 1100, then 1000 added, then 2100 -> 2310: +21% however much was added.
        p.evaluate("""() => {
            const row=(d,cash,pnl)=>({d,u:1000+pnl,ci_u:1000,cash_u:cash,r:32,pnlBasis:'trades'});
            sv(HK,[row('2026-11-02',0,0),row('2026-11-03',0,100),row('2026-11-04',1000,100),row('2026-11-05',1000,310)]);
            S.pr={};S.cur='USD';S.chartRange='ALL';S.chartView='pnl';render();
        }""")
        rows = [["2026-10-30", 100], ["2026-11-02", 150], ["2026-11-04", 110], ["2026-11-05", 999]]
        asked = []

        def bench(route):
            asked.append(parse_qs(urlsplit(route.request.url).query))
            route.fulfill(json=dict(ok=True, rows=rows) if len(asked) > 1 else dict(ok=False))
        self.ctx.route("**/gas?action=bench*", bench)
        box = p.get_by_role("region", name="對照大盤")
        self.assertEqual(asked, [])
        box.get_by_role("button", name="VOO").click()
        expect(box).to_contain_text("需要 Apps Script v14.3")
        box.get_by_role("button", name="重試").click()
        expect(box).to_contain_text("+21.00%")
        expect(box).to_contain_text("+10.00%")
        expect(box).to_contain_text("+11.00 pp")
        self.assertEqual(asked[-1]["from"], ["2026-11-02"])
        self.assertTrue(box.evaluate("el => el.scrollWidth <= el.clientWidth"))
        p.evaluate("""S.pr={'@account:d':{kind:'dividend',broker:'IBKR',cur:'USD',symbol:'A',amount:50,
            date:'2026-11-03',tm:'00:00',at:1}};render()""")
        expect(box).to_contain_text("+26.50%")
        p.evaluate("var h=ld(HK,[]);h[0].u=0;h[0].ci_u=0;sv(HK,h);render()")
        expect(box).to_contain_text("無法比較")
        box.get_by_role("button", name="VOO").click()
        expect(box).not_to_contain_text("無法比較")

    def test_skins_show_the_same_figures_and_fit_the_screen(self):
        p = self.page
        self.assertIsNone(p.evaluate("document.documentElement.getAttribute('data-skin')"))
        expect(p.locator(".sk-hero")).to_have_count(0)
        net, today = (p.locator(s).inner_text() for s in (".port-val", ".today-val"))
        classic = p.locator("#app").inner_html()
        for name, tab in (("夜航", "rgb(255, 224, 138)"), ("帳本", "rgb(142, 168, 255)"), ("色塊", "rgb(246, 242, 253)")):
            self.menu("外觀")
            p.get_by_role("button", name=name, exact=True).click()
            p.get_by_role("button", name="完成", exact=True).click()
            self.assertEqual(p.locator(".port-val").inner_text(), net)
            self.assertEqual(p.locator(".today-val").inner_text().replace("−", "-"), today.replace("−", "-"))
            expect(p.locator(".nb.on")).to_have_css("color", tab)
            for area in ("body", "#app"):
                expect(p.locator(area)).to_have_css("background-color", "rgb(0, 0, 0)")
            for piece in (".perf-card", ".funding-strip", ".hold", ".cost-note"):
                expect(p.locator(piece).first).to_be_visible()
            for cur in ("TWD", "USD"):
                p.evaluate("cur=>{S.cur=cur;S.pr.DEMO.p=9876543;S.pr.DEMO.pc=9000000;render()}", cur)
                self.assertEqual(p.evaluate("""() => [...document.querySelectorAll('.sk-hero *,.sk-tiles *,.nav *')].filter(e=>{
                    const r=e.getBoundingClientRect(),a=document.querySelector('#app').getBoundingClientRect();
                    return r.width&&(r.left<a.left-1||r.right>a.right+1)}).map(e=>e.className+e.textContent)"""), [])
            p.evaluate("S.pr.DEMO.p=22;S.pr.DEMO.pc=21;S.cur='USD';render()")
        p.reload()
        self.assertEqual(p.evaluate("document.documentElement.getAttribute('data-skin')"), "blocks")
        p.locator(".sk-tile").first.click()
        expect(p.locator("#app")).to_contain_text("更新報價")
        p.evaluate("S.v='home';setSkin('classic');S.modal=null;render()")
        self.assertIsNone(p.evaluate("document.documentElement.getAttribute('data-skin')"))
        self.assertEqual(len(p.locator("#app").inner_html()) > len(classic) * .9, True)
        p.evaluate("setSkin('nope')")
        self.assertEqual(p.evaluate("S.skin"), "classic")

    def test_skins_handle_an_empty_book_and_missing_quotes(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        for skin in ("night", "paper", "blocks"):
            p.evaluate("s=>{S.pr={};setSkin(s)}", skin)
            expect(p.locator(".sk-hero")).to_contain_text("待報價")
            p.evaluate("S.hide=true;S.pr={DEMO:{p:22,pc:21}};render()")
            self.assertEqual(p.evaluate("""() => {const out=[],w=document.createTreeWalker(document.querySelector('.cnt'),4);
                while(w.nextNode()){const n=w.currentNode;if(/\\$\\s*\\d|[-+−▲▼]\\d/.test(n.data)&&n.parentElement.closest('.sk-hero,.sk-tree,.sk-tiles')&&!n.parentElement.closest('.blur'))out.push(n.data)}
                return out}"""), [])
            p.evaluate("S.hide=false;S._t=S.tr;S.tr=[];render()")
            expect(p.locator("#app")).to_contain_text("開始追蹤投資")
            self.assertNotIn("NaN", p.locator("#app").inner_text())
            p.evaluate("S.tr=S._t")

    def test_blocks_skin_lists_tiny_holdings_below_the_tree(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        draw = """values => {
            const slices=values.map((v,i)=>({s:'NAME'+i,v})),box=document.createElement('div');S.skin='blocks';
            box.className='cnt';box.innerHTML=skinHome({strip:'',options:'',perf:'',holdings:'',tail:''},{net:1,day:0,hasToday:true,dayPct:0,pendingToday:[],
                pendingStocks:[],rows:[],map:{NAME0:{pct:1.5}},slices,total:0,totalPct:0,cost:0,unreal:0,real:0});
            applySkin();document.querySelector('.scr').replaceChildren(box);
            return {tree:box.querySelectorAll('.sk-tile').length,rest:[...box.querySelectorAll('.sk-chip b')].map(e=>e.textContent),
                cut:[...box.querySelectorAll('.sk-tile b')].filter(e=>{const r=document.createRange();r.selectNodeContents(e);
                    return r.getBoundingClientRect().right>e.closest('.sk-tile').getBoundingClientRect().right-2}).map(e=>e.textContent)}}"""
        self.assertEqual(p.evaluate(draw, [35, 34, 24, 6, .4, .2]), dict(tree=4, rest=["NAME4", "NAME5"], cut=[]))
        self.assertEqual(p.evaluate(draw, [100]), dict(tree=1, rest=[], cut=[]))
        many = p.evaluate(draw, [30, 20, 15, 10, 8, 6, 5, 3, 2, 1])
        self.assertEqual(many["tree"] + len(many["rest"]), 10)
        self.assertEqual(many["cut"], [])

    def test_custom_benchmark_accepts_us_and_taiwan_symbols(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        self.assertEqual(p.evaluate("['qqq',' soxx ','BRK-B','^GSPC','0050','00881','006208.TW','6488.TWO','../x','a b','','7203.T','<b>'].map(benchSymbol)"),
                         ["QQQ", "SOXX", "BRK-B", "^GSPC", "0050.TW", "00881.TW", "006208.TW", "6488.TWO", "", "", "", "", ""])
        p.evaluate("""() => {const row=(d,pnl)=>({d,u:1000+pnl,ci_u:1000,cash_u:0,r:32,pnlBasis:'trades'});
            sv(HK,[row('2026-11-02',0),row('2026-11-03',50),row('2026-11-05',100)]);
            S.pr={};S.cur='USD';S.chartRange='ALL';render()}""")
        asked = []

        def bench(route):
            asked.append(parse_qs(urlsplit(route.request.url).query)["sym"][0])
            route.fulfill(json=dict(ok=True, rows=[["2026-10-30", 100], ["2026-11-02", 101], ["2026-11-04", 105]])
                          if asked[-1] != "ARKK" else dict(ok=False, e="unknown benchmark"))
        self.ctx.route("**/gas?action=bench*", bench)
        box = p.get_by_role("region", name="對照大盤")

        def own(symbol):
            if not box.get_by_label("自選大盤代號").count():
                box.get_by_role("button", name="自選").click()
            box.get_by_label("自選大盤代號").fill(symbol)
            box.get_by_role("button", name="比較").click()
        own("soxx")
        expect(box).to_contain_text("+5.00%")
        expect(box.get_by_role("img")).to_have_attribute("aria-label", "我的組合 10.00%，SOXX 5.00%")
        self.assertTrue(box.evaluate("el => el.scrollWidth <= el.clientWidth"))
        own("00881")
        expect(box).to_contain_text("台幣")
        self.assertEqual(asked, ["SOXX", "00881.TW"])
        self.assertIsNone(p.evaluate("localStorage.getItem('pt_bench_SOXX')"))
        own("ARKK")
        expect(box).to_contain_text("需要 Apps Script v14.3")

    def test_rent_page_reads_premiums_and_respects_covered_shares(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        # Expiries skip the Friday holiday, and the chance matches a hand-checked Black-Scholes case.
        self.assertEqual(p.evaluate("rentExpiries(Date.parse('2026-12-20T18:00:00Z'),3)"),
                         ["2026-12-24", "2026-12-31", "2027-01-08"])
        self.assertAlmostEqual(p.evaluate("bsPrice('C',100,100,1,.2,.05)"), 10.4506, places=3)
        self.assertAlmostEqual(p.evaluate("bsPrice('P',100,100,1,.2,.05)"), 5.5735, places=3)
        self.assertAlmostEqual(p.evaluate("rentChance('C',100,110,365,bsPrice('C',100,110,1,.3,.04))"), .3687, places=3)
        self.assertEqual(p.evaluate("rentStrikes(28.67,'C').slice(0,3).concat(rentStrikes(386.75,'P').slice(0,2),rentStrikes(2.83,'C'))"),
                         [29, 30, 31, 385, 380, 3, 3.5, 4])
        p.evaluate("""() => {const row=(id,s,action,qty,price,date,more)=>Object.assign({id,symbol:s,action,qty,price,date,tm:'10:00',cur:'USD',type:'stock',broker:'IBKR',fee:0},more);
            S.tr=[row('a','RENT','buy',250,30,'2026-09-01'),row('b','SOLO','buy',99,10,'2026-09-01'),row('c','FAR','buy',300,10,'2026-09-01',{broker:'CATHAY'}),
              row('d','OPT:RENT:2026-10-16:C:35:100','sell',1,2,'2026-10-01',{type:'option',effect:'open',fee:1}),
              row('e','OPT:RENT:2026-10-16:C:35:100','buy',1,.5,'2026-10-09',{type:'option',effect:'close',fee:1}),
              row('f','OPT:RENT:2026-12-18:C:35:100','sell',1,1,'2026-11-10',{type:'option',effect:'open',fee:1})];
            S.pr={RENT:{p:25,pc:25},SOLO:{p:10,pc:10},FAR:{p:10,pc:10}};render()}""")
        asked = []

        def quotes(route):
            asked.extend(parse_qs(urlsplit(route.request.url).query)["syms"][0].split(","))
            now = 1795109025  # the fixed clock
            route.fulfill(json=dict(ok=True, q={"RENT261127C00028000": dict(p=.4, ts=now - 3600, src="meta"),
                                                "RENT261127C00031000": dict(p=.1, ts=now - 9 * 86400, src="meta")}))
        self.ctx.route("**/gas?action=quotes*", quotes)
        self.menu("收租試算")
        app = p.locator("#app")
        expect(app).to_contain_text("US$148.00")
        expect(app).to_contain_text("最多可賣 1 口")
        self.assertEqual(p.locator(".bench-row").first.locator("button").all_inner_texts(), ["RENT"])
        p.get_by_role("group", name="到期日").get_by_role("button", name="11/27").click()
        p.get_by_role("button", name="查權利金").click()
        rows = p.locator(".rent-table tbody tr")
        expect(rows).to_have_count(2)
        self.assertTrue(all(s.startswith("RENT261127C000") for s in asked), asked)
        expect(rows.nth(0)).to_contain_text("$40")
        expect(rows.nth(1)).to_contain_text("舊價")
        rows.nth(0).get_by_role("button").click()
        pick = p.get_by_role("region", name="完整試算")
        expect(pick).to_contain_text("US$40.00")
        expect(pick).to_contain_text("−US$160.00")
        expect(pick).to_contain_text("履約價低於你的均價")
        expect(pick.get_by_role("button", name="加一口")).to_be_disabled()
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        p.evaluate("S.hide=true;render()")
        self.assertEqual(p.locator(".rent-table .pick .sr .blur").count(), 3)

    def test_history_keeps_the_first_row_after_a_year(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        first, count = p.evaluate("""() => {
            const out=[];for(let i=500;i>0;i--)out.push({d:dayShift(localDate(),-i),u:1000+i,ci_u:1000,r:32,pnlBasis:'trades'});
            sv(HK,out);snapHistory(true);const h=ld(HK,[]);return [h[0].d===out[0].d,h.length];
        }""")
        self.assertEqual((first, count), (True, 501))

    def test_estimated_return_uses_combined_net_equity_on_same_date(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("""() => {
            sv(HK,[{d:'2026-02-10',u:600,ci_u:400,r:32},
                   {d:'2026-11-20',u:750,ci_u:450,ext_u:400,cash_u:50,db_u:100,r:32}]);
            S.cur='USD'; S.chartView='pnl'; S.chartRange='YTD'; render();
        }""")
        card = p.locator(".perf-card")
        summary = card.locator("summary")
        expect(summary).to_have_text("估算報酬率 +16.67%")
        summary.click()
        expect(card.locator("details")).to_contain_text("2026-02-10 合計淨值 $600.00（前期本金加前期損益）")
        self.assertTrue(card.evaluate("el => el.scrollWidth <= el.clientWidth"))
        p.evaluate("S.cur='TWD'; render()")
        expect(summary).to_have_text("估算報酬率 +16.67%")
        summary.click()
        expect(card.locator("details")).to_contain_text("合計淨值 NT$19,200")
        card.get_by_role("button", name="ALL", exact=True).click()
        expect(summary).to_have_count(0)
        card.get_by_role("button", name="YTD", exact=True).click()
        p.evaluate("var h=ld(HK,[]); h[1].valuationPending=true; sv(HK,h); render()")
        expect(card).to_contain_text("期末持倉尚待估值")
        expect(summary).to_have_count(0)
        p.evaluate("var h=ld(HK,[]); delete h[1].valuationPending; h[0].db_u=700; sv(HK,h); render()")
        expect(card).to_contain_text("估算本金須大於零")
        expect(summary).to_have_count(0)

    def test_custom_pnl_return_uses_requested_dates_and_endpoint_equity(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("""sv(HK,[{d:'2026-02-02',u:1050,ci_u:1000},{d:'2026-03-02',u:1200,ci_u:1000},
            {d:'2026-06-02',u:1300,ci_u:1000,ext_u:300},{d:'2026-11-19',u:1850,ci_u:1500}]);
            S.cur='USD';setChartView('pnl')""")
        card = p.locator(".perf-card")
        card.get_by_role("button", name="自訂").click()
        end = card.get_by_label("結束日期")
        start = card.get_by_label("開始日期")
        end.fill("2026-06-30")
        end.blur()
        expect(card).to_contain_text("2026-02-02 至 2026-06-02")
        start.fill("2026-03-01")
        start.blur()
        expect(card).to_contain_text("2026-03-02 至 2026-06-02")
        expect(card.locator("summary")).to_have_text("估算報酬率 +8.33%")
        expect(card.locator(".perf-chg-val")).to_have_text("+$100.00")
        self.assertTrue(card.evaluate("el => el.scrollWidth <= el.clientWidth"))
        start.fill("2026-07-01")
        start.blur()
        expect(card).to_contain_text("開始日期須早於或等於結束日期")
        end.fill("")
        end.blur()
        expect(card).to_contain_text("需要至少 2 天數據")
        expect(card.locator("summary")).to_have_count(0)

    def test_premarket_uses_regular_close_across_quote_sources(self):
        p = self.page
        self.empty_custom_book()
        p.clock.set_fixed_time("2026-12-08T08:30:00-05:00")
        p.evaluate("""() => {
            S.cur='USD';
            S.tr=[{id:'pos',symbol:'TEST',type:'stock',action:'buy',qty:100,price:250,
                date:'2026-11-01',cur:'USD'}];
            const ts=Date.now()/1000-30;
            S.pr={TEST:{p:301,pc:340,rp:300,sess:'pre',qt:ts,at:Date.now(),src:'bar'}};
            fetchRate=async()=>null;
            batchQuotes=async()=>({});
            fetchOne=async()=>({p:301,pc:340,t:ts+1});render();
        }""")
        hero = p.locator(".today-card")
        expect(hero.locator(".today-val")).to_have_text("+$100.00")
        p.evaluate("fetchPrices(false)")
        p.wait_for_function("!S.pBusy && S.pr.TEST.src==='fh'")
        expect(hero.locator(".today-val")).to_have_text("+$100.00")
        p.locator(".hold").filter(has_text="TEST").click()
        expect(p.locator("#app")).to_contain_text("+$1.00 (+0.33%)")
        p.evaluate("""S.v='home';S.pr.TEST={p:300,pc:340,qt:Date.parse('2026-12-07T16:00:00-05:00')/1000,
              src:'fh',at:Date.now()};render()""")
        expect(hero.locator(".today-val")).to_have_text("待報價")
        p.clock.set_fixed_time("2026-12-08T10:00:00-05:00")
        p.evaluate("""S.pr.TEST={p:303,pc:300,rp:303,sess:'regular',qt:Date.now()/1000,at:Date.now()};render()""")
        expect(hero.locator(".today-val")).to_have_text("+$300.00")

    def test_premarket_falls_back_when_the_batch_still_serves_yesterday(self):
        p = self.page
        self.empty_custom_book()
        p.clock.set_fixed_time("2026-12-24T08:55:00-05:00")
        requests = []
        state = dict(market="PRE", fields=dict(preMarketPrice=307, preMarketTime=1798120440))

        def gas(route):
            query = parse_qs(urlsplit(route.request.url).query)
            action = query.get("action", [""])[0]
            requests.append((action, query.get("sym", query.get("syms", [""]))[0]))
            if action == "quotes":
                old = 1798074000  # 2026-12-23 20:00 ET
                return route.fulfill(json={"ok": True, "q": {
                    "TEST": dict(p=299, rp=300, prev=290, sess=state["market"].lower(), ts=old, src="bar")}})
            if action == "probe":
                return route.fulfill(json={"ok": True, "marketState": state["market"], "regularMarketPrice": 300,
                                           "regularMarketPreviousClose": 290, "sessionFields": state["fields"]})
            return route.fulfill(json={"ok": False})
        self.ctx.route("**/gas?action=quotes*", gas)
        self.ctx.route("**/gas?action=probe*", gas)
        p.evaluate("""() => {
            S.cur='USD';fetchRate=async()=>null;fetchOne=async()=>null;S.pr={};
            S.tr=[{id:'pos',symbol:'TEST',type:'stock',action:'buy',qty:100,price:250,date:'2026-11-01',cur:'USD'}];
            S.pr={TEST:{p:302,pc:290,rp:300,sess:'overnight',src:'y-night',at:Date.now()-18e6,
              qt:Date.parse('2026-12-24T03:55:00-05:00')/1000}};S.lastUp=new Date();render();
        }""")
        status = p.locator(".pst")
        expect(status).to_contain_text("報價 5 小時前")
        p.evaluate("fetchPrices(false)")
        p.wait_for_function("!S.pBusy && S.pr.TEST.p===307")
        expect(status).to_contain_text("報價 即時")
        expect(status).to_contain_text("盤前")
        # Against yesterday's regular close, not the close before it.
        expect(p.locator(".today-card .today-val")).to_have_text("+$700.00")

        # No premarket trade yet: keep the held price and do not ask again on the next poll.
        state["fields"] = {}
        p.evaluate("S.pr.TEST={...S.pr.TEST,p:302,qt:S.pr.TEST.qt-900};fetchPrices(false)")
        p.wait_for_function("!S.pBusy")
        self.assertEqual(p.evaluate("S.pr.TEST.p"), 302)
        requests.clear()
        p.clock.set_fixed_time("2026-12-24T08:57:00-05:00")
        p.evaluate("fetchPrices(true)")
        p.wait_for_function("!S.pBusy")
        self.assertEqual([r for r in requests if r[0] == "probe"], [])

        # A quote from an earlier day is never accepted.
        state["fields"] = dict(preMarketPrice=280, preMarketTime=1798074000)
        p.evaluate("fetchPrices(false)")
        p.wait_for_function("!S.pBusy")
        self.assertEqual(p.evaluate("S.pr.TEST.p"), 302)

    def test_us_market_calendar(self):
        p = self.page
        found = p.evaluate("""() => [2026,2027,2028].map(y => {
            const closed=[],early=[];
            for(let t=new Date(Date.UTC(y,0,1));t.getUTCFullYear()===y;t=new Date(+t+86400000)){
              const d=t.toISOString().slice(5,10);
              if(usHoliday(t)&&t.getUTCDay()%6)closed.push(d);if(usEarlyClose(t))early.push(d);
            }
            return [closed.join(' '),early.join(' ')];
        })""")
        self.assertEqual(found, [
            ["01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25", "11-27 12-24"],
            ["01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24", "11-26"],
            ["01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25", "07-03 11-24"]])

    def test_holiday_keeps_the_last_quote_and_its_day_change(self):
        p = self.page
        self.empty_custom_book()
        p.evaluate("""() => {
            S.cur='USD';fetchRate=async()=>null;fetchOne=async()=>null;batchQuotes=async()=>({});
            S.tr=[{id:'pos',symbol:'TEST',type:'stock',action:'buy',qty:100,price:250,date:'2026-11-01',cur:'USD'},
              {id:'late',symbol:'TEST',type:'stock',action:'buy',qty:10,price:306,date:'2026-12-25',tm:'04:00',cur:'USD'}];
            S.pr={TEST:{p:307,pc:300,rp:305,sess:'post',src:'bar',at:Date.parse('2026-12-24T16:59:30-05:00'),
              qt:Date.parse('2026-12-24T16:59:00-05:00')/1000}};S.lastUp=new Date();S.lastFail=null;
        }""")
        value = p.locator(".today-card .today-val")
        status = p.locator(".pst")
        # After the early close, Christmas Eve night, Christmas Day, the weekend.
        for clock in ("2026-12-24T18:30:00-05:00", "2026-12-24T20:15:00-05:00", "2026-12-25T03:00:00-05:00",
                      "2026-12-25T08:00:00-05:00", "2026-12-25T12:00:00-05:00", "2026-12-26T12:00:00-05:00"):
            p.clock.set_fixed_time(clock)
            p.evaluate("render()")
            expect(value).to_have_text("+$710.00")
            expect(status).to_contain_text("美股休市")
            expect(status).not_to_contain_text("⚠")
        # The next session starts on Sunday night and waits for its own quote again.
        p.clock.set_fixed_time("2026-12-27T20:30:00-05:00")
        p.evaluate("render()")
        expect(value).to_have_text("待報價")
        expect(status).not_to_contain_text("美股休市")
        # Monday's change starts from the Christmas Eve 13:00 close; the share bought at 15:00 ET came later.
        p.clock.set_fixed_time("2026-12-28T10:00:00-05:00")
        p.evaluate("S.pr.TEST={p:310,pc:305,rp:310,sess:'regular',qt:Date.now()/1000,at:Date.now(),src:'meta'};render()")
        expect(value).to_have_text("+$540.00")

    def test_today_sparkline_counts_holdings_outside_the_ledger(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("""() => {
            window.sparkValues=null;const draw=sparkline;
            sparkline=(series,...rest)=>{sparkValues=series.map(x=>x.v);return draw(series,...rest)};
            sv(HK,[{d:'2026-11-16',u:1000,ci_u:900},{d:'2026-11-17',u:480,ext_u:530,ci_u:430},
              {d:'2026-11-18',u:300,ci_u:900,valuationPending:true},{d:'2026-11-19',u:1020,ci_u:900}]);
            S.cur='USD';S.v='home';render();
        }""")
        self.assertEqual(p.evaluate("sparkValues"), [1000, 1010, 1020])

    def test_annual_opening_rollover_manual_override_and_cash_flows(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("""() => {
            sv(HK,[{d:'2026-02-10',u:600,ci_u:400},{d:'2026-11-19',u:720,ci_u:420}]);
            S.cur='USD'; S.chartRange='YTD'; setChartView('pnl');
        }""")
        card = p.locator(".perf-card")
        expect(card).to_contain_text("2027 年初起始本金")
        original_rate = card.locator("summary").inner_text()
        card.get_by_role("button", name="年度結算").click()
        expect(p.get_by_label("結算年度")).to_have_value("2027")
        expect(p.get_by_label("結算年度").locator("option", has_text="2026")).to_have_count(0)
        expect(p.locator("form")).to_contain_text("2026-12-31")
        p.get_by_label("年初起始本金（USD）").fill("500")
        p.get_by_role("button", name="儲存", exact=True).click()
        expect(card).to_contain_text("US$500.00")
        expect(card.locator("summary")).to_have_text(original_rate)
        self.assertIsNone(p.evaluate("yearRecord('yearCapital',2026)"))
        card.get_by_role("button", name="年度結算").click()
        p.get_by_label("年初起始本金（USD）").fill("")
        p.get_by_role("button", name="儲存", exact=True).click()
        p.wait_for_function("S.synced && !S.syncing && !S._syT")
        p.clock.set_fixed_time("2027-11-20T01:23:45+08:00")
        p.evaluate("""() => {
            const base={u:700,t:3200,r:32,ext_u:200,ext_t:0,db_u:50,db_t:0,cash_u:50,cash_t:0,pnlBasis:'trades'};
            applyMerged({tr:S.tr,pr:S.pr,hist:[{...base,d:'2026-12-31'},
                {...base,d:'2027-11-19',u:1100},{...base,d:'2027-12-31',u:2000}]});
            S.cur='TWD'; S.chartRange='YTD'; setChartView('pnl');
        }""")
        button = p.get_by_role("button", name="年度結算", exact=True)
        button.click()
        opening = p.get_by_label("年初起始本金（USD）")
        flow = p.get_by_label("本年累計淨入金（USD）")
        result = p.get_by_role("region", name="年度結算明細")
        year = p.get_by_label("結算年度")
        expect(result).to_contain_text("US$1,000.00")
        expect(result).to_contain_text("2027-11-19 合計淨值")
        expect(result).not_to_contain_text("本年損益")
        flow.fill("200")
        expect(result).to_contain_text("本年損益US$200.00")
        expect(result).to_contain_text("16.67%")
        opening.fill("1200")
        flow.fill("-100")
        expect(result).to_contain_text("本年損益US$300.00")
        p.get_by_role("button", name="儲存", exact=True).click()
        button.click()
        expect(opening).to_have_value("1200")
        year.select_option("2028")
        expect(opening).to_have_value("")
        expect(result).to_contain_text("待填寫")
        expect(flow).to_have_value("")
        year.select_option("2027")
        expect(flow).to_have_value("-100")
        self.assertTrue(result.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertTrue(p.evaluate("""() => {
            const b=parseImport(JSON.stringify(backupData()));
            return b.accounts[yearKey('yearCapital',2027)].amount===1200 &&
                b.accounts[yearKey('yearClose',2026)].amount===1000 &&
                !accountEvents(S.pr).some(e=>e.kind==='yearCapital'||e.kind==='yearClose');
        }"""))
        p.wait_for_function("S.synced && !S.syncing && !S._syT")
        p.reload()
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("S.chartRange='YTD'; setChartView('pnl')")
        button.click()
        expect(opening).to_have_value("1200")
        opening.fill("")
        flow.fill("0")
        p.get_by_role("button", name="儲存", exact=True).click()
        self.assertIsNone(p.evaluate("yearRecord('yearCapital',2027).amount"))
        self.assertEqual(p.evaluate("yearRecord('yearCapital',2027).flow"), 0)
        p.evaluate("""const h=ld(HK,[]).filter(x=>x.d!=='2026-12-31' && x.d!==localDate());
            h.push({d:localDate(),u:900,valuationPending:true});sv(HK,h)""")
        button.click()
        expect(result).to_contain_text("US$1,000.00")
        expect(result).to_contain_text("待完整估值")
        expect(result).not_to_contain_text("本年損益")

    def test_carry_in_books_prior_year_and_nets_later_sales(self):
        p = self.page
        self.empty_custom_book()
        p.evaluate("""() => {
            storeTrades([
                {id:'open',symbol:'DEMO',type:'stock',action:'buy',qty:10,price:100,date:'2026-02-01',cur:'USD'},
                {id:'late',symbol:'DEMO',type:'stock',action:'buy',qty:10,price:150,date:'2026-03-01',cur:'USD'},
                {id:'s1',symbol:'DEMO',type:'stock',action:'sell',qty:10,price:160,date:'2026-04-01',cur:'USD'}]);
            sv(HK,[{d:'2026-02-01',u:1500,ci_u:1000},{d:'2026-11-19',u:1400,ci_u:1250}]);
            S.cur='USD'; S.chartRange='YTD'; setChartView('pnl');
        }""")
        card = p.locator(".perf-card")
        years = card.get_by_role("region", name="年度淨損益")
        expect(years).to_contain_text("2026-02-01 記帳起點已有累積淨損益 +$500.00，可設定為 2025 期初帶入")
        expect(years).to_contain_text("2026 02-01 起-$350.00 (-23.33%)")
        years.get_by_role("button", name="設定 2025 期初帶入").click()
        form = p.locator("form")
        expect(form).to_contain_text("DEMO · 10 股 @ $100.00 · 2026-02-01")
        expect(form.locator("input[data-lot='late']")).to_have_count(0)
        form.locator("input[data-lot='open']").fill("500")
        result = p.get_by_role("region", name="期初帶入合計")
        expect(result).to_contain_text("帶入合計US$500.00")
        expect(result).to_contain_text("與起點相符")
        expect(result).to_contain_text("估算報酬率+50.00%")
        self.assertTrue(result.evaluate("el => el.scrollWidth <= el.clientWidth"))
        p.get_by_role("button", name="儲存", exact=True).click()
        expect(years).to_contain_text("2026 年初至今-$350.00 (-23.33%)")
        expect(years).to_contain_text("2025 期初帶入 · 修改 ›+$500.00 (+50.00%)")
        edit = years.get_by_role("button", name="修改 2025 期初帶入")
        expect(edit).to_have_count(1)
        edit.click()
        expect(p.locator("input[data-lot='open']")).to_have_value("500")
        p.get_by_role("button", name="返回").click()
        expect(years).to_contain_text("2025 期初帶入 · 修改 ›+$500.00 (+50.00%)")
        expect(years.get_by_role("button", name="設定 2025 期初帶入")).to_have_count(0)
        expect(years).to_contain_text("期初本金$1,500.00")
        expect(years).to_contain_text("期初本金$1,000.00")
        expect(years.locator(".year-total")).to_contain_text("合計 2025 起+$150.00")
        self.assertEqual(p.evaluate("getChartData('YTD').map(x=>x.v)"), [0, -350])
        expect(card.locator(".perf-header")).to_contain_text("−$350.00")
        expect(card.locator(".perf-header")).not_to_contain_text("累積淨損益")
        card.get_by_role("button", name="ALL", exact=True).click()
        expect(card.locator(".perf-header")).to_contain_text("2025 起累積淨損益$150.00")
        card.get_by_role("button", name="YTD", exact=True).click()
        p.evaluate("S.hide=true;render()")
        expect(years.locator(".blur")).to_have_count(5)
        expect(years.locator(".year-row small").filter(has_text="%").first).to_have_text("(-23.33%)")
        self.assertEqual(card.locator("summary .blur").count(), 0)
        p.evaluate("S.hide=false;render()")
        self.assertTrue(years.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertTrue(p.evaluate("""() => {
            const key=yearKey('carryIn',2025),ok=validAccountEntry;
            const item={symbol:'DEMO',lot:'open',amount:1};
            const b=parseImport(JSON.stringify(backupData()));
            return b.accounts[key].items[0].amount===500 && !accountEvents(S.pr).some(e=>e.kind==='carryIn') &&
                ok({kind:'carryIn',year:2025,at:1,items:[item]},key) &&
                !ok({kind:'carryIn',year:2025,at:1,items:[item,item]},key) &&
                !ok({kind:'carryIn',year:2025,at:1,items:[]},key) &&
                !ok({kind:'carryIn',year:2024,at:1,items:[item]},key);
        }"""))

        p.evaluate("set({v:'closed'})")
        total = p.locator(".card").filter(has_text="已實現盈虧合計")
        expect(total).to_contain_text("+$600.00")
        expect(p.locator("#app")).to_contain_text("交易統計 · 1 筆")
        expect(p.locator("#app")).to_contain_text("2025 期初帶入")
        expect(p.locator("#app")).to_contain_text("已扣除當年列入的 $250.00")
        p.locator("select.inp").first.select_option("y2025")
        expect(total).to_contain_text("+$500.00")
        expect(p.locator(".hold")).to_have_count(1)
        expect(p.locator(".hold")).to_contain_text("2025 期初帶入 · 10 股 @ $100.00")
        expect(p.locator(".hold")).to_contain_text("+50.00%")
        p.locator("select.inp").first.select_option("ytd")
        expect(total).to_contain_text("+$100.00")
        p.locator(".hold").first.click()
        app = p.locator("#app")
        expect(app).to_contain_text("原始實現損益+$350.00")
        expect(app).to_contain_text("扣除 2025 期初帶入-$250.00")
        expect(app).to_contain_text("實現損益（2026 年起）+$100.00")
        expect(app).to_contain_text("計算成本$1,500.00")
        expect(app).not_to_contain_text("年化報酬")
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= innerWidth"))

        p.evaluate("S.clF.r='y2025';S.clIdx=null;set({v:'closed'})")
        p.locator(".hold").first.click()
        expect(app).to_contain_text("2025 年度損益+$500.00")
        expect(app).to_contain_text("每股帶入+$50.00")
        p.get_by_role("button", name="修改 2025 期初帶入").click()
        expect(p.locator("input[data-lot='open']")).to_have_value("500")
        p.once("dialog", lambda dialog: dialog.accept())
        p.get_by_role("button", name="移除 2025 期初帶入").click()
        expect(p.locator(".section-label").filter(has_text="CLOSED")).to_contain_text("(0/1)")
        p.locator("select.inp").first.select_option("all")
        expect(total).to_contain_text("+$350.00")
        self.assertIsNone(p.evaluate("yearRecord('carryIn',2025)"))
        self.assertEqual(p.evaluate("S.pr[yearKey('carryIn',2025)].voided"), True)

    def test_cathay_card_hidden_by_default_and_cash_at_bottom(self):
        p = self.page
        self.empty_custom_book()
        p.evaluate("localStorage.removeItem('pt_ct_open');render()")
        self.set_wallet(3000)
        toggle = p.locator(".ct-toggle")
        expect(p.get_by_role("region", name="國泰複委託持倉")).to_have_count(0)
        toggle.get_by_role("button", name="▼ 展開").click()
        p.get_by_role("button", name="＋ 新增持股").click()
        p.get_by_label("股票代號").fill("PASSIVE")
        p.get_by_label("股數", exact=True).fill("10")
        p.locator(".ct-valuation summary").click()
        p.get_by_label("每股現價").fill("50")
        p.get_by_role("button", name="儲存", exact=True).click()
        toggle.get_by_role("button", name="▲ 收起").click()
        expect(p.get_by_role("region", name="國泰複委託持倉")).to_have_count(0)
        expect(toggle).to_contain_text("國泰複委託 (1)")
        expect(p.locator(".port-val")).to_have_text("$3,500.00")
        expect(p.locator(".hold-manual")).to_contain_text("10 股")
        order = p.evaluate("""(() => {
            const nodes = [...document.querySelectorAll('.hold, .ct-toggle, [aria-label="現金持倉"]')];
            return nodes.map(n => n.matches('.hold') ? 'hold' : n.matches('.ct-toggle') ? 'toggle' : 'cash');
        })()""")
        self.assertEqual(order[-1], "cash")
        self.assertLess(order.index("hold"), order.index("toggle"))
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.reload()
        expect(p.get_by_role("region", name="國泰複委託持倉")).to_have_count(0)
        if os.getenv("SHOT"):
            p.locator('[aria-label="現金持倉"]').scroll_into_view_if_needed()
            p.screenshot(path=os.getenv("SHOT"))

    def test_simple_wallet_margin_purchase_sale_and_correction(self):
        p = self.page
        self.empty_custom_book()
        self.set_wallet(3000)
        cash = p.get_by_role("region", name="現金持倉").locator("[data-cash]")
        expect(cash).to_have_text("US$3,000.00")
        expect(p.locator(".alloc-row")).to_have_count(0)
        p.locator(".fab").click()
        expect(p.get_by_label("交易券商")).to_have_count(0)
        p.locator("#f_s").fill("SAMPLE")
        p.locator("#f_p").fill("100")
        p.locator("#f_q").fill("100")
        p.get_by_role("button", name="📈 融資").click()
        expect(p.get_by_label("這筆融資比例")).to_have_value("100")
        p.locator("#f_fe").fill("0")
        p.locator("#sbtn").click()
        p.locator(".nb").filter(has_text="總覽").click()
        expect(cash).to_have_text("−US$7,000.00")
        expect(p.locator(".funding-strip")).to_contain_text("3.33 倍")
        expect(p.locator(".port-val")).to_have_text("$3,000.00")
        p.evaluate("S.pr.SAMPLE={p:100};saveLocal();render()")
        expect(p.locator(".alloc-row").filter(has_text="現金")).to_have_count(0)
        p.get_by_role("button", name="＋ 新增持股").click()
        self.assertEqual(p.locator("form.asset-form input:not([type=checkbox])").count(), 3)
        p.get_by_label("股票代號").fill("PASSIVE")
        p.get_by_label("股數", exact=True).fill("10")
        expect(p.get_by_label("每股現價")).to_be_hidden()
        p.locator(".ct-valuation summary").click()
        p.get_by_label("每股現價").fill("50")
        expect(p.locator("#ct_value")).to_have_text("US$500.00")
        p.get_by_label("每股現價").blur()
        p.get_by_role("button", name="儲存", exact=True).click()
        expect(p.locator(".port-val")).to_have_text("$3,500.00")
        expect(cash).to_have_text("−US$7,000.00")
        expect(p.locator(".ct-row")).not_to_contain_text("US$")
        p.get_by_role("button",name="展開現價與持倉價值").click()
        expect(p.locator(".ct-row")).to_contain_text("US$500.00")
        p.get_by_role("button",name="收合現價與持倉價值").click()
        expect(p.locator(".alloc-row").filter(has_text="PASSIVE")).to_contain_text("4.76%")
        expect(p.locator(".hold-manual")).to_contain_text("10 股")
        risks = p.evaluate("financeTotals(calc())")
        self.assertAlmostEqual(risks["ibLev"], 10000/3000)
        self.assertAlmostEqual(risks["totalLev"], 1+7000/3500)
        self.assertEqual(risks["ibDebt"], 7000)
        self.assertEqual(p.evaluate("[S.tr.length,buildChartSeries(ld(HK,[])).at(-1).eq,buildChartSeries(ld(HK,[])).at(-1).pnl]"), [1,3500,0])
        self.set_wallet(-6500)
        p.evaluate("quickTrade('SAMPLE','sell')")
        p.locator("#f_p").fill("110")
        p.locator("#f_q").fill("10")
        p.locator("#f_fe").fill("1")
        p.locator("#sbtn").click()
        p.locator(".nb").filter(has_text="總覽").click()
        expect(cash).to_have_text("−US$5,401.00")
        p.wait_for_function("!S._syT && !S.syncing && !S.pBusy", timeout=20000)
        p.reload()
        expect(cash).to_have_text("−US$5,401.00")
        expect(p.locator(".ct-row")).to_contain_text("PASSIVE")

    def test_simple_cathay_separates_existing_shares_without_fake_trades(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        before = p.evaluate("JSON.stringify(S.tr)")
        p.get_by_role("button", name="＋ 新增持股").click()
        p.locator("#ct_symbol").fill("DEMO")
        p.locator("#ct_qty").fill("1.5")
        p.locator(".ct-valuation summary").click()
        p.locator("#ct_price").fill("24")
        expect(p.locator("#ct_include")).to_be_checked()
        p.get_by_role("button", name="儲存", exact=True).click()
        self.assertEqual(p.evaluate("JSON.stringify(S.tr)"), before)
        def book():
            return p.evaluate("""() => {const pf=calc(),f=financeTotals(pf);return [pf.op[0].q,
              pf.op[0].c,pf.cathay.map(x=>[x.qty,x.price]),pf.cl[0].pnl,f.ibEquity,f.totalEquity]}""")
        self.assertEqual(book(), [1.5,21,[[1.5,24]],9,33,69])
        expect(p.locator(".hold .hold-prices").first).to_contain_text("3 股")
        expect(p.locator(".alloc-row")).to_have_count(1)
        expect(p.locator(".alloc-row")).to_contain_text("$69.00")
        self.assertEqual(p.evaluate("buildChartSeries(ld(HK,[])).at(-1).pnl"),33)
        p.locator(".ct-row").click()
        p.get_by_label("股數", exact=True).fill("2")
        p.locator(".ct-valuation summary").click()
        p.get_by_label("每股現價").fill("25")
        p.get_by_role("button", name="儲存", exact=True).click()
        self.assertEqual(book(), [1.5,21,[[2,25]],9,33,83])
        expect(p.locator(".hold .hold-prices").first).to_contain_text("3.5 股")
        self.assertEqual(p.evaluate("buildChartSeries(ld(HK,[])).at(-1).pnl"),33)
        p.evaluate("quickTrade('DEMO','sell')")
        p.locator("#f_t").fill("")
        self.assertEqual(p.evaluate("openQty('DEMO')"), 1.5)
        p.locator("#f_p").fill("20")
        p.locator("#f_q").fill("1")
        p.locator("#f_fe").fill("0")
        p.locator("#sbtn").click()
        self.assertEqual(p.evaluate("[calc().op[0].q,calc().cl.at(-1).pnl,calc().cathay[0].qty]"), [.5,6,2])
        p.locator(".nb").filter(has_text="總覽").click()
        p.locator(".ct-row").click()
        p.once("dialog",lambda dialog:dialog.accept())
        p.get_by_role("button",name="移除這檔國泰持股").click()
        expect(p.locator(".ct-row")).to_have_count(0)
        self.assertEqual(p.evaluate("calc().op[0].q"), .5)

    def test_cross_broker_reallocation_keeps_combined_shares_and_value(self):
        self.empty_custom_book()
        p = self.page
        p.evaluate("""() => {
            for(const [symbol,total,oldQty,newQty,price] of [
                ['ONE',440,223,352,10],['TWO',374,374,274,20]]){
                const id='buy'+symbol;
                S.tr.push({id,symbol,type:'stock',action:'buy',cur:'USD',qty:total,price,date:'2026-01-01'});
                S.pr[symbol]={p:price,at:10};
                const split={kind:'split',symbol,cur:'USD',date:'2026-02-01',tm:'12:00',
                             at:20,seen:[],lots:[{id,qty:oldQty}]};
                S.pr[cathayKey(symbol)]={kind:'cathay',symbol,cur:'USD',date:'2026-11-19',tm:'12:00',
                                          qty:newQty,at:30,split};
            }
            saveLocal();render();
        }""")
        before = p.evaluate("JSON.stringify(S.tr)")
        def shares():
            return p.evaluate("""() => calc().holdings.map(row=>[row.q,row.cathay.qty,row.value])""")
        self.assertEqual(shares(), [[569,352,5690],[274,274,5480]])
        for sym in ["ONE", "TWO"]:
            p.locator(".ct-row").filter(has_text=sym).click()
            p.get_by_label("依成交總股數分配", exact=False).check()
            p.get_by_role("button", name="儲存", exact=True).click()
        self.assertEqual(shares(), [[440,352,4400],[374,274,7480]])
        self.assertEqual(p.evaluate("calc().op.map(x=>x.q)"), [88,100])
        expect(p.locator(".alloc-row").filter(has_text="ONE")).to_contain_text("37.04%")
        expect(p.locator(".alloc-row").filter(has_text="TWO")).to_contain_text("62.96%")
        self.assertEqual(p.evaluate("JSON.stringify(S.tr)"), before)
        self.assertTrue(p.evaluate("!!parseImport(JSON.stringify(backupData()))"))
        p.locator(".ct-row").filter(has_text="TWO").click()
        expect(p.get_by_label("依成交總股數分配", exact=False)).to_be_checked()
        p.get_by_role("button", name="儲存", exact=True).click()
        self.assertEqual(p.evaluate("S.pr[cathayKey('TWO')].moves.length"), 1)
        p.evaluate("""S.tr.push({...S.tr[1],id:'sale',action:'sell',qty:90,date:localDate(),tm:'23:00'});
            saveLocal();render()""")
        self.assertEqual(p.evaluate("[calc().op[1].q,calc().cl[0].um,calc().holdings[1].q]"), [10,0,284])

    def test_simple_explicit_additional_cathay_and_margin_percentage(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.get_by_role("button",name="＋ 新增持股").click()
        p.locator("#ct_symbol").fill("DEMO")
        p.locator("#ct_qty").fill("2")
        p.locator(".ct-valuation summary").click()
        p.locator("#ct_price").fill("15")
        p.locator("#ct_include").uncheck()
        p.get_by_role("button",name="儲存",exact=True).click()
        self.assertEqual(p.evaluate("[calc().op[0].q,financeTotals(calc()).totalEquity]"), [3,96])
        p.locator(".hold").filter(has_text="DEMO").click()
        p.get_by_role("button",name="調整融資比例").click()
        p.locator("#fund_pct").fill("25")
        p.get_by_role("button",name="儲存",exact=True).click()
        self.assertEqual(p.evaluate("[calc().op[0].db,calc().op[0].c,calc().op[0].q,calc().cl[0].pnl,S.tr.length]"), [10.5,42,3,9,3])
        p.evaluate("set({v:'home'})")
        self.set_wallet(20)
        p.evaluate("quickTrade('DEMO','buy')")
        p.get_by_role("button", name="📈 融資").click()
        p.locator("#f_margin").fill("40")
        p.locator("#f_p").fill("10")
        p.locator("#f_q").fill("1")
        p.locator("#f_fe").fill("0")
        p.locator("#sbtn").click()
        self.assertEqual(p.evaluate("[S.tr.at(-1).marginPct,calc().op[0].db,accountCash(calc().accounts,'IBKR','USD')]"), [40,14.5,10])

    def test_quantity_only_holding_and_allocation_by_market_value(self):
        p = self.page
        self.empty_custom_book()
        p.evaluate("""S.rate=30;S.tr=[{id:'tw',type:'stock',symbol:'9999',action:'buy',qty:.25,price:10,
          cur:'TWD',date:'2026-11-01',broker:'IBKR'}];S.pr={'9999':{p:15}};saveLocal();render()""")
        for symbol, qty in [("9999","50"),("SAMPLE","100")]:
            p.get_by_role("button",name="＋ 新增持股").click()
            p.get_by_label("股票代號").fill(symbol)
            p.get_by_label("股數",exact=True).fill(qty)
            expect(p.get_by_label("每股現價")).to_be_hidden()
            p.get_by_label("股數",exact=True).blur()
            p.get_by_role("button",name="儲存",exact=True).click()
        alloc = p.locator(".alloc-row")
        expect(alloc).to_have_count(1)
        expect(p.locator("[aria-label='持股配置'] svg text").first).to_have_text("$150")
        expect(alloc.filter(has_text="9999")).to_contain_text("$150.00")
        expect(alloc.filter(has_text="9999")).to_contain_text("100.00%")
        expect(p.locator("[aria-label='持股配置']")).to_contain_text("SAMPLE 有部位待報價")
        expect(p.locator(".hold").filter(has_text="9999")).to_contain_text("300 股")
        expect(p.locator(".port-main")).to_contain_text("1 檔國泰持股待報價")
        self.assertEqual(p.evaluate("parseImport(JSON.stringify(backupData())).accounts[cathayKey('SAMPLE')].qty"),100)
        self.assertIsNone(p.evaluate("S.pr[cathayKey('SAMPLE')].price??null"))
        p.get_by_role("button",name="展開現價與持倉價值").click()
        expect(p.locator(".ct-row").filter(has_text="9999")).to_contain_text("NT$750.00")
        expect(p.locator(".ct-row").filter(has_text="SAMPLE")).to_contain_text("待報價")
        base_pnl = p.evaluate("buildChartSeries(ld(HK,[])).at(-1).pnl")
        p.clock.set_fixed_time("2026-11-20T01:25:00+08:00")
        p.evaluate("""() => {batchQuotes=async syms=>syms.includes('SAMPLE')
          ?{SAMPLE:{p:2000,prev:1900,sess:'regular',ts:Date.now()/1000}}:{}}""")
        p.get_by_title("更新報價",exact=True).click()
        p.wait_for_function("!S.pBusy && gp('SAMPLE')===2000")
        expect(alloc).to_have_count(2)
        expect(alloc.filter(has_text="SAMPLE")).to_contain_text("99.93%")
        expect(alloc.filter(has_text="9999")).to_contain_text("0.07%")
        expect(p.locator(".port-main")).not_to_contain_text("待報價")
        self.assertEqual(p.evaluate("buildChartSeries(ld(HK,[])).at(-1).pnl"), base_pnl)
        p.locator(".hold-manual").click()
        expect(p.get_by_label("每股現價")).to_be_hidden()
        p.get_by_label("股數",exact=True).fill("101")
        p.get_by_label("股數",exact=True).blur()
        p.get_by_role("button",name="儲存",exact=True).click()
        p.wait_for_function("!S._syT && !S.syncing && !S.pBusy",timeout=20000)
        p.reload()
        expect(p.locator(".hold-manual")).to_contain_text("101 股")
        expect(p.get_by_role("button",name="展開現價與持倉價值")).to_be_visible()
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), p.viewport_size["width"])

    def test_upgrade_repairs_split_profit_without_changing_equity_or_trades(self):
        p = self.page
        self.empty_custom_book()
        p.evaluate("""() => {
          const ev={date:'2026-11-18',tm:'12:00',at:100,cur:'USD',symbol:'SAMPLE'};
          const split={...ev,kind:'split',seen:[],lots:[{id:'one',qty:300}]};
          S.tr=[{id:'one',date:'2026-11-01',type:'stock',action:'buy',symbol:'SAMPLE',cur:'USD',qty:400,price:100}];
          S.pr={SAMPLE:{p:200},[cathayKey('SAMPLE')]:{...ev,kind:'cathay',qty:300,price:200,split}};
          const full={d:'2026-11-19',r:32,u:78000,t:0,ci_u:40000,ci_t:0};
          const old=d=>({d,r:32,u:20000,t:0,ci_u:10000,ci_t:0,ext_u:60000,ext_t:0});
          sv(DAY_PREFIX+'2026-11-19',{history:[full]});sv(HK,['2026-11-18','2026-11-19',localDate()].map(old));
          saveLocal();sv('pt_cv','pnl');
        }""")
        p.reload()
        series = p.evaluate("buildChartSeries(ld(HK,[])).map(h=>[h.d,h.eq,h.pnl])")
        self.assertEqual(series,[["2026-11-18",80000,None],["2026-11-19",80000,38000],["2026-11-20",80000,40000]])
        p.evaluate("S.chartRange='ALL';render()")
        expect(p.locator(".perf-card")).to_contain_text("40,000.00")
        expect(p.locator(".perf-card")).to_contain_text("2026-11-18")
        expect(p.locator(".hold .hold-prices").first).to_contain_text("400 股")
        expect(p.locator(".hold-pnl")).to_have_text("+$40,000.00")
        expect(p.locator(".port-sub")).to_contain_text("40,000.00")
        self.assertEqual(p.evaluate("S.tr.length"),1)
        self.assertEqual(p.evaluate("financeTotals(calc()).ibEquity"),20000)
        self.assertTrue(p.evaluate("""() => {
          const fixed=ld(HK,[]).at(-1), old={...fixed,u:20000,ci_u:10000,ext_u:60000};delete old.pnlBasis;
          const a={hist:[fixed]}, b={hist:[old]};
          return mergePortfolio(a,b).hist[0].pnlBasis==='trades'&&mergePortfolio(b,a).hist[0].pnlBasis==='trades';
        }"""))
        p.locator(".hold").filter(has_text="SAMPLE").click()
        expect(p.locator(".sr").filter(has_text="IBKR / 國泰")).to_contain_text("100 股 / 300 股")
        expect(p.get_by_text("已平 300",exact=False)).to_have_count(0)

    def test_overnight_upgrade_uses_archived_quotes_and_rejects_later_prices(self):
        p = self.page
        self.empty_custom_book()
        p.evaluate("""() => {
          const day='2026-11-19',at=Date.parse(day+'T18:00:00+08:00');
          const ev={kind:'cathay',symbol:'SAMPLE',date:'2026-11-18',tm:'14:00',at:100,cur:'USD',qty:300,price:200};
          ev.split={...ev,kind:'split',lots:[{id:'one',qty:300}],seen:[]};
          S.tr=[{id:'one',date:'2026-11-01',type:'stock',action:'buy',symbol:'SAMPLE',cur:'USD',qty:400,price:100}];
          S.pr={SAMPLE:{p:200,at},[cathayKey('SAMPLE')]:ev,[cathayKey('EXTRA')]:{
            ...ev,split:null,symbol:'EXTRA',qty:5,price:999}};
          const old={d:day,r:32,u:20000,t:0,ci_u:10000,ci_t:0,ext_u:64995,ext_t:0};
          sv(HK,[{...old,d:'2026-11-18'},old]);sv(DAY_PREFIX+localDate(),backupData());
          S.pr.SAMPLE={p:225,at:Date.now()};saveLocal();
        }""")
        p.reload()
        yesterday = p.evaluate("buildChartSeries(ld(HK,[])).find(r=>r.d==='2026-11-19')")
        self.assertEqual([yesterday["eq"],yesterday["pnl"]],[84995,40000])
        self.assertIsNone(p.evaluate("buildChartSeries(ld(HK,[])).find(r=>r.d==='2026-11-18').pnl"))
        self.assertTrue(p.evaluate("""() => {
          const book=ld(DAY_PREFIX+localDate(),{}), h=book.history.at(-1);
          const wrong={...book,prices:{...book.prices,SAMPLE:{...book.prices.SAMPLE,p:199}}};
          return replayCathayHistory(h,wrong)===null&&replayCathayHistory(h,{...book,prices:S.pr})===null;
        }"""))
        converted = p.evaluate("""() => {
          const b=ld(DAY_PREFIX+localDate(),{}),h={...b.history.at(-1),u:21000,ci_u:10500};
          const tr=b.trades[0],c={...tr,symbol:'1234.T',cur:'JPY',qty:50,price:1000};
          b.trades.push({...c,id:'yen1'},{...c,id:'yen2',broker:'CATHAY'},
            {...tr,id:'tw',symbol:'9999',cur:'TWD',broker:'CATHAY',qty:.01,price:80});
          const at=b.prices.SAMPLE.at;b.prices['1234.T']={p:2000,at};b.prices['9999']={p:65,at};
          return replayCathayHistory(h,b);
        }""")
        self.assertEqual(converted,{"u":41000,"t":-150})

    def test_simple_wallet_old_data_cash_fees_options_and_currencies(self):
        p=self.page
        out=p.evaluate("""() => {
          const old=[S.tr,S.pr,S.cur,S.rate,S.jpyRate],base={symbol:'FUND',type:'stock',action:'buy',
            price:10,qty:10,cur:'USD',date:'2026-11-01',tm:'10:00'},contract='OPT:SAMPLE:2026-12-18:C:15:100';
          const row=(id,day,extra={})=>({...base,id,date:'2026-11-'+day,...extra});
          const ev=(kind,day,amount,extra={})=>({kind,amount,broker:'IBKR',cur:'USD',date:'2026-11-'+day,tm:'10:00',at:+day,...extra});
          try{
            S.cur='USD';S.rate=32;S.jpyRate=100;
            S.tr=[row('loan','01',{fd:'margin'}),row('ct','01',{broker:'CATHAY'}),
              row('opt','03',{type:'option',effect:'open',action:'sell',symbol:contract,qty:1,price:1,fee:2}),
              row('sell','05',{action:'sell',qty:5,price:12,fee:1}),
              row('buy','06',{symbol:'CASHBUY',qty:1,fee:.5}),
              row('tw','03',{symbol:'9999',cur:'TWD',qty:.1,price:5,fee:2}),
              row('jp','03',{symbol:'1234.T',cur:'JPY',qty:2,price:10,fee:1}),
              row('coin','03',{symbol:'COIN',type:'crypto'})];
            S.pr={FUND:{p:11},'@account:old':ev('balance','02',-70,{basis:'net'}),
              '@account:repay':ev('repay','04',40,{symbol:'FUND'}),
              '@account:twd':ev('wallet','02',1000,{cur:'TWD'}),'@account:jpy':ev('wallet','02',100,{cur:'JPY'})};
            function result(){const p=calc(),b=p.accounts;return [accountCash(b,'IBKR','USD'),accountCash(b,'IBKR','TWD'),
              accountCash(b,'IBKR','JPY'),p.op.find(x=>x.s==='FUND').db,p.cathay[0].qty,p.cl[0].pnl]}
            const r=[result()];S.pr['@account:old']={...S.pr['@account:old'],basis:'cash',amount:30};r.push(result());
            S.tr.find(t=>t.id==='buy').fee=2;r.push(result()[0]);S.tr=S.tr.filter(t=>t.id!=='buy');r.push(result()[0]);
            S.pr['@account:later']=ev('wallet','07',25);S.tr.find(t=>t.id==='sell').price=15;r.push(result()[0]);
            return r;
          }finally{[S.tr,S.pr,S.cur,S.rate,S.jpyRate]=old}
        }""")
        self.assertEqual(out, [[76.5,498,79,30,10,9],[76.5,498,79,30,10,9],75,87,25])

    def test_wallet_tracks_new_trades_before_first_correction(self):
        p = self.page
        self.empty_custom_book()
        p.evaluate("quickTrade('FUND','buy')")
        p.locator("#f_p").fill("10")
        p.locator("#f_q").fill("2")
        p.locator("#f_fe").fill("1")
        p.locator("#sbtn").click()
        p.locator(".nb").filter(has_text="總覽").click()
        expect(p.locator("[data-cash]")).to_have_text("−US$21.00")
        self.set_wallet(300)
        self.assertEqual(p.evaluate("accountCash(calc().accounts,'IBKR','USD')"),300)
        self.assertEqual(p.evaluate("accountMinute({...S.tr[0],tm:''})"),"2026-11-20 01:23")

    def test_simple_cash_only_backup_import_and_sync(self):
        p=self.page
        self.empty_custom_book()
        p.evaluate("localStorage.removeItem(DAY_PREFIX+localDate());S._backupDay=null")
        self.menu("匯入合併")
        cash=dict(kind="balance",broker="IBKR",basis="net",cur="USD",amount=25,date="2026-11-01",tm="10:00",at=1)
        holding=dict(kind="cathay",symbol="DEMO",cur="USD",qty=2,price=10,date="2026-11-01",tm="10:15",at=2)
        src={"trades":[],"prices":{"@account:opening":cash,"@account:cathay-DEMO":holding}}
        p.locator("#imp_file").set_input_files(dict(name="cash.json",mimeType="application/json",buffer=json.dumps(src).encode()))
        p.get_by_role("button",name="補入 2 筆").click()
        expect(p.locator("[data-cash]")).to_have_text("US$25.00")
        self.assertEqual(p.evaluate("ld(backupDays()[0],{}).prices['@account:opening'].amount"),25)
        self.assertIsNone(p.evaluate("o=>parseImport(JSON.stringify({trades:[],prices:{\"@account:unexpected\":o}}))",holding))
        self.assertTrue(p.evaluate("needPush({pr:{}},{pr:S.pr})"))
        self.assertEqual(p.evaluate("quoteAge()"), None)
        p.route("https://open.er-api.com/**",lambda route: route.fulfill(json={"rates":{"TWD":31}}))
        p.evaluate("S._fxTry=0;fetchPrices(true)")
        p.wait_for_function("ld(HK,[]).at(-1).r===31")
        self.assertEqual(p.evaluate("S.cur='TWD';const h=buildChartSeries(ld(HK,[])).at(-1);[h.eq,h.pnl]"),[1395,0])
        self.assertEqual(p.evaluate("Object.keys(parseImport(JSON.stringify(backupData())).accounts).length"),2)

    def test_mobile_trade_edit_delete_reopen_undo(self):
        p = self.page
        p.locator(".fab").click()
        p.locator("#f_s").fill("2330")
        p.locator("#f_p").fill("100")
        p.locator("#f_q").fill("0.5")
        p.locator("#f_fe").fill("20")
        p.locator("#f_fe").blur()
        p.locator("#sbtn").click()
        row = p.locator(".card").filter(has_text="2330").last
        row.get_by_role("button", name="✏️").click()
        p.locator("#f_p").fill("110")
        p.locator("#sbtn").click()
        self.assertAlmostEqual(p.evaluate("calc().op.find(x=>x.s==='2330').c"), 55022)
        row.get_by_role("button", name="🗑").click()
        p.locator(".modal").get_by_role("button", name="刪除", exact=True).click()
        old = p.evaluate("Object.keys(ld(DK,{}))[0]")
        p.wait_for_function("!S._syT && !S.syncing && !S.pBusy")
        p.reload()
        self.menu("備份與復原")
        p.get_by_role("button", name="檢視並復原").click()
        p.get_by_role("button", name="補入 1 筆").click()
        self.assertEqual(p.evaluate("S.tr.filter(t=>t.symbol==='2330').length"), 1)
        self.assertNotEqual(p.evaluate("S.tr.find(t=>t.symbol==='2330').id"), old)
        expect(p.get_by_text("目前沒有可復原的刪除紀錄。")).to_be_visible()

    def test_tiered_stock_fees_and_japan_annual_fees(self):
        p = self.page
        p.evaluate("sv('pt_feed',{USD:0.0035,TWD:0})")
        p.locator(".fab").click()
        rate, fee = p.locator("#f_fr"), p.locator("#f_fe")
        expect(rate).to_have_value("")
        expect(rate).to_have_attribute("placeholder", "按股估算")
        p.locator("#f_s").fill("FTEST")
        p.locator("#f_p").fill("100")
        p.locator("#f_q").fill("100")
        expect(fee).to_have_value("0.37")
        expect(p.locator("#fnet")).to_have_text("$10,000.37")
        p.get_by_role("button", name="賣出", exact=True).click()
        expect(p.locator("#fnet")).to_have_text("$9,999.42")
        p.get_by_role("button", name="買入", exact=True).click()
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            p.locator("#fFeeChips").evaluate("el=>el.scrollIntoView({block:'center'})")
            p.screenshot(path=out / f"tiered-fees-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        p.locator("#sbtn").click()
        expect(p.locator("#tradeResults")).to_contain_text("預估手續費 $0.37")
        self.assertEqual(p.evaluate("calc().op.find(x=>x.s==='FTEST').c"), 10000.37)
        p.locator(".fab").click()
        p.locator("#f_s").fill("7203.T")
        expect(rate).to_have_value("0.05302")
        expect(p.locator("#fFeeLabel")).to_have_text("整筆金額（JPY）")
        expect(p.locator("#fFeeNote")).to_contain_text("換匯費另計，年均 0.54216%")
        p.locator("#f_p").fill("1000")
        p.locator("#f_q").fill("100")
        expect(fee).to_have_value("53.02")
        expect(p.locator("#fnet")).to_have_text("¥100,053.02")
        p.locator("#sbtn").click()
        self.assertEqual(p.evaluate("S.tr.at(-1).feeEstimateRate"), 0.05302)
        self.assertAlmostEqual(p.evaluate("calc().op.find(x=>x.s==='7203.T').c"), 100053.02)
        p.evaluate("quickTrade('7203.T','sell')")
        expect(rate).to_have_value("0.05302")
        p.locator("#fcT").click()
        expect(rate).to_have_value("")
        expect(p.locator("#fFeeChips")).not_to_contain_text("IBKR")

    def test_annual_fee_preferences_and_statement_amount(self):
        p = self.page
        p.evaluate("sv('pt_feed',{USD:0.08})")
        p.locator(".fab").click()
        rate, fee = p.locator("#f_fr"), p.locator("#f_fe")
        expect(rate).to_have_value("0.08")
        p.locator("#f_s").fill("FTEST")
        p.locator("#f_p").fill("100")
        p.locator("#f_q").fill("100")
        p.get_by_role("button", name="IBKR 按股估算", exact=True).click()
        fee.fill("0.3725")
        p.locator("#f_q").fill("3")
        expect(fee).to_have_value("0.3725")
        p.locator("#sbtn").click()
        self.assertEqual(p.evaluate("[S.tr.at(-1).fee,S.tr.at(-1).feeEstimateRate??null]"), [0.3725, None])
        p.wait_for_function("!S._syT && !S.syncing && !S.pBusy")
        p.reload()
        p.locator(".fab").click()
        expect(rate).to_have_attribute("placeholder", "按股估算")
        p.get_by_role("button", name="0%", exact=True).click()
        p.locator("#f_s").fill("FTEST")
        p.locator("#f_q").fill("1")
        p.locator("#f_p").fill("10")
        p.locator("#sbtn").click()
        p.locator(".fab").click()
        expect(rate).to_have_value("")
        self.assertEqual(p.evaluate("defFee('USD','stock')"), 0)
        p.evaluate("""S.tr.push({id:'coin',symbol:'FCOIN',type:'crypto',cur:'USD',action:'buy',
            price:10,qty:1,date:'2026-01-01'});quickTrade('FCOIN','buy')""")
        expect(p.locator("#fFeeChips")).not_to_contain_text("IBKR")
        self.assertEqual(p.evaluate("F.type"), "crypto")
        p.evaluate("""const prior=S.tr.find(t=>t.id==='lot1');S.ed={...prior};initF(S.ed);set({v:'form'})""")
        expect(fee).to_have_value("2")
        p.locator("#f_d").fill("2026-01-02")
        expect(fee).to_have_value("2")
        p.locator("#sbtn").click()
        self.assertEqual(p.evaluate("findTr('lot1').fee"), 2)

    def test_option_fees_follow_premium_and_manual_override(self):
        p = self.page
        p.locator(".fab").click()
        p.get_by_role("button", name="IBKR 期權", exact=True).click()
        for name, value in [("root","FTEST"),("expiry","2026-12-18"),("strike","50"),("qty","3"),
                            ("price","2"),("date","2026-11-16")]:
            p.locator("#opt_"+name).fill(value)
        fee = p.locator("#opt_fee")
        expect(fee).to_have_value("2.04")
        expect(p.locator("#opt_preview")).to_have_text("淨收 US$597.96")
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            fee.evaluate("el=>el.scrollIntoView({block:'center'})")
            p.screenshot(path=out / f"option-fees-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        p.locator("#opt_strike").fill("55")
        expect(fee).to_have_value("2.04")
        p.locator("#opt_mult").fill("10")
        expect(fee).to_have_value("2.03")
        p.locator("#opt_mult").fill("100")
        fee.fill("0")
        p.locator("#opt_qty").fill("4")
        expect(fee).to_have_value("0")
        p.get_by_role("button", name="套用 IBKR 按口估算").click()
        expect(fee).to_have_value("2.72")
        p.get_by_role("button", name="儲存期權交易").click()
        expect(p.locator("#tradeResults")).to_contain_text("預估手續費 US$2.72")
        self.assertTrue(p.evaluate("S.tr.at(-1).feeModel===IBKR_TIERED"))
        p.get_by_role("button", name="編輯期權").click()
        fee.fill("1.2345")
        p.locator("#opt_price").fill("3")
        expect(fee).to_have_value("1.2345")
        p.get_by_role("button", name="儲存期權交易").click()
        self.assertEqual(p.evaluate("S.tr.at(-1).fee"), 1.2345)
        p.get_by_role("button", name="編輯期權").click()
        expect(fee).to_have_value("1.2345")
        p.locator("[name=mode]").select_option("XS")
        expect(fee).to_have_value("0")
        expect(p.locator("#opt_fee_note")).to_contain_text("到期歸零")

    def test_tiered_boundaries_fractional_and_venue(self):
        p = self.page
        stock = p.evaluate("""() => {
          const cost=(price,qty,day='2026-11-15')=>ibkrOrderFee('stock','buy',price,qty,1,day);
          return [cost(18,2000),cost(.02,10),cost(10,.5),cost(1,.2),cost(18,2000,'2026-09-01'),
                  cost(18,2000.2),defFee('USD','stock')===IBKR_TIERED]
        }""")
        self.assertEqual(stock, [7.41, 0, .05, .01, 7, 7.41, True])
        options = p.evaluate("""() => {
          const cost=(price,qty,venue='')=>ibkrOrderFee('option','buy',price,qty,100,'2026-11-15',venue);
          return [cost(.049,10),cost(.05,10),cost(.099,10),cost(.10,10),cost(.01,1),
                  cost(.06,10,'MERCURY'),cost(.06,10,'BOX')]
        }""")
        self.assertEqual(options, [2.75, 5.25, 5.25, 6.75, 1.03, 5.36, 5.47])
        p.evaluate("openOptionForm(null,'BTO')")
        p.locator("#opt_qty").fill("10")
        p.locator("#opt_price").fill("0.06")
        p.locator("[name=venue]").select_option("MERCURY")
        expect(p.locator("#opt_fee")).to_have_value("5.36")
        p.locator("#opt_fee").fill("1.88712")
        p.locator("#opt_qty").fill("20")
        expect(p.locator("#opt_fee")).to_have_value("1.88712")
        p.locator("#opt_fee_reset").click()
        expect(p.locator("#opt_fee")).to_have_value("10.73")

    def test_connection_test_runs_every_step(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        for clock, night in (("2026-11-20T01:23:45+08:00", False), ("2026-11-20T10:00:00+08:00", True)):
            p.clock.set_fixed_time(clock)
            with p.expect_request(lambda r: "action=quotes" in r.url and "syms=DEMO" in r.url) as req:
                p.evaluate("S.diagBusy=false;runGasDiag()")
            p.wait_for_function("!S.diagBusy")
            self.assertEqual("night=1" in req.value.url, night)
            self.assertEqual(p.evaluate("S.diag.map(r=>r.n)"),
                             ["網路（非 Google 網站）", "連到 Apps Script", "即時報價（經 GAS）", "讀取雲端資料"])

    def test_ytd_pnl_uses_the_same_year_end_row_as_annual_close(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.clock.set_fixed_time("2027-03-01T12:00:00+08:00")
        def ytd(points):
            return p.evaluate("""points => {
                sv(HK, points.map(([d,pnl]) => ({d,u:1000+pnl,ci_u:1000})));
                setChartView('pnl'); return getChartData('YTD').map(h=>h.d);
            }""", points)
        self.assertEqual(ytd([["2026-12-30", 0], ["2026-12-31", 10], ["2027-01-01", 40], ["2027-02-01", 60]]),
                         ["2027-01-01", "2027-02-01"])
        self.assertEqual(ytd([["2026-12-31", 10], ["2027-01-04", 40], ["2027-02-01", 60]]),
                         ["2026-12-31", "2027-01-04", "2027-02-01"])

    def test_taiwan_quote_without_a_new_print_keeps_todays_price(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.clock.set_fixed_time("2026-11-20T10:00:00+08:00")
        reply = {}
        p.route("**/gas?action=twprice**", lambda route: route.fulfill(json=reply))
        def refresh(quote, held):
            reply.clear(); reply.update(quote)
            return p.evaluate("""async held => {
                if(!S.tr.some(t=>t.symbol==='2330'))storeTrades(S.tr.concat({...S.tr[0],id:'tw',symbol:'2330',cur:'TWD'}));
                if(held)S.pr['2330']=held;else delete S.pr['2330'];
                S._twAtt={};sv('pt_twatt',{});
                await new Promise(done => {fetchPrices(false);const w=()=>S.pBusy?setTimeout(w,20):done();setTimeout(w,20)});
                const q=S.pr['2330'];return q?[q.p,!!q.lastOnly]:null}""", held)
        now = 1795140000  # 2026-11-20 10:00 Taipei
        earlier = {"p": 1050, "pc": 1040, "qt": now - 60, "at": now * 1000 - 60000, "src": "fh"}
        last_only = {"ok": True, "price": 1040, "yesterday": 1040, "traded": False, "ts": now}
        self.assertEqual(refresh(last_only, earlier), [1050, False])
        self.assertEqual(refresh(last_only, None), [1040, True])
        self.assertEqual(refresh(last_only, {**earlier, "qt": now - 86400}), [1040, True])
        self.assertEqual(refresh({**last_only, "price": 1060, "traded": True}, earlier), [1060, False])
        self.assertEqual(refresh({"ok": True, "price": 1045, "yesterday": 1040}, earlier), [1045, False])

    def test_cloud_rows_are_validated_and_screen_text_escaped(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        results = p.evaluate("""() => {
          const ok={trades:JSON.stringify(S.tr),del:'{}',prices:'{}',history:'[]'};
          const bad=(o)=>{try{cloudBook({...ok,...o});return 'accepted'}catch(e){return e.kind}};
          return [bad({}),bad({trades:JSON.stringify([{...S.tr[0],id:"x');alert(1);//"}])}),
            bad({trades:JSON.stringify([{...S.tr[0],symbol:'<img src=x>'}])}),
            bad({prices:JSON.stringify({'@account:repay':{kind:'repay',at:1}})}),
            bad({prices:JSON.stringify({"@account:x'y":{voided:true,at:1}})})]
        }""")
        self.assertEqual(results, ["accepted", "data", "data", "data", "data"])
        odd_id = "q'1\\\"<b>"
        p.evaluate("""id => {
          S.tr=S.tr.concat({...S.tr[0],id,symbol:"<i>X'Y</i>"});S.trF={r:'all',s:'all',q:''};set({v:'trades'});
        }""", odd_id)
        rows = p.locator("#tradeResults")
        expect(rows).to_contain_text("<i>X'Y</i>")
        self.assertEqual(rows.locator("i").count(), 0)
        rows.locator(".card").filter(has_text="<i>X'Y</i>").get_by_role("button", name="🗑").click()
        self.assertEqual(p.evaluate("S.del&&S.del.id"), odd_id)
        p.evaluate("set({del:null,v:'health'})")
        health = p.locator("#app")
        expect(health).to_contain_text("<i>X'Y</i>")
        self.assertEqual(health.locator("i").count(), 0)
        health.get_by_text("<i>X'Y</i>").first.click()
        self.assertEqual(p.evaluate("[S.v,S.trF.s]"), ["trades", "<i>X'Y</i>"])

    def test_2027_fee_schedule_adds_finra_taf_to_sells(self):
        p = self.page
        fees = p.evaluate("""() => {
          const f=(type,action,price,qty,mult,day)=>ibkrOrderFee(type,action,price,qty,mult,day);
          return [f('stock','sell',18,2000,1,'2026-12-31'),f('stock','sell',18,2000,1,'2027-01-01'),
                  f('stock','buy',18,2000,1,'2027-01-01'),f('stock','sell',1,100000,1,'2027-06-30'),
                  f('option','sell',1,10,100,'2026-12-31'),f('option','sell',1,10,100,'2027-01-04'),
                  f('option','buy',1,10,100,'2027-01-04'),f('stock','sell',18,2000,1,'2028-01-03'),
                  hasUsFeeSchedule('2027-12-31'),hasUsFeeSchedule('2028-01-01')]
        }""")
        self.assertEqual(fees, [8.15, 8.54, 7.41, 382.41, 6.77, 6.81, 6.75, 7, True, False])

    def test_taiwan_codes_with_letter_suffix_stay_taiwan(self):
        p = self.page
        self.assertEqual(p.evaluate("""['00679B','00631L','00632r','00937B','00981A','2881A','2330','6488',
            'AAPL','BRK.B','7203.T','1234567','0050BB'].map(s=>symCur(s))"""),
            ["TWD"] * 8 + ["USD", "USD", "JPY", "USD", "USD"])

    def test_history_merge_rule_and_sync_day_match_apps_script(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        self.assertEqual(p.evaluate("""() => {
          const full={d:'2026-11-18',u:500,pnlBasis:'trades'},daily={d:'2026-11-18',u:480,pnlBasis:'daily'},
            old={d:'2026-11-18',u:470};
          return [mergeCore({hist:[full]},{hist:[daily]}).hist[0].u,mergeCore({hist:[daily]},{hist:[full]}).hist[0].u,
                  mergeCore({hist:[daily]},{hist:[old]}).hist[0].u,mergeCore({hist:[old]},{hist:[daily]}).hist[0].u,
                  mergeCore({hist:[full]},{hist:[{...full,u:510}]}).hist[0].u]
        }"""), [500, 500, 480, 480, 510])
        # 01:23 in Taiwan is still Nov 19 in UTC; the sync carries the device's own date.
        with p.expect_request(lambda r: r.url.endswith("/gas") and r.method == "POST") as req:
            p.evaluate("syncNow()")
        self.assertEqual(req.value.post_data_json["today"], "2026-11-20")

    def test_year_close_waits_for_january_2_and_prefers_new_year_row(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        base = "{u:700,t:3200,r:32,ext_u:200,ext_t:0,db_u:50,db_t:0,cash_u:50,cash_t:0,pnlBasis:'trades'}"
        archive = """(rows) => {
          const base=%s; delete S.pr[yearKey('yearClose',2026)];
          archiveYearCloses(rows.map(r=>({...base,...r})));
          const e=yearRecord('yearClose',2026); return e?e.amount:null;
        }""" % base
        rows = [{"d": "2026-12-31"}, {"d": "2027-01-01", "u": 900}]
        p.clock.set_fixed_time("2027-01-01T23:30:00+08:00")
        self.assertIsNone(p.evaluate(archive, rows))
        p.clock.set_fixed_time("2027-01-02T00:05:00+08:00")
        p.evaluate("S.synced=false")
        self.assertIsNone(p.evaluate(archive, rows))
        p.evaluate("S.synced=true")
        self.assertEqual(p.evaluate(archive, rows), 1200)
        partial = [{"d": "2026-12-31"}, {"d": "2027-01-01", "u": 900, "annualPartial": True}]
        self.assertEqual(p.evaluate(archive, partial), 1000)
        self.assertEqual(p.evaluate(archive, [{"d": "2026-12-31"}]), 1000)
        self.assertEqual(p.evaluate(archive, [{"d": "2027-01-01", "u": 900}]), 1200)
        no_fx = [{"d": "2026-12-31", "r": 0}, {"d": "2027-01-01", "valuationPending": True}]
        self.assertIsNone(p.evaluate(archive, no_fx))
        self.assertEqual(p.evaluate(archive, [{"d": "2026-12-30"}]), None)
        p.evaluate("""() => {S.pr[yearKey('yearClose',2026)]={kind:'yearClose',year:2026,amount:1000,at:1};
            archiveYearCloses(ld(HK,[]).concat([{d:'2027-01-01',u:5000,t:0,r:32,ext_u:0,ext_t:0,db_u:0,db_t:0,cash_u:0,cash_t:0}]))}""")
        self.assertEqual(p.evaluate("yearRecord('yearClose',2026).amount"), 1000)

    def test_legacy_fee_and_stock_field_swap(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("""const t={...findTr('lot1'),symbol:'SWAPTEST',id:'legacy',date:localDate(),tm:'00:10',
            price:800,qty:12.3,fr:0.00496,feeEstimateRate:0.00496,fee:.48};
            storeTrades(S.tr.concat(t));S.ed={...t};S.pr.SWAPTEST={p:12.32,at:Date.now()};sv(PK,S.pr);
            initF(S.ed);set({v:'form'})""")
        expect(p.locator("#f_fe")).to_have_value("0.48")
        expect(p.locator("#fFeeNote")).to_contain_text("平均")
        p.get_by_role("button", name="交換單價和股數").click()
        expect(p.locator("#f_p")).to_have_value("12.3")
        expect(p.locator("#f_q")).to_have_value("800")
        expect(p.get_by_role("button", name="交換單價和股數")).to_have_count(0)
        p.get_by_role("button", name="IBKR 按股估算").click()
        expect(p.locator("#f_fe")).to_have_value("2.96")
        p.locator("#sbtn").click()
        self.assertEqual(p.evaluate("[findTr('legacy').qty,findTr('legacy').fee,findTr('legacy').feeEstimateRate??null]"),
                         [800, 2.96, None])

    def test_statement_preview_apply_reload_and_undo(self):
        p = self.page
        p.evaluate("""const option={id:'os',type:'option',symbol:'OPT:FTEST:2026-12-18:C:24:100',
            action:'sell',effect:'open',qty:4,price:.2,fee:1,date:'2026-11-12',tm:'22:10',cur:'USD',seq:1};
            const close={...option,id:'oc',seq:2,action:'buy',effect:'close',qty:3,price:.074,fee:.35,
                         feeEstimateRate:1.58661,date:'2026-11-17',tm:'22:09'};
            const stock={...findTr('lot1'),id:'s',date:'2026-11-17',tm:'22:06',qty:6.8,price:400,
                         fd:'margin',fee:.13,fr:.00496,feeEstimateRate:.00496};
            storeTrades(S.tr.concat([option,close,stock]));set({v:'trades'})""")
        p.get_by_role("button", name="IBKR 成交對帳").click()
        lines = ("2026-11-17,22:05,DEMO,BUY,400,6.801,1.51746\n"
                 "2026-11-17,22:04,FTEST261218C00024000,BTC,3,0.074,1.6052")
        p.locator("#recon_text").fill(lines)
        p.locator("#recon_text").blur()
        p.get_by_role("button", name="預覽對帳").click()
        expect(p.locator("#recon_result")).to_contain_text("400 股 × US$6.801")
        self.assertEqual(p.evaluate("findTr('s').qty"), 6.8)
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            p.get_by_role("button", name="套用 2 筆並備份原紀錄").scroll_into_view_if_needed()
            p.screenshot(path=out / f"fee-reconcile-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), p.viewport_size["width"])
        p.get_by_role("button", name="套用 2 筆並備份原紀錄").click()
        expect(p.locator("#recon_result")).to_contain_text("已按成交單更新 2 筆")
        self.assertEqual(p.evaluate("""[findTr('s').qty,findTr('s').price,trFee(findTr('s')),findTr('s').fd,
            findTr('s').fr??null,findTr('oc').fee,findTr('oc').tm,findTr('oc').seq,
            optionCashText('buy',.074,3,100,trFee(findTr('oc')))]"""),
                         [400, 6.801, 1.51746, 'margin', None, 1.6052, '22:04', 2, '淨付 US$23.81'])
        p.wait_for_function("!S._syT && !S.syncing")
        p.reload()
        p.locator(".nb").filter(has_text="交易").click()
        expect(p.locator("#tradeResults")).to_contain_text("實付手續費 US$1.61")
        p.get_by_role("button", name="IBKR 成交對帳").click()
        p.locator("#recon_text").fill(lines)
        p.get_by_role("button", name="預覽對帳").click()
        expect(p.get_by_text("已與成交單一致。")).to_have_count(2)
        p.get_by_role("button", name="復原上次對帳").click()
        self.assertEqual(p.evaluate("[findTr('s').qty,findTr('s').price,findTr('s').feeEstimateRate,findTr('oc').fee]"),
                         [6.8, 400, .00496, .35])

    def test_recon_rejects_ambiguous_matches_and_changed_records(self):
        p = self.page
        p.evaluate("""storeTrades(S.tr.map(t=>({...t,tm:'12:00'})));openRecon()""")
        line = "2026-01-01,12:00,DEMO,BUY,2,10,0"
        for data, message in [(line + "\n" + line, "多行對到同一筆"), (line.replace("12:00", "12:15"), "找不到"),
                              (line.replace("10,0", "10,"), "格式有誤")]:
            p.locator("#recon_text").fill(data)
            p.get_by_role("button", name="預覽對帳").click()
            expect(p.locator("#recon_result")).to_contain_text(message)
            expect(p.get_by_role("button", name="套用", exact=False)).to_have_count(0)
        p.locator("#recon_text").fill(line)
        p.get_by_role("button", name="預覽對帳").click()
        p.evaluate("storeTrades(S.tr.concat({...findTr('lot1'),id:'duplicate'}))")
        p.get_by_role("button", name="套用 1 筆並備份原紀錄").click()
        expect(p.locator("#recon_result")).to_contain_text("符合多筆")
        self.assertEqual(p.evaluate("trFee(findTr('lot1'))"), 2)
        p.evaluate("storeTrades(S.tr.filter(t=>t.id!=='duplicate'))")
        p.get_by_role("button", name="預覽對帳").click()
        p.get_by_role("button", name="套用 1 筆並備份原紀錄").click()
        self.assertEqual(p.evaluate("[findTr('lot1').feeActual,trFee(findTr('lot1'))]"), [True, 0])
        p.evaluate("storeTrades(S.tr.map(t=>t.id==='lot1'?{...t,qty:5,u:t.u+1}:t))")
        p.get_by_role("button", name="復原上次對帳").click()
        expect(p.locator("#recon_result")).to_contain_text("已有交易被編輯")
        self.assertEqual(p.evaluate("findTr('lot1').qty"), 5)

    def test_restore_preserves_selected_lots_and_replays_average(self):
        p = self.page
        p.locator(".hold").filter(has_text="DEMO").first.click()
        p.get_by_role("button", name="刪除持倉").click()
        p.get_by_role("button", name="刪除整檔交易").click()
        p.evaluate("syncNow()")
        p.wait_for_function("!S.syncing")
        self.menu("備份與復原")
        p.get_by_role("button", name="檢視並復原").click()
        p.get_by_role("button", name="補入 3 筆").click()
        self.assertEqual(p.evaluate("calc().cl[0].pnl"), 9)
        self.assertEqual(p.evaluate("calc().op[0].c"), 42)
        self.assertEqual(p.evaluate("calc().cl[0].lm"), None)
        p.evaluate("S.tr.reverse(); S.tr.find(t=>t.action==='sell').lots=[]")
        self.assertEqual(p.evaluate("calc().cl[0].pnl"), 13.5)

    def test_average_sale_preview_saving_detail_and_reopen(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("""() => {
          const buys=[[4,30,.04],[8,40,.16],[4,18,.05]].map(([qty,price,fee],i)=>({
            id:'batch'+i,type:'stock',symbol:'DEMO',cur:'USD',action:'buy',
            date:'2026-11-0'+(i+1),qty,price,fee
          }));
          storeTrades(buys);render();
        }""")
        holding = p.locator(".hold").filter(has_text="DEMO")
        holding.click()
        p.get_by_role("button", name="－ 賣出").click()
        p.locator("#f_p").fill("43.50")
        p.locator("#f_q").fill("8")
        p.locator("#f_fe").fill("1")
        p.locator("#f_fe").blur()
        box = p.locator("#lotsBox")
        summary = box.locator(".lot-summary")
        expect(box.locator("[aria-pressed=false]")).to_have_count(3)
        expect(summary).to_contain_text("預估已實現 +$90.88")
        expect(box.locator("[data-lot=batch1]")).to_contain_text("均價分攤 4 股")
        last = box.locator("[data-lot=batch2]")
        last.click()
        expect(last).to_have_attribute("aria-pressed", "true")
        expect(summary).to_contain_text("預估已實現 +$100.95")
        p.locator("#f_q").fill("8")
        expect(summary).to_contain_text("指定批次＋持倉均價")
        expect(summary).to_contain_text("+$128.22")
        last.click()
        expect(summary).to_contain_text("+$90.88")
        self.assertTrue(box.evaluate("""el=>[...el.querySelectorAll('button')].every(b=>{
          const r=b.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.height>=44
        })"""))
        p.locator("#sbtn").click()
        self.assertIsNone(p.evaluate("S.tr.at(-1).lots || null"))
        p.wait_for_function("!S.syncing && !S.pBusy && !S._syT")
        p.reload()
        expect(holding.locator(".hold-cost")).to_have_text("持倉均價 $32.02")
        holding.click()
        for price, partial in [("30.00", "已平 2 · 剩 2 股"), ("40.00", "已平 4 · 剩 4 股"),
                               ("18.00", "已平 2 · 剩 2 股")]:
            expect(p.locator(".card").filter(has_text="@$"+price)).to_contain_text(partial)
        sold = p.locator(".card").filter(has_text="@$43.50")
        expect(sold).to_contain_text("持倉均價")
        expect(sold).to_contain_text("+$90.88")
        expect(p.locator(".sr").filter(has_text="已實現損益")).to_contain_text("+$90.88")
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            sold.evaluate("el=>el.scrollIntoView({block:'end'})")
            p.screenshot(path=out / f"average-sale-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        p.locator(".hdr .hib").first.click()
        p.locator(".nav button").filter(has_text="平倉").click()
        holding.click()
        expect(p.locator(".sr").filter(has_text="成本計算方式")).to_contain_text("持倉均價")
        expect(p.locator(".sr").filter(has_text="買入成本")).to_contain_text("$256.13")
        expect(p.locator(".sr").filter(has_text="實現損益")).to_contain_text("+$90.88")
        expect(p.locator(".card").filter(has_text="均價分攤")).to_have_count(3)

    def test_selected_lot_averages_follow_order_and_remaining_quantity(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S._syT")
        p.evaluate("""() => {
            const base={type:'stock',symbol:'DEMO',cur:'USD',action:'buy',date:'2026-11-01'};
            const buys=[[6,10,.6],[4,20,.8],[10,4,1],[4,30,0]].map(([qty,price,fee],i)=>
                ({...base,id:'lot'+i,qty,price,fee}));
            storeTrades([...buys,{...base,id:'oldSell',date:'2026-11-02',action:'sell',qty:6,price:22}]);
            render();
        }""")
        p.locator(".hold").filter(has_text="DEMO").click()
        p.get_by_role("button", name="－ 賣出").click()
        box = p.locator("#lotsBox")
        averages = box.get_by_role("region", name="已選批次持倉均價")
        expect(averages).to_have_count(0)
        box.locator("[data-lot=lot1]").click()
        expect(averages.locator("strong")).to_have_text("每股 $20.20")
        expect(averages.locator("details")).to_have_count(0)
        box.locator("[data-lot=lot0]").click()
        box.locator("[data-lot=lot2]").click()
        expect(averages).to_contain_text("已選 3 批持倉均價")
        expect(averages).to_contain_text("合計 15 股")
        expect(averages.locator("strong")).to_have_text("每股 $9.12")
        expect(averages.locator(".lot-sale-average")).to_have_count(0)
        averages.locator("summary").click()
        steps = averages.locator("details .lot-average-row")
        expect(steps).to_have_count(3)
        for row, qty, value in [(0, "3 股", "$20.20"), (1, "7.5 股", "$14.14"), (2, "15 股", "$9.12")]:
            expect(steps.nth(row)).to_contain_text(qty)
            expect(steps.nth(row)).to_contain_text(value)
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            averages.evaluate("el=>el.scrollIntoView({block:'center'})")
            p.screenshot(path=out / f"selected-averages-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        p.locator("#f_q").fill("5")
        expect(averages.locator(".lot-sale-average")).to_contain_text("每股 $16.16")
        expect(steps.nth(1)).to_be_visible()
        p.locator("#f_q").fill("17")
        expect(averages.locator(".lot-sale-average")).to_contain_text("每股 $11.58")
        p.locator("#f_q").fill("25")
        expect(averages.locator(".lot-sale-average")).to_contain_text("18 股")
        expect(averages.locator(".lot-sale-average")).to_contain_text("每股 $12.60")
        box.locator("[data-lot=lot0]").click()
        expect(averages).to_contain_text("已選 2 批持倉均價")
        expect(averages.locator("strong")).to_have_text("每股 $8.70")
        p.locator("#f_p").fill("40")
        p.locator("#sbtn").click()
        edited = p.locator("#tradeResults .card").filter(has_text="賣出").first
        edited.get_by_role("button", name="✏️").click()
        expect(averages.locator("strong")).to_have_text("每股 $8.70")
        self.assertEqual(p.evaluate("F.lots"), ["lot1", "lot2"])

    def test_selected_lot_averages_use_local_price_units(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S._syT")
        p.evaluate("""() => {
            const base={action:'buy',date:'2026-11-01'};
            const tw={...base,symbol:'9999',cur:'TWD',type:'stock'},coin={...base,symbol:'COIN',cur:'USD',type:'crypto'};
            storeTrades([{...tw,id:'a',qty:.2,price:50,fee:160},{...tw,id:'b',qty:.8,price:63,fee:240},
                {...coin,id:'c',qty:.25,price:.004},{...coin,id:'d',qty:.75,price:.008}]);
            quickTrade('9999','sell');
        }""")
        box = p.locator("#lotsBox")
        for key in ("a", "b"):
            box.locator(f"[data-lot={key}]").click()
        expect(box.locator(".lot-average-meta")).to_contain_text("合計 1 張")
        expect(box.locator(".lot-averages strong")).to_have_text("每股 NT$60.8")
        p.evaluate("quickTrade('COIN','sell')")
        for key in ("c", "d"):
            box.locator(f"[data-lot={key}]").click()
        expect(box.locator(".lot-averages strong")).to_have_text("每枚 $0.007")
        p.evaluate("S.hide=true;render()")
        expect(box.locator(".lot-averages strong .blur")).to_have_count(1)

    def test_average_replay_order_mixed_lots_margin_and_oversale(self):
        out = self.page.evaluate("""() => {
          const book=S.tr, make=(id,action,qty,price,fee,day,extra={})=>({
            id,action,qty,price,fee,date:'2026-11-0'+day,tm:'10:00',symbol:'DEMO',type:'stock',cur:'USD',...extra
          });
          const a=make('a','buy',6,10,0,1),b=make('b','buy',4,25,0,1,{fd:'margin'}),
            c=make('c','buy',2,40,0,1),d=make('d','buy',3,12,0,3);
          const first=make('first','sell',3,22,.6,2),mixed=make('mixed','sell',5,30,1,3,{lots:['c']}),
            picked=make('picked','sell',2,5,1,3,{lots:['d','b']});
          const lots=rows=>Object.fromEntries(rows.map(l=>[l.id,l.r]));
          try{
            S.tr=[b,first,c,a];let pf=calc(), pos=pf.op[0];
            const out={first:[pf.cl[0].pnl,pos.avg,pos.c,pos.db,lots(pos.lots)]};
            S.tr.push(mixed,d);pf=calc();pos=pf.op[0];
            const sale=pf.cl.at(-1), group=strategyReport({base:'DEMO',etfs:[],options:false},pf);
            out.mixed=[sale.selectedQty,sale.averageQty,sale.cb,sale.pnl,pos.q,pos.c,pos.db,group.realized];
            S.tr.push(picked,make('gap','sell',7,15,7,4),make('again','buy',1,9,.1,5));
            const stamp=dtKey(mixed);
            out.before=[lots(openLots('DEMO',mixed.id,stamp)),lots(openLots('DEMO',picked.id,stamp))];
            pf=calc();out.end=[pf.cl[2].pnl,pf.cl[2].matches.map(m=>m.id),pf.cl[3].pnl,pf.cl[3].um,
              pf.op[0].q,pf.op[0].avg,pf.op[0].realized,pf.op[0].missingBuy];
            S.tr=[a,b,c,{...first,lots:['deleted']}];const bad=calc().cl[0];
            out.missing=[bad.pnl,bad.lm,healthReport().iss.some(i=>i.lot&&i.msg.includes('均價'))];
            return out;
          }finally{S.tr=book}
        }""")
        self.assertEqual(out["first"], [5.4,20,180,75,{"a":4.5,"b":3,"c":1.5}])
        for actual, expected in zip(out["mixed"], [1.5,3.5,112,37,7,104,50,42.4]):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(out["before"], [{"a":4.5,"b":3,"c":1.5,"d":3}, {"a":3,"b":2,"d":2}])
        self.assertEqual(out["end"], [-15,["d"],-10,2,1,9.1,17.4,True])
        self.assertEqual(out["missing"], [5.4,["deleted"],True])

    def test_holding_cost_switch_persistence_and_detail(self):
        p = self.page
        group = p.get_by_role("group", name="持倉成本顯示方式")
        basis = group.get_by_role("button", name="持倉均價")
        breakeven = group.get_by_role("button", name="累計回本價")
        card = p.locator(".hold").filter(has_text="DEMO")
        expect(basis).to_have_attribute("aria-pressed", "true")
        expect(card.locator(".hold-cost")).to_have_text("持倉均價 $14.00")
        expect(card.locator(".hold-quote")).to_contain_text("現價 $22.00")
        expect(card.locator(".hold-pnl")).to_have_text("+$24.00")
        expect(card.locator(".hold-pnlp")).to_have_text("未實現 +57.14%")
        ledger = p.evaluate("JSON.stringify(S.tr)")
        breakeven.click()
        expect(breakeven).to_have_attribute("aria-pressed", "true")
        expect(card.locator(".hold-cost")).to_have_text("累計回本價 $11.00")
        expect(card.locator(".hold-quote")).to_contain_text("現價 $22.00")
        expect(card.locator(".hold-pnl")).to_have_text("+$33.00")
        expect(card.locator(".hold-pnlp")).to_have_text("對回本價 +100.00%")
        expect(p.locator(".cost-note")).to_contain_text("右側損益改以回本價計算")
        right = card.locator(".hold-right").bounding_box()
        self.assertLessEqual(right["x"] + right["width"], p.viewport_size["width"])
        self.assertEqual(p.evaluate("JSON.stringify(S.tr)"), ledger)
        self.assertTrue(group.evaluate("""g=>[...g.querySelectorAll('button')].every(b=>{
            const box=b.getBoundingClientRect();
            return box.left>=0&&box.right<=innerWidth&&box.height>=44
        })"""))
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            group.evaluate("el=>el.scrollIntoView({block:'center'})")
            p.screenshot(path=out / f"holding-cost-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.reload()
        expect(breakeven).to_have_attribute("aria-pressed", "true")
        card.click()
        expect(p.locator(".sr").filter(has_text="每股持倉均價")).to_contain_text("$14.00")
        expect(p.locator(".sr").filter(has_text="每股累計回本價")).to_contain_text("$11.00")
        p.get_by_text("兩種成本怎麼算？", exact=True).click()
        expect(p.locator(".cost-help p").first).to_be_visible()
        p.locator(".hdr .hib").last.click()
        expect(p.locator(".sr").filter(has_text="每股累計回本價").locator(".blur")).to_have_count(1)
        p.locator(".hdr .hib").first.click()
        expect(card.locator(".hold-cost .blur")).to_have_count(1)
        basis.click()
        expect(card.locator(".hold-cost .blur")).to_have_text("$14.00")
        p.locator(".hdr .hib").first.click()
        expect(card.locator(".hold-pnlp")).to_have_text("未實現 +57.14%")
        self.assertEqual(p.evaluate("ld('pt_holding_cost','')"), "basis")

    def test_holding_cost_realized_gains_units_and_missing_buys(self):
        self.maxDiff = None
        actual = self.page.evaluate("""() => {
          const book=S.tr, base=book[0];
          const row=(symbol,action,qty,price,fee,index,cur='USD',type='stock')=>({
            ...base,id:symbol+index,symbol,action,qty,price,fee,cur,type,date:'2026-01-0'+index
          });
          try {
            S.tr=[
              row('GAIN','buy',10,20,2,1),row('GAIN','sell',10,26,1,2),row('GAIN','buy',5,30,3,3),
              row('LOSS','buy',10,20,2,1),row('LOSS','sell',10,16,1,2),row('LOSS','buy',5,30,3,3),
              row('FREE','buy',2,10,0,1),row('FREE','sell',1,32,1,2),
              row('EVEN','buy',2,10,0,1),row('EVEN','sell',1,20,0,2),
              row('GAP','sell',2,10,1,2),row('GAP','buy',3,12,0,3),
              row('2345','buy',.5,30,20,1,'TWD'),row('2345','sell',.2,40,10,2,'TWD'),
              row('4444.T','buy',3,2000,12,1,'JPY'),row('4444.T','sell',1,1600,5,2,'JPY'),
              row('COIN','buy',1000000,.00004,0,1,'USD','crypto'),
              row('COIN','sell',500000,.00006,0,2,'USD','crypto'),
              {...row('OPT:GAIN:2026-02-20:C:30:100','sell',2,1,1,1,'USD','option'),effect:'open'},
              {...row('OPT:GAIN:2026-02-20:C:30:100','buy',2,.5,1,2,'USD','option'),effect:'close'}
            ];
            const pf=calc(), display=Object.fromEntries(pf.op.map(pos=>[pos.s,[
              holdingCostValue(pos,'basis'),holdingCostValue(pos,'breakeven')
            ]]));
            S.tr.push(row('GAP','buy',2,8,0,1));
            display.repaired=holdingCostValue(calc().op.find(pos=>pos.s==='GAP'),'breakeven');
            S.tr=book.map(t=>({...t,lots:[]}));
            const average=calc().op[0];
            display.average=[holdingCostValue(average,'basis'),holdingCostValue(average,'breakeven')];
            const view=(pos,price)=>['basis','breakeven'].map(m=>{const v=holdingPnlView(pos,price,m);
              return [v.amount==null?null:Math.round(v.amount*100)/100,v.pct==null?null:Math.round(v.pct*100)/100,v.label]});
            display.pnl=Object.fromEntries(pf.op.filter(pos=>['GAIN','FREE','GAP','2345'].includes(pos.s))
              .map(pos=>[pos.s,view(pos,{GAIN:25,FREE:22,GAP:15,2345:25}[pos.s])]));
            display.pnl.noQuote=view(pf.op[0],0);
            return display;
          } finally {S.tr=book}
        }""")
        self.assertEqual(actual, {
            "GAIN": ["$30.60", "$19.20"], "LOSS": ["$30.60", "$39.20"],
            "FREE": ["$10.00", "已回本"], "EVEN": ["$10.00", "已回本"],
            "GAP": ["$12.00", "待補買入紀錄"], "repaired": "$11.00",
            "2345": ["NT$30.04", "NT$23.43"], "4444.T": ["¥2,004.00", "¥2,208.50"],
            "COIN": ["$0.00004", "$0.00002"], "average": ["$15.50", "$11.00"],
            "pnl": {
                "GAIN": [[-28, -18.3, "未實現"], [29, 30.21, "對回本價"]],
                "FREE": [[12, 120, "未實現"], [33, None, "已回本"]],
                "GAP": [[9, 25, "未實現"], [9, 25, "未實現"]],
                "2345": [[-1512, -16.78, "未實現"], [470, 6.69, "對回本價"]],
                "noQuote": [[None, None, "未實現"], [None, None, "未實現"]]
            }
        })

    def seed_strategy(self):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("""() => {
          const stock=(id,symbol,action,qty,price,fee,day)=>({id,symbol,action,qty,price,fee,
            date:'2026-11-'+day,tm:'10:00',cur:'USD',type:'stock'});
          const contract='OPT:DLEV:2026-11-20:C:60:100';
          const rows=[stock('start','DEMO','buy',10,110,2,'01'),stock('sold','DEMO','sell',10,100,3,'02'),
            stock('etf','DLEV','buy',20,50,1,'02'),stock('profit','DLEV','sell',20,60,2,'04'),
            {...stock('wo',contract,'sell',1,.80,1,'05'),type:'option',effect:'open'},
            {...stock('wc',contract,'buy',1,.40,1,'06'),type:'option',effect:'close'},
            stock('back','DEMO','buy',10,102,2,'07')];
          S.strategyDefs=DEFAULT_STRATEGIES.concat({base:'DEMO',etfs:['DLEV'],options:true});
          sv(STRATEGY_KEY,S.strategyDefs);storeTrades(rows);
          S.pr={DEMO:{p:110,at:Date.now()},DLEV:{p:60,at:Date.now()}};
          sv(PK,S.pr);render();
        }""")

    def test_strategy_rotation_summary_detail_and_privacy(self):
        self.seed_strategy()
        p = self.page
        spot = p.locator(".hold").filter(has_text="DEMO")
        expect(spot.locator(".hold-cost")).to_have_text("持倉均價 $102.20")
        original = p.evaluate("JSON.stringify(S.tr)")
        spot.click()
        expect(p.locator(".sr").filter(has_text="每股累計回本價")).to_contain_text("$112.70")
        expect(p.locator(".sr").filter(has_text="現股策略回本價")).to_contain_text("US$89.20")
        p.get_by_role("button", name="查看 DEMO 策略明細").click()
        card = p.locator("#strategy-DEMO")
        expect(card.locator(".strategy-total")).to_contain_text("+US$208.00")
        expect(card).to_contain_text("DEMO 持倉均價 $102.20")
        expect(card.locator(".strategy-pair")).to_contain_text("+US$130.00")
        expect(card.locator(".strategy-pair")).to_contain_text("+US$78.00")
        expect(card.locator("table")).to_be_visible()
        for label, value in [("DEMO 現股","−US$105.00"), ("DLEV ETF","+US$197.00"), ("DLEV 期權","+US$38.00")]:
            expect(card.get_by_role("row").filter(has_text=label)).to_contain_text(value)
        self.assertTrue(card.evaluate("""el=>[...el.querySelectorAll('th,td,button,b')].every(n=>{
            const r=n.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth
        })"""))
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            card.evaluate("el=>el.scrollIntoView({block:'center'})")
            p.screenshot(path=out / f"strategy-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        self.assertEqual(p.evaluate("JSON.stringify(S.tr)"), original)
        p.get_by_title("隱藏金額").click()
        expect(card.locator(".strategy-total .blur")).to_have_count(1)
        expect(card.locator(".strategy-reference .blur")).to_have_count(1)
        expect(card.locator("table .blur")).to_have_count(6)
        p.reload()
        expect(p.get_by_role("button", name="策略組合", exact=True)).to_have_attribute("aria-pressed","true")
        expect(card.locator(".strategy-reference")).to_contain_text("US$89.20")
        p.get_by_role("button", name="持倉均價", exact=True).click()
        expect(spot.locator(".hold-cost")).to_have_text("持倉均價 $102.20")

    def test_strategy_open_exposure_expiry_and_incomplete_positions(self):
        self.seed_strategy()
        result = self.page.evaluate("""() => {
          const book=S.tr,prices=S.pr,def=S.strategyDefs.at(-1),open=book.find(t=>t.id==='wo');
          function summary(rows,d=def){
            S.tr=rows;
            const r=strategyReport(d,calc());
            return [r.realized,r.unrealized,r.total,r.reference,r.otherOpen,r.issue,r.estimated];
          }
          try{
            const shifted=book.filter(t=>['start','sold','etf'].includes(t.id));
            const noClose=book.filter(t=>t.id!=='wc');
            const partial=book.map(t=>t.id==='wo'?{...t,qty:2,fee:2}:t);
            const expiry={...open,id:'expire',action:'buy',effect:'expire',price:0,fee:0,date:'2026-11-20'};
            const unsettled=noClose.map(t=>t.id==='wo'?{...t,symbol:'OPT:DLEV:2026-11-17:C:60:100'}:t);
            const rootOption={...open,symbol:'OPT:DEMO:2026-11-18:P:95:100',action:'buy',price:.4};
            const longClose={...rootOption,action:'sell',effect:'close',price:.5,date:'2026-11-09'};
            const fallback=summary(noClose);
            S.pr={...prices,[open.symbol]:{p:.60,at:Date.now(),src:'option-manual'}};
            const out={fallback,etfOnly:summary(shifted),openCall:summary(noClose),partial:summary(partial),
              expired:summary(partial.concat(expiry)),optionOnly:summary([open]),
              flat:summary(book.filter(t=>t.id!=='back')),noOptions:summary(book,{...def,options:false}),
              unsettled:summary(unsettled),
              more:summary(book.concat({...rootOption,id:'lp'},{...longClose,id:'lc'},
                {...open,symbol:'OPT:OTHER:2026-11-18:C:20:100',id:'outside'})),
              buyMissing:summary(book.filter(t=>t.id!=='etf')),
              openMissing:summary(book.filter(t=>t.id!=='wo')),
              loss:summary(book.filter(t=>['start','sold','back'].includes(t.id)))};
            S.pr={};out.priceMissing=summary(book);
            S.hiddenSyms=['DLEV'];out.hidden=summary(book);
            return out;
          }finally{S.tr=book;S.pr=prices;S.hiddenSyms=[]}
        }""")
        self.assertEqual(result["fallback"], [92,77,169,93,True,"",True])
        self.assertEqual(result["etfOnly"], [-105,199,94,None,True,"",False])
        self.assertEqual(result["openCall"], [92,97,189,93,True,"",False])
        self.assertEqual(result["partial"], [130,97,227,89.2,True,"",False])
        self.assertEqual(result["expired"], [209,78,287,81.3,False,"",False])
        self.assertEqual(result["optionOnly"], [0,19,19,None,True,"",False])
        self.assertEqual(result["flat"], [130,0,130,None,False,"",False])
        self.assertEqual(result["unsettled"], [92,None,None,None,True,"",False])
        self.assertEqual(result["noOptions"][:4], [92,78,170,93])
        self.assertEqual(result["more"][:4], [138,78,216,88.4])
        self.assertEqual(result["loss"][:4], [-105,78,-27,112.7])
        self.assertEqual(result["priceMissing"][:4], [130,None,None,89.2])
        for name in ["buyMissing","openMissing","hidden"]:
            self.assertEqual(result[name][:4], [None,None,None,None])
            self.assertTrue(result[name][5])

    def test_custom_strategy_settings_preserve_ledger(self):
        self.seed_strategy()
        p = self.page
        original = p.evaluate("JSON.stringify(S.tr)")
        p.get_by_role("button",name="策略組合",exact=True).click()
        p.get_by_role("button",name="管理組合",exact=True).click()
        p.get_by_role("button",name="DEMO 策略",exact=False).click()
        p.get_by_label("納入這些代號的期權").uncheck()
        p.get_by_role("button",name="儲存組合").click()
        expect(p.locator("#strategy-DEMO .strategy-reference")).to_contain_text("US$93.00")
        p.get_by_role("button",name="管理組合",exact=True).click()
        p.locator("#strategy-base").fill("other")
        p.locator("#strategy-etfs").fill("dlev")
        p.get_by_role("button",name="儲存組合").click()
        expect(p.get_by_role("alert")).to_contain_text("DLEV 已屬於其他組合")
        p.locator("#strategy-etfs").fill("otwo， oplus")
        p.get_by_role("button",name="儲存組合").click()
        p.reload()
        self.assertEqual(p.evaluate("S.strategyDefs.at(-1)"),dict(base="OTHER",etfs=["OTWO","OPLUS"],options=True))
        expect(p.locator("#strategy-DEMO .strategy-reference")).to_contain_text("US$93.00")
        p.get_by_role("button",name="管理組合",exact=True).click()
        p.get_by_role("button",name="OTHER 策略",exact=False).click()
        p.once("dialog", lambda dialog: dialog.accept())
        p.get_by_role("button",name="移除分組").click()
        self.assertFalse(p.evaluate("S.strategyDefs.some(d=>d.base==='OTHER')"))
        self.assertEqual(p.evaluate("JSON.stringify(S.tr)"), original)
        self.assertEqual(p.evaluate("S.strategyDefs.slice(0,2).map(d=>[d.base,...d.etfs])"),[["TSLA","TSLL"],["GOOGL","GGLL"]])

    def test_trade_dates_and_times_fit_their_columns(self):
        p = self.page
        viewport = dict(p.viewport_size)

        def check_columns():
            grid = p.locator(".trade-grid")
            fields = grid.locator("label > .inp").evaluate_all("""fields => fields.map(e => {
                const {x,y,width,height} = e.getBoundingClientRect();
                const label = e.parentElement.getBoundingClientRect();
                return {x,y,width,height, labelX:label.x, labelWidth:label.width};
            })""")
            bounds = grid.bounding_box()
            self.assertGreaterEqual(len(fields), 2)
            for f in fields:
                self.assertAlmostEqual(f["x"], f["labelX"], delta=1)
                self.assertAlmostEqual(f["width"], f["labelWidth"], delta=1)
                self.assertLessEqual(f["x"] + f["width"], bounds["x"] + bounds["width"] + 1)
                self.assertGreaterEqual(f["height"], 44)
            for left, right in zip(fields[::2], fields[1::2]):
                self.assertAlmostEqual(left["height"], right["height"], delta=1)
                self.assertAlmostEqual(left["width"], right["width"], delta=1)
                if p.viewport_size["width"] < 360:
                    self.assertAlmostEqual(left["x"], right["x"], delta=1)
                    self.assertLess(left["y"] + left["height"], right["y"])
                else:
                    self.assertAlmostEqual(left["y"], right["y"], delta=1)
                    self.assertLess(left["x"] + left["width"], right["x"])

        p.locator(".fab").click()
        p.locator("#f_t").fill("")
        check_columns()
        p.get_by_role("button", name="IBKR 期權", exact=True).click()
        p.locator("#opt_expiry").fill("2027-01-08")
        p.locator("#opt_tm").fill("06:43")
        check_columns()
        p.set_viewport_size(dict(width=320, height=viewport["height"]))
        p.locator("#opt_tm").fill("")
        check_columns()
        p.locator("#opt_tm").blur()
        p.get_by_role("button", name="取消", exact=True).last.click()
        expect(p.locator("#tradeSearch")).to_be_visible()

    def set_rotation_book(self, trades, quotes):
        p = self.page
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.evaluate("""([trades,quotes]) => {
          storeTrades(trades.map(([id,action,symbol,qty,price,date,tm,rotation])=>({id,action,symbol,qty,price,date,tm,
            type:'stock',cur:symCur(symbol,'USD'),u:1,...(rotation?{rotation}:{})})));
          batchQuotes=async()=>({});S.pr={};
          for(const [s,v] of Object.entries(quotes))S.pr[s]={p:v,at:Date.now()};
          S.trF={r:'all',s:'all',q:''};set({v:'trades'});
        }""", [trades, quotes])

    def test_rotation_links_when_entering_the_second_trade(self):
        p = self.page
        self.set_rotation_book([
            ["base", "buy", "AAA", 20, 80, "2026-11-01", "10:00"],
            ["far", "sell", "AAA", 1, 90, "2026-11-02", "10:00"],
            ["out", "sell", "AAA", 10, 100, "2026-11-20", "01:00"]], {"AAA": 110, "BBB": 60})
        cards = p.locator(".rotation-card")
        expect(cards).to_have_count(0)
        p.locator(".fab").click()
        p.locator("#f_s").fill("BBB")
        p.locator("#f_p").fill("50")
        p.locator("#f_q").fill("20")
        p.get_by_label("交易備註（選填）").fill("換過去")
        picks = p.locator(".rotation-pick")
        expect(picks).to_have_count(1)
        picks.click()
        expect(picks).to_have_attribute("aria-pressed", "true")
        expect(p.get_by_label("交易備註（選填）")).to_have_value("換過去")
        p.get_by_role("button", name="找更早或更晚的交易").click()
        expect(picks).to_have_count(2)
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), p.viewport_size["width"])
        p.locator("#sbtn").click()
        expect(cards).to_have_count(1)
        expect(p.locator("#tradeResults > .card")).to_have_count(3)
        expect(cards.locator(".rotation-head")).to_have_text("AAA → BBB")
        expect(cards.locator(".rotation-row")).to_have_count(2)
        expect(cards.locator(".rotation-row").first).to_contain_text("現價 $110.00 +10.00%")
        expect(cards.locator(".rotation-row").last).to_contain_text("現價 $60.00 +20.00%")
        # In: 20 x 10. Out: 10 x 10.
        expect(cards.locator(".rotation-result")).to_contain_text("多 $100.00")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), p.viewport_size["width"])
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            p.screenshot(path=out / f"rotation-card-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        self.assertEqual(p.evaluate("""() => parseImport(JSON.stringify(backupData())).tr
          .filter(t=>t.rotation).map(t=>[t.symbol,t.rotation])"""),
          [["BBB", [{"symbol": "AAA", "price": 100, "id": "out"}]]])

        # Searching for either side shows the whole swap.
        search = p.get_by_role("searchbox")
        for symbol in ("AAA", "BBB"):
            search.fill(symbol)
            expect(cards).to_have_count(1)
        search.fill("")
        p.get_by_title("隱藏金額").click()
        expect(cards.locator(".rotation-result .blur")).to_have_text("$100.00")
        expect(cards.locator(".trade-note")).to_have_count(0)
        p.get_by_title("隱藏金額").click()

        # A price correction on the other side keeps the link and uses the new price.
        cards.get_by_role("button", name="編輯 AAA").click()
        expect(p.locator(".rotation-pick[aria-pressed=true]")).to_contain_text("BBB")
        p.locator("#f_p").fill("105")
        p.locator("#sbtn").click()
        expect(cards.locator(".rotation-result")).to_contain_text("多 $150.00")

        # Either side can remove the link.
        cards.get_by_role("button", name="編輯 AAA").click()
        p.locator(".rotation-pick[aria-pressed=true]").click()
        p.locator("#sbtn").click()
        expect(cards).to_have_count(0)
        expect(p.locator("#tradeResults > .card")).to_have_count(4)
        self.assertEqual(p.evaluate("S.tr.filter(t=>t.rotation).length"), 0)

    def test_rotation_ends_at_the_swap_back(self):
        p = self.page
        self.set_rotation_book([
            ["o1", "sell", "AAA", 10, 100, "2026-11-01", "10:00"],
            ["i1", "buy", "BBB", 20, 50, "2026-11-01", "10:01", [dict(symbol="AAA", price=100, id="o1")]],
            ["o2", "sell", "BBB", 20, 45, "2026-11-10", "10:00", [dict(symbol="AAA", price=80, id="i2")]],
            ["i2", "buy", "AAA", 11, 80, "2026-11-10", "10:01"]], {"AAA": 200, "BBB": 46})
        cards = p.locator(".rotation-card")
        expect(cards).to_have_count(2)
        back = cards.last
        expect(back.locator(".rotation-head")).to_contain_text("11/10 已換回")
        expect(back).to_contain_text("換回價 $80.00 -20.00%")
        expect(back).to_contain_text("賣出價 $45.00 -10.00%")
        # In: 20 x -5. Out: 10 x -20. Today's prices play no part.
        expect(back.locator(".rotation-result")).to_contain_text("多 $100.00")
        # In: 11 x 120. Out: 20 x 1.
        expect(cards.first.locator(".rotation-result")).to_contain_text("多 $1,300.00")

        # Half swapped back: half ends there, half keeps today's prices.
        p.evaluate("storeTrades(S.tr.map(t=>t.id==='o2'?{...t,qty:10}:t));render()")
        expect(back.locator(".rotation-head")).to_contain_text("部分換回")
        # 50 for the closed half, then half of (20 x -4 - 10 x 100).
        expect(back.locator(".rotation-result")).to_contain_text("少 $490.00")

    def test_old_rotation_notes_pair_or_ask(self):
        p = self.page
        self.set_rotation_book([
            ["o1", "sell", "AAA", 10, 100, "2026-11-01", "10:00", [dict(symbol="BBB", price=50)]],
            ["i1", "buy", "BBB", 20, 50, "2026-11-01", "10:01", [dict(symbol="AAA", price=99)]],
            ["o2", "sell", "CCC", 10, 30, "2026-11-05", "10:00"],
            ["o3", "sell", "AAA", 2, 100, "2026-11-05", "10:01"],
            ["i2", "buy", "DDD", 25, 20, "2026-11-05", "10:02", [dict(symbol="CCC", price=31)]],
            ["i3", "buy", "2330", 1, 1000, "2026-11-08", "10:00"]], {"AAA": 100, "CCC": 33, "DDD": 22, "2330": 1100})
        cards = p.locator(".rotation-card")
        # An exact same-day price pairs by itself. The mistyped 99 on the other side is moot.
        expect(cards).to_have_count(1)
        expect(cards).to_contain_text("BBB")
        expect(cards.locator(".rotation-result")).to_contain_text("待報價")
        expect(cards).not_to_contain_text("還沒連到交易")
        report = p.locator(".rotation-report")
        expect(report).to_have_count(1)
        expect(report).to_contain_text("換出 CCC 當時 $31.00")
        report.get_by_role("button", name="選擇交易").click()
        expect(p.locator(".rotation-form")).to_contain_text("舊紀錄填的是 CCC $31.00")
        p.locator(".rotation-pick").filter(has_text="CCC").click()
        expect(p.locator(".rotation-form")).not_to_contain_text("舊紀錄")
        p.locator(".rotation-pick").filter(has_text="AAA").click()
        p.locator("#sbtn").click()
        expect(cards).to_have_count(2)
        expect(cards.first.locator(".rotation-head")).to_have_text("CCC＋AAA → DDD")
        # In: 25 x 2. Out: 10 x 3 + 2 x 0.
        expect(cards.first.locator(".rotation-result")).to_contain_text("多 $20.00")

        # Unselecting everything in the form drops an old pair too.
        cards.last.get_by_role("button", name="編輯 BBB").click()
        p.locator(".rotation-pick[aria-pressed=true]").click()
        p.locator("#sbtn").click()
        expect(cards).to_have_count(1)

        # Different currencies show both moves without a combined amount.
        p.evaluate("storeTrades(S.tr.map(t=>t.id==='i3'?{...t,rotation:[{symbol:'AAA',price:100,id:'o1'}]}:t));render()")
        expect(cards.filter(has_text="2330").locator(".rotation-result")).to_contain_text("幣別不同")

        # Deleting one side leaves the other as an ordinary trade.
        p.evaluate("delTrades(['o1']);render()")
        expect(cards).to_have_count(1)
        expect(p.locator(".rotation-report").filter(has_text="換出 AAA")).to_contain_text("還沒連到交易")

    def test_rotation_notes_can_be_reused_searched_edited_and_cleared(self):
        p = self.page
        note = "換倉 TSLA → IBIT\n分兩筆 <調整> & 核對"
        p.evaluate("storeTrades([{...S.tr[0],id:101,symbol:'TSLA',qty:5,price:100,fee:0.123456,feeActual:true}]);render()")
        field = p.get_by_label("交易備註（選填）")
        reuse = p.get_by_role("button", name="沿用最近備註")
        p.locator(".fab").click()
        expect(field).to_have_value("")
        expect(reuse).to_have_count(0)
        p.locator("#f_s").fill("TSLA")
        p.locator("#f_p").fill("150")
        p.locator("#f_q").fill("1")
        field.fill(note)
        p.get_by_role("button", name="賣出", exact=True).click()
        expect(field).to_have_value(note)
        p.locator("#sbtn").click()
        p.locator(".fab").click()
        p.locator("#f_s").fill("IBIT")
        p.locator("#f_p").fill("50")
        p.locator("#f_q").fill("3")
        expect(field).to_have_value("")
        reuse.click()
        expect(field).to_have_value(note)
        expect(reuse).to_be_hidden()
        p.locator("#sbtn").click()
        p.wait_for_function("S.synced && !S._syT && !S.syncing && !S.pBusy", timeout=15000)
        p.reload()
        p.locator(".nb").filter(has_text="交易").click()
        search = p.get_by_role("searchbox")
        rows = p.locator("#tradeResults .card")
        search.fill("換倉")
        expect(rows).to_have_count(2)
        expect(rows.first.locator(".trade-note")).to_contain_text("<調整> & 核對")
        search.fill("iBiT")
        expect(rows).to_have_count(2)
        search.fill("分兩筆")
        p.get_by_title("隱藏金額").click()
        expect(rows).to_have_count(0)
        p.get_by_title("隱藏金額").click()
        expect(rows).to_have_count(2)
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            p.screenshot(path=out / f"rotation-notes-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        pnl = p.evaluate("calc().cl[0].pnl")
        rows.filter(has_text="賣出").get_by_role("button", name="✏️").click()
        expect(field).to_have_value(note)
        field.fill("")
        p.locator("#sbtn").click()
        expect(rows).to_have_count(1)
        self.assertEqual(p.evaluate("calc().cl[0].pnl"), pnl)
        self.assertEqual(p.evaluate("""parseImport(JSON.stringify(backupData())).tr
            .filter(t=>t.note).map(t=>[t.symbol,t.note])"""), [["IBIT", note]])
        p.locator("#tradeSymbol").select_option("TSLA")
        rows.filter(has_text="買入").get_by_role("button", name="✏️").click()
        expect(field).to_have_value("")
        field.fill("原始持倉")
        p.locator("#sbtn").click()
        self.assertEqual(p.evaluate("""[findTr(101).note,findTr(101).fee,findTr(101).feeActual,
            calc().cl[0].pnl]"""), ["原始持倉", 0.123456, True, pnl])

    def test_trade_search(self):
        p = self.page
        p.evaluate("""storeTrades(S.tr.concat({...S.tr[0],id:'tw',symbol:'2330',cur:'TWD'}));render()""")
        p.locator(".hold").filter(has_text="DEMO").first.click()
        link = p.get_by_role("link", name="查看 TradingView 夜盤")
        expect(link).to_have_count(0)
        p.evaluate("set({v:'home',det:null})")
        p.locator(".hold").filter(has_text="2330").first.click()
        expect(link).to_have_count(0)
        p.evaluate("set({v:'home',det:null})")
        p.locator(".nb").filter(has_text="交易").click()
        search = p.get_by_role("searchbox", name="搜尋交易代號")
        symbols = p.locator("#tradeSymbol")
        rows = p.locator("#tradeResults .card")
        symbols.select_option("2330")
        expect(rows).to_have_count(1)
        search.press_sequentially("em")
        expect(search).to_be_focused()
        expect(rows).to_have_count(3)
        expect(symbols).to_have_value("all")
        search.fill(" zz ")
        expect(p.get_by_text("目前條件找不到交易")).to_be_visible()
        search.fill("")
        expect(rows).to_have_count(4)
        search.fill("33")
        expect(rows).to_have_count(1)
        p.locator("select").first.select_option("today")
        expect(rows).to_have_count(0)
        expect(search).to_have_value("33")
        symbols.select_option("DEMO")
        expect(search).to_have_value("")

    def test_japan_trade_price_currency_and_sale_fees(self):
        p = self.page
        p.evaluate("S.jpyRate=150; S.rate=30")
        p.locator(".fab").click()
        p.get_by_role("button", name="日股").click()
        p.locator("#f_s").fill("7203")
        p.locator("#f_p").fill("3000")
        p.locator("#f_q").fill("100")
        p.locator("#f_fe").fill("150")
        expect(p.locator("#ftot")).to_contain_text("¥300,000")
        p.locator("#sbtn").click()
        self.assertEqual(p.evaluate("calc().op.find(x=>x.cur==='JPY').c"), 300150)
        self.assertEqual(p.evaluate("S.tr.at(-1).symbol"), "7203.T")
        self.assertTrue(p.evaluate("validImportTrade(S.tr.at(-1)) && isJP('130A.T')"))
        p.evaluate("""storeTrades(S.tr.concat({...S.tr.at(-1),symbol:'7203',id:'tw2',cur:'TWD'},
            {...S.tr.at(-1),action:'sell',qty:50,price:3100,fee:80,fr:0,id:'jsale'}));
            S.pr['7203.T']={p:3200,pc:3000};snapHistory();""")
        self.assertEqual(p.evaluate("calc().cl.find(x=>x.id==='jsale').pnl"), 4845)
        self.assertEqual(p.evaluate("calc().op.find(x=>x.s==='7203.T').q"), 50)
        self.assertEqual(p.evaluate("toDisp(15000,'JPY')"), 100)
        self.assertAlmostEqual(p.evaluate("ld(HK,[]).at(-1).u"), 3200*50/150+66)
        self.assertEqual(p.evaluate("S.cur='TWD';toDisp(15000,'JPY')"), 3000)
        p.evaluate("quickTrade('7203.T','sell')")
        expect(p.locator("#fHint")).to_contain_text("可賣 50")
        expect(p.locator("#fPL")).to_contain_text("¥")

    def test_overnight_price_updates_position(self):
        p = self.page
        p.clock.set_fixed_time("2026-11-24T10:00:00+08:00")
        p.wait_for_function("!S.pBusy")
        p.evaluate("""batchQuotes=async (syms,night)=>{
            if(!night)throw Error('night session missing');
            return {DEMO:{p:32,prev:25,rp:25,ts:Date.now()/1000-120,src:'y-night',sess:'overnight'}};
        };fetchPrices(false)""")
        p.wait_for_function("!S.pBusy && gp('DEMO')===32")
        expect(p.locator(".hold").filter(has_text="DEMO").first).to_contain_text("夜盤")
        p.locator(".hold").filter(has_text="DEMO").first.click()
        expect(p.get_by_text("Yahoo 夜盤成交", exact=True)).to_be_visible()
        expect(p.get_by_text("$96.00", exact=True).first).to_be_visible()
        p.evaluate("""batchQuotes=async()=>({DEMO:{p:20,ts:Date.now()/1000-4000,sess:'closed'}});
            fetchPrices(false)""")
        p.wait_for_function("!S.pBusy")
        self.assertEqual(p.evaluate("gp('DEMO')"),32)
        self.assertEqual(p.evaluate("overnightStart(Date.parse('2026-11-21T02:00:00Z'))"),0)

    def test_ibkr_short_call_entry_mark_buyback_and_statement(self):
        p = self.page
        p.locator(".fab").click()
        p.get_by_role("button", name="IBKR 期權", exact=True).click()
        expect(p.locator("[name=mode]")).to_have_value("STO")
        expect(p.locator("[name=right]")).to_have_value("C")
        p.locator("#opt_root").fill("demo")
        p.locator("#opt_expiry").fill("2026-12-18")
        p.locator("#opt_strike").fill("25")
        p.locator("#opt_qty").fill("2")
        p.locator("#opt_price").fill("1.5")
        p.locator("#opt_fee").fill("2")
        p.locator("#opt_date").fill("2026-11-17")
        p.get_by_label("交易備註（選填）").fill("換倉後賣出 Call")
        expect(p.locator("#opt_preview")).to_have_text("淨收 US$298.00")
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            p.locator("#opt_root").scroll_into_view_if_needed()
            p.screenshot(path=out / f"options-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        self.assertTrue(p.evaluate("""[...document.querySelectorAll('#optionForm input')].every(e=>{
            const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+1})"""))
        p.get_by_role("button", name="儲存期權交易").click()
        expect(p.locator("#tradeResults")).to_contain_text("賣出開倉")
        p.locator("#tradeSearch").fill("換倉")
        expect(p.locator("#tradeResults .card")).to_have_count(1)
        p.get_by_role("button", name="編輯期權").click()
        expect(p.get_by_label("交易備註（選填）")).to_have_value("換倉後賣出 Call")
        p.get_by_label("交易備註（選填）").fill("換倉後的備兌 Call")
        p.get_by_role("button", name="儲存期權交易").click()
        expect(p.locator("#tradeResults .trade-note")).to_contain_text("換倉後的備兌 Call")
        self.assertEqual(p.evaluate("calc().op.map(x=>[x.s,x.q])"), [["DEMO", 3]])
        self.assertEqual(p.evaluate("calc().options.unrealized"), -2)
        self.assertEqual(p.evaluate("healthReport().iss.filter(x=>x.lv===0).length"), 0)
        p.locator(".nb").filter(has_text="總覽").click()
        p.locator(".opt-row").click()
        p.locator("input[name=mark]").fill("0.90")
        p.get_by_role("button", name="儲存權利金現價").click()
        self.assertEqual(p.evaluate("calc().options.unrealized"), 118)
        p.get_by_role("button", name="買回平倉", exact=True).click()
        expect(p.get_by_label("交易備註（選填）")).to_have_value("")
        p.get_by_role("button", name="沿用最近備註").click()
        expect(p.get_by_label("交易備註（選填）")).to_have_value("換倉後的備兌 Call")
        p.get_by_label("交易備註（選填）").fill("回補一口")
        expect(p.locator("[name=mode]")).to_have_value("BTC")
        expect(p.locator("#opt_qty")).to_have_value("2")
        p.locator("#opt_qty").fill("1")
        p.locator("#opt_price").fill("0.50")
        p.locator("#opt_fee").fill("1")
        expect(p.locator("#opt_preview")).to_have_text("淨付 US$51.00")
        p.get_by_role("button", name="儲存期權交易").click()
        self.assertEqual(p.evaluate("""() => {const b=calc().options,g=[...b.groups.values()][0];
            return [g.qty,g.basis,g.value,g.unrealized,g.realized,g.cash]}"""), [-1, -149, -90, 59, 98, 247])
        self.assertEqual(p.evaluate("ld(HK,[]).at(-1).u"), 66 - 90)
        self.assertEqual(p.evaluate("calc().op[0].q"), 3)
        p.locator(".nb").filter(has_text="平倉").click()
        p.locator(".hold").filter(has_text="Call").click()
        expect(p.locator("#app")).to_contain_text("US$98.00")
        expect(p.locator(".trade-note")).to_contain_text("回補一口")
        self.assertEqual(p.evaluate("parseImport(JSON.stringify(backupData())).tr.length"), 5)
        p.evaluate("syncNow()")
        p.wait_for_function("!S.syncing && !S._syT")
        p.reload()
        expect(p.locator(".opt-row")).to_contain_text("賣方")
        self.assertEqual(p.evaluate("calc().options.closed[0].pnl"), 98)

    def test_option_only_auto_quote_on_open_and_manual_refresh(self):
        p = self.page
        key = "OPT:FTEST:2026-11-27:C:18:100"
        ticker = "FTEST261127C00018000"
        trade = dict(id="short", symbol=key, type="option", cur="USD", broker="IBKR",
                     effect="open", action="sell", date="2026-11-17", price=0.75, qty=4)
        # Seed the new document before its first refresh. A response from the
        # previous document must never be part of this option-only fixture.
        p.wait_for_function("S.synced && !S.syncing && !S.pBusy && !S._syT")
        p.add_init_script("localStorage.setItem('pt_t9',JSON.stringify(%s));localStorage.setItem('pt_p9','{}')" % json.dumps([trade]))
        quote_time = p.evaluate("Math.floor(Date.now()/1000)-960")
        quotes = {ticker: dict(p=0.31, ts=quote_time, src="meta", sess="regular")}
        queries = []

        def market(route):
            query = parse_qs(urlsplit(route.request.url).query)
            queries.append(query)
            route.fulfill(json=dict(ok=True, q=quotes))

        p.route("**/gas?action=quotes&**", market)
        p.reload()
        row = p.locator(".opt-row")
        expect(row).to_contain_text("Yahoo 市場成交")
        expect(row).to_contain_text("約延遲 15 分鐘")
        expect(row).to_contain_text("US$0.31")
        self.assertTrue(queries)
        self.assertTrue(all(q["syms"] == [ticker] and "night" not in q for q in queries))
        self.assertEqual(p.evaluate("s=>S.pr[s].at", key), quote_time * 1000)
        self.assertAlmostEqual(p.evaluate("calc().options.value"), -124)
        self.assertAlmostEqual(p.evaluate("calc().options.unrealized"), 176)
        row.click()
        expect(p.locator("#app")).to_contain_text("11/20")
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            p.screenshot(path=out / f"option-quote-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth<=innerWidth"))
        update = p.get_by_role("button", name="更新期權報價")
        quotes.clear()
        update.click()
        expect(p.get_by_text("行情來源暫無這張合約的成交資料，沿用上方估值。")).to_be_visible()
        self.assertEqual(p.evaluate("s=>ld(PK,{})[s].at", key), quote_time * 1000)
        p.locator("input[name=mark]").fill("0.29")
        p.get_by_role("button", name="儲存權利金現價").click()
        quotes[ticker] = dict(p=0.31, ts=quote_time, src="meta")
        update.click()
        expect(p.locator("#app")).to_contain_text("沿用上方估值")
        self.assertEqual(p.evaluate("s=>S.pr[s].src", key), "option-manual")
        p.clock.set_fixed_time("2026-11-20T02:00:00+08:00")
        quotes[ticker] = dict(p=0.21, ts=p.evaluate("Math.floor(Date.now()/1000)-901"), src="meta")
        update.click()
        p.wait_for_function("!S.pBusy && calc().options.value===-84")
        self.assertAlmostEqual(p.evaluate("calc().options.unrealized"), 216)
        self.assertEqual(p.evaluate("calc().options.groups.values().next().value.realized"), 0)

    def test_option_poll_updates_again_without_a_tap(self):
        p = self.page
        p.clock.install(time="2026-11-20T01:23:45+08:00")
        p.clock.pause_at("2026-11-20T01:24:00+08:00")
        p.evaluate("""() => {
            const open={id:'a-call',symbol:'OPT:TSLL:2026-11-27:C:10:100',type:'option',cur:'USD',
              action:'sell',effect:'open',price:0.41,qty:1,date:'2026-11-17'};
            storeTrades(S.tr.concat(open,{...open,id:'a-put',symbol:'OPT:TSLL:2026-11-27:P:10:100'}));
        }""")
        ticker = "TSLL261127C00010000"
        stamp = p.evaluate("Math.floor(Date.now()/1000)")
        call = dict(p=0.30, ts=stamp - 900, src="meta")
        stock = dict(p=25, ts=stamp, src="meta", sess="regular")
        queries = []

        def market(route):
            queries.append(parse_qs(urlsplit(route.request.url).query)["syms"][0].split(","))
            route.fulfill(json=dict(ok=True, q={ticker: call, "DEMO": stock}))

        p.route("**/gas?action=quotes&**", market)
        p.reload()
        p.clock.fast_forward(2100)
        row = p.locator(".opt-row").filter(has_text="Call")
        expect(row).to_contain_text("US$0.3")
        call.update(p=0.20, ts=stamp-840)
        stock.update(p=26, ts=stamp+60)
        p.clock.fast_forward(61000)
        expect(row).to_contain_text("US$0.2")
        self.assertEqual(p.evaluate("gp('DEMO')"), 26)
        expect(p.locator(".opt-row").filter(has_text="Put")).to_contain_text("依你的成交價估算")
        self.assertGreaterEqual(sum({ticker,"TSLL261127P00010000","DEMO"} <= set(q) for q in queries), 2)

    def test_option_contract_filter_and_night_requests(self):
        result = self.page.evaluate("""async () => {
          const now=Date.parse('2026-11-20T01:00:00+08:00'); // Still Nov 19 in New York.
          const base='OPT:TSLL:2026-11-19:C:10:100',put='OPT:TSLL:2026-11-27:P:10.125:100';
          const keys=[base,put,'OPT:TSLL:2026-11-18:C:10:100','OPT:TSLL:2026-11-19:C:10:10',
            'OPT:TSLL:2026-11-19:C:10.0004:100','OPT:TSLL:2026-11-19:C:100000:100',
            'OPT:BRK.B:2026-11-19:C:10:100','OPT:TSLL:2026-11-27:C:11:100'];
          const book={groups:new Map(keys.map((s,i)=>[s,{s,contract:optionContract(s),qty:i===7?0:-1}]))};
          const eligible=optionQuoteRequests(book,now,false,{}),calls=[];
          batchQuotes=async (syms,night)=>{calls.push([syms,!!night]);return {}};
          await portfolioQuotes(['TSLL'],eligible,true);
          return [eligible.map(x=>x.ticker),calls,
            optionQuoteRequests(book,now,true,{[base]:now-59000,[put]:now-61000}).map(x=>x.symbol),
            optionQuoteSymbol(optionContract('OPT:TSLL1:2027-01-15:P:12.5:100'))];
        }""")
        symbols = ["TSLL261119C00010000", "TSLL261127P00010125"]
        self.assertEqual(result, [symbols, [[["TSLL"], True], [symbols, False]],
                                  ["OPT:TSLL:2026-11-27:P:10.125:100"], "TSLL1270115P00012500"])

    def test_option_market_time_wins_over_download_order(self):
        result = self.page.evaluate("""async () => {
          const s='OPT:TSLL:2026-11-27:C:10:100',ticker='TSLL261127C00010000';
          const t=Math.floor(Date.now()/1000);
          const open={id:'o',symbol:s,type:'option',cur:'USD',action:'sell',effect:'open',
            date:'2026-11-17',qty:1,price:0.41};
          S.tr=[open,...S.tr];const items=[{symbol:s,ticker}];
          const check=q=>{let np={...S.pr};const count=applyOptionQuotes(items,{[ticker]:q},np);
            S.pr=np;return [count,S.pr[s]?.p??null]};
          const good={p:0.31,ts:t-1200,src:'meta'};
          const rejected=[{...good,p:0},{...good,ts:t+1},{...good,src:'y-night'},
            {...good,ts:null},{...good,ts:1}].map(check);
          const first=check(good);
          let resume;batchQuotes=async()=>({[ticker]:{...good,p:0.22,ts:t-900}});
          fetchRate=async()=>{};fetchOne=()=>new Promise(resolve=>{resume=resolve});
          fetchPrices(false);
          for(let i=0;!resume&&i<100;i++)await new Promise(resolve=>setTimeout(resolve,10));
          if(!resume)throw Error('Stock fallback did not start');
          S.pr[s]={p:0.28,src:'option-manual',at:t*1000};resume({p:23,t});
          for(let i=0;S.pBusy&&i<100;i++)await new Promise(resolve=>setTimeout(resolve,10));
          if(S.pBusy)throw Error('Quote refresh did not finish');
          const after=[S.pr[s].p,S.pr[s].src,S.pr.DEMO.p,S.optionQuoteStatus[s]];
          S.tr.push({...open,id:'c',action:'buy',effect:'close',date:'2026-11-18'});
          const closed=check(good);
          return [rejected,first,after,closed];
        }""")
        self.assertEqual(result, [[[0, None]] * 5, [1, 0.31], [0.28, "option-manual", 23, "older"], [0, 0.28]])

    def test_option_fifo_contract_identity_fees_and_expiry(self):
        p = self.page
        result = p.evaluate("""() => {
          const symbol='OPT:DEMO1:2026-11-20:P:25.5:10';
          const base={type:'option',symbol,action:'buy',effect:'open',cur:'USD',date:'2026-11-10',id:'a',price:2,qty:2,fee:2};
          const b={...base,id:'b',date:'2026-11-11',price:4,qty:2};
          const sale={...b,id:'c',date:'2026-11-18',action:'sell',effect:'close',price:5,qty:3,fee:3};
          const expire={...sale,id:'d',date:'2026-11-20',effect:'expire',qty:1,price:0,fee:0};
          const other=['OPT:DEMO1:2026-11-20:C:25.5:10','OPT:DEMO1:2026-11-20:P:26:10',
            'OPT:DEMO1:2026-11-27:P:25.5:10','OPT:DEMO1:2026-11-20:P:25.5:100'].map(
            (s,i)=>({...base,symbol:s,id:'ind'+i,action:'sell',qty:1,fee:0}));
          const rows=[sale,b,expire,base,...other],book=optionBook(rows,{});
          return [book.groups.size,book.groups.get(symbol).qty,book.closed.map(c=>c.pnl),
            book.closed[0].matches.map(m=>m.qty),book.issues.size,
            parseImport(JSON.stringify(rows)).tr.length,
            validImportTrade({...expire,effect:'open'}),validImportTrade({...base,qty:0.5}),
            optionBook([sale],{}).issues.has('c'),optionBook([base,{...b,action:'sell'}],{}).issues.has('b')];
        }""")
        self.assertEqual(result, [5, 0, [64, -41], [2, 1], 0, 8, False, False, True, True])

    def test_option_edit_delete_recover_and_reject_excess_close(self):
        p = self.page
        p.evaluate("""storeTrades(S.tr.concat({type:'option',id:'opt-open',broker:'IBKR',action:'sell',
            effect:'open',symbol:'OPT:DEMO:2026-11-19:C:25:100',cur:'USD',date:'2026-11-10',qty:2,price:1,fee:2}));
            set({v:'trades'})""")
        p.get_by_role("button", name="編輯期權").click()
        p.locator("#opt_price").fill("1.25")
        p.get_by_role("button", name="儲存期權交易").click()
        p.get_by_role("button", name="刪除期權").click()
        p.locator(".modal").get_by_role("button", name="刪除", exact=True).click()
        p.locator(".nb").filter(has_text="總覽").click()
        self.menu("備份與復原")
        p.get_by_role("button", name="檢視並復原").click()
        expect(p.locator(".modal")).to_contain_text("賣出開倉")
        p.get_by_role("button", name="補入 1 筆").click()
        p.get_by_role("button", name="返回總覽").click()
        p.locator(".opt-row").click()
        p.get_by_role("button", name="登記到期歸零").click()
        p.locator("#opt_qty").fill("3")
        seen = []
        def dismiss(dialog):
            seen.append(dialog.message)
            dialog.dismiss()
        p.once("dialog", dismiss)
        p.get_by_role("button", name="儲存期權交易").click()
        self.assertIn("平倉口數超過", seen[0])
        p.locator("#opt_qty").fill("2")
        p.get_by_role("button", name="儲存期權交易").click()
        self.assertEqual(p.evaluate("calc().options.closed[0].pnl"), 248)
        self.assertEqual(p.evaluate("calc().op[0].q"), 3)
        expect(p.locator("#tradeResults")).to_contain_text("到期歸零")

    def test_import_only_previewed_rows(self):
        p = self.page
        self.menu("匯入合併")
        src = {"trades": [dict(BOOK[0], price=999, u=9999999999999),
                          dict(BOOK[0], id="new", symbol="TEST")], "del": {"sale": 1}}
        p.locator("#imp_file").set_input_files(dict(
            name="sample.json", mimeType="application/json", buffer=json.dumps(src).encode()))
        p.get_by_role("button", name="補入 1 筆").click()
        self.assertEqual(p.evaluate("[findTr('lot1').price,findTr('sale').qty,S.tr.length]"), [10, 1, 4])
        self.assertEqual(p.evaluate("ld(DK,{})"), {})

    def test_daily_retention_recovery_and_export(self):
        p = self.page
        self.assertEqual(p.evaluate("ld(backupDays()[0],{}).trades.length"), 3)
        p.evaluate("""for(let i=1;i<=8;i++){let day='2026-11-'+String(i).padStart(2,'0');
            sv(DAY_PREFIX+day,backupData())}S._backupDay=null;backupToday();
            delTrades(['lot2']);delTrades(['lot1'])""")
        self.assertEqual(len(p.evaluate("backupDays()")), 7)
        self.menu("備份與復原")
        p.get_by_role("button", name="2026-11-20", exact=True).click()
        p.get_by_role("button", name="補入 2 筆").click()
        self.assertEqual(p.evaluate("calc().cl[0].pnl"), 9)
        p.get_by_role("button", name="2026-11-20", exact=True).click()
        expect(p.get_by_role("button", name="補入 0 筆")).to_be_disabled()
        p.get_by_role("button", name="取消").click()
        p.evaluate("Object.defineProperty(navigator,'canShare',{value:()=>false})")
        with p.expect_download() as result:
            p.get_by_role("button", name="匯出 2026-11-20", exact=True).click()
        payload = json.loads(result.value.path().read_text(encoding="utf-8"))
        self.assertEqual(payload["trades"], BOOK)
        self.assertNotIn("pt_fk", payload)
        self.assertIn("prices", payload)

    def export_page(self, user_agent, mobile):
        ctx = self.browser.new_context(user_agent=user_agent, is_mobile=mobile, has_touch=mobile,
                                       viewport=dict(width=390, height=844) if mobile else dict(width=1280, height=800),
                                       timezone_id="Asia/Taipei", locale="zh-TW", accept_downloads=True)
        self.addCleanup(ctx.close)
        ctx.route("**/*", self.route)
        page = ctx.new_page()
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.set_default_timeout(6000)
        page.add_init_script("""for(const [k,v] of Object.entries(%s))localStorage.setItem(k,JSON.stringify(v));
            navigator.canShare=()=>true;window.shared=0;
            navigator.share=()=>{window.shared++;return Promise.resolve()};""" % json.dumps(
            {"pt_fk": "test-only", "pt_gs": ORIGIN + "/gas", "pt_t9": BOOK}))
        page.goto(ORIGIN + "/")
        page.wait_for_function("S.synced && !S.syncing")
        page.get_by_title("選單").click()
        return page

    def test_desktop_export_downloads_even_when_share_is_available(self):
        page = self.export_page("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0 Safari/537.36", False)
        with page.expect_download() as result:
            page.locator(".dd-item").filter(has_text="匯出備份").click()
        self.assertTrue(result.value.suggested_filename.startswith("portfolio-backup-"))
        self.assertEqual(json.loads(result.value.path().read_text(encoding="utf-8"))["trades"], BOOK)
        self.assertEqual(page.evaluate("shared"), 0)

    def test_iphone_export_keeps_share_sheet(self):
        page = self.export_page("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1", True)
        page.locator(".dd-item").filter(has_text="匯出備份").click()
        page.wait_for_function("shared===1")

    def test_pending_sync_keeps_concurrent_changes(self):
        p = self.page
        p.wait_for_function("!S.syncing")
        p.evaluate("""window.sent=[];window.pending=null;
            gasFetch=async function(url,opts){
              if(opts.method!=='POST')return {ok:true,trades:'[]',version:'v12'};
              const data=JSON.parse(opts.body); sent.push(data);
              if(sent.length===1) await new Promise(resolve=>window.pending=resolve);
              return Object.assign({ok:true,merged:true},data);
            };syncNow()""")
        p.wait_for_function("typeof pending==='function'")
        p.evaluate("""storeTrades(S.tr.concat(Object.assign({},S.tr[0],{id:'late'})));
            fixTradeDate('sale','2026-01-03');delTrades(['lot1']);pending()""")
        p.wait_for_function("!S.syncing")
        self.assertEqual(p.evaluate("[!!findTr('late'),!!findTr('lot1'),findTr('sale').date]"),
                         [True, False, "2026-01-03"])
        p.wait_for_function("sent.length>=2")
        self.assertIn("lot1", p.evaluate("JSON.parse(sent[1].del)"))
        self.assertIn("late", p.evaluate("JSON.parse(sent[1].trades).map(t=>t.id)"))

    def test_phone_layout_local_day_and_private_mode(self):
        p = self.page
        p.evaluate("snapHistory()")
        self.assertEqual(p.evaluate("ld(HK,[]).slice(-1)[0].d"), "2026-11-20")
        p.get_by_title("隱藏金額").click()
        expect(p.locator(".blur").first).to_be_visible()
        self.menu("資料健檢")
        expect(p.get_by_text("逐檔對帳", exact=False)).to_be_visible()
        p.evaluate("set({v:'home'})")
        self.menu("備份與復原")
        if os.getenv("SCREENSHOT_DIR"):
            out = Path(os.environ["SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            p.screenshot(path=out / f"recovery-{self.browser.browser_type.name}-{p.viewport_size['width']}.png")
        self.assertTrue(p.evaluate("""[...document.querySelectorAll('.bak-row button,.hdr button')].every(b=>{
            const r=b.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.width>0
        })"""))
        self.assertFalse(p.evaluate("[...document.querySelectorAll('#app *')].some(e=>getComputedStyle(e).position==='fixed')"))
        p.get_by_role("button",name="返回總覽").click()
        p.locator(".fab").click()
        p.locator("#f_s").fill("DEMO")
        p.locator("#f_q").focus()
        p.locator("#f_q").blur()
        p.get_by_role("button", name="取消", exact=True).click()
        expect(p.get_by_title("選單")).to_be_visible()

    def test_bad_cloud_data_leaves_ledger_intact(self):
        p = self.page
        p.wait_for_function("!S.syncing")
        p.evaluate("""window.writes=0;gasFetch=async function(url,opts){
            if(opts.method==='POST')writes++;
            return {ok:true,trades:'[]',del:'unreadable',version:'v12'};
        };syncNow()""")
        p.wait_for_function("!S.syncing")
        self.assertEqual(p.evaluate("[S.syncErr.kind,writes,S.tr.length,ld(TK,[]).length]"),
                         ["data", 0, 3, 3])

    def test_storage_failure_and_clear_scope(self):
        p = self.page
        self.assertTrue(p.evaluate("""() => {
            const write=Storage.prototype.setItem;const before=JSON.stringify(S.tr);
            Storage.prototype.setItem=function(k,v){if(k===TK)throw Error();write.call(this,k,v)};
            const ok=storeTrades([]);Storage.prototype.setItem=write;
            return !ok&&JSON.stringify(S.tr)===before&&JSON.stringify(ld(TK,[]))===before;
        }"""))
        p.evaluate("localStorage.setItem('other-app','keep')")
        p.once("dialog", lambda d: d.accept())
        with p.expect_event("load"):
            p.evaluate("setTimeout(clearCfg,0)")
        expect(p.get_by_text("首次設定", exact=True)).to_be_visible()
        self.assertEqual(p.evaluate("localStorage.getItem('other-app')"), "keep")
        self.assertIsNone(p.evaluate("localStorage.getItem(TK)"))


if __name__ == "__main__":
    unittest.main()
