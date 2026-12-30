import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

// Exercise the actual code that the settings page copies to Apps Script.
const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
new vm.Script(script);
const merge = script.slice(script.indexOf("function mergeCore("), script.indexOf("function trDesc("));
const gasCode = script.slice(script.indexOf("function gasCode(){"), script.indexOf("function copyGAS("));
const gas = vm.runInNewContext(merge + gasCode + ";gasCode()");
assert.equal(gas.trim(), readFileSync(new URL("../Code.gs", import.meta.url), "utf8").replace(/\r\n/g, "\n").trim());
const rows = [];
let locked = false;
const sheet = {
  getLastRow: () => rows.length,
  getRange(row, col, height, width) {
    const values = () => Array.from({ length: height }, (_, i) =>
      Array.from({ length: width }, (_, j) => rows[row - 1 + i]?.[col - 1 + j] ?? ""));
    const write = (matrix) => matrix.forEach((line, i) => {
      const target = rows[row - 1 + i] ??= [];
      line.forEach((v, j) => { target[col - 1 + j] = v; });
    });
    return { getValues: values, setValues: write, clearContent() { write(values().map(r => r.map(() => ""))); } };
  },
};
const services = {
  SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: () => sheet }), flush() {} },
  LockService: { getScriptLock: () => ({
    waitLock() { assert.equal(locked, false); locked = true; },
    releaseLock() { locked = false; },
  }) },
  Utilities: { formatDate: (date, zone, pattern) => {
    assert.equal(pattern, "yyyy-MM-dd");
    return new Intl.DateTimeFormat("en-CA", { timeZone: zone }).format(date);
  } },
  ContentService: {
    MimeType: { JSON: "json" },
    createTextOutput: text => ({ setMimeType: () => JSON.parse(text) }),
  },
};
const server = vm.createContext(services);
vm.runInContext(gas, server);
function post(trades, del = {}, prices = {}) {
  return server.doPost({ postData: { contents: JSON.stringify({
    trades: JSON.stringify(trades), del: JSON.stringify(del), prices: JSON.stringify(prices), history: "[]",
  }) } });
}
function read() { return server.doGet({ parameter: { action: "read" } }); }
const buy = { id: "original", symbol: "TEST", action: "buy", qty: 1, price: 10, date: "2026-01-01" };
assert.equal(server.doGet({ parameter: { action: "ping" } }).version, "v14.3");
assert.equal(post([buy]).ok, true);
const other = { ...buy, id: "other", price: 12 };
assert.equal(post([other]).n, 2);
assert.equal(post([{ ...buy, price: 15, u: 2 }]).n, 2);
assert.equal(JSON.parse(post([buy]).trades).find(t => t.id === buy.id).price, 15);
post([], { original: 3 });
post([buy]);  // A device still has the old copy.
assert.deepEqual(JSON.parse(read().trades).map(t => t.id), ["other"]);
post([{ ...buy, id: "original-r", u: 4 }]);
post([buy, other]);
assert.deepEqual(JSON.parse(read().trades).map(t => t.id), ["other", "original-r"]);
assert.deepEqual(JSON.parse(read().del), { original: 3 });
assert.equal(locked, false);
const contract = "OPT:DEMO:2026-11-20:C:25:100";
const sellCall = {id:"sc",type:"option",broker:"IBKR",symbol:contract,cur:"USD",date:"2026-11-18",
  effect:"open",action:"sell",price:1.25,qty:1,fee:1,seq:10};
const mark = { p:0.45,at:100,src:"option-manual" };
post([sellCall], {}, {[contract]:mark});
const expiry = {...sellCall,id:"exp",date:"2026-11-20",effect:"expire",action:"buy",price:0,fee:0,seq:20};
post([expiry]);
post([other]);
assert.deepEqual(JSON.parse(read().trades).filter(t=>t.type==="option"), [sellCall,expiry]);
assert.deepEqual(JSON.parse(read().prices)[contract], mark);
const estimated={...sellCall,id:"estimated",fee:1.98,feeEstimateRate:1.58661,u:5};
const estimatedStock={...other,id:"estimated-stock",fee:0.50,fr:0.00496,feeEstimateRate:0.00496};
post([estimated,estimatedStock]);
let syncedFees=JSON.parse(read().trades);
assert.deepEqual(syncedFees.find(t=>t.id===estimated.id),estimated);
assert.deepEqual(syncedFees.find(t=>t.id===estimatedStock.id),estimatedStock);
const actual={...sellCall,id:estimated.id,fee:0,u:6};
post([actual]);
post([estimated]);
assert.deepEqual(JSON.parse(read().trades).find(t=>t.id===actual.id),actual);
const notedStock={...estimatedStock,note:"換倉 TEST → DEMO",rotation:[{symbol:"TEST",price:50}],u:8};
const notedCall={...actual,note:"回補一口",u:8};
post([notedStock,notedCall]);
post([estimatedStock,actual]);
const withNotes=JSON.parse(read().trades);
assert.deepEqual(withNotes.find(t=>t.id===notedStock.id),notedStock);
assert.deepEqual(withNotes.find(t=>t.id===notedCall.id),notedCall);
const clearedNote={...estimatedStock,u:9};
post([clearedNote]);
post([notedStock]);
assert.deepEqual(JSON.parse(read().trades).find(t=>t.id===clearedNote.id),clearedNote);
const market = {p:0.32,at:120000,qt:120,src:"option-yahoo"};
post([],{}, {[contract]:market});
post([],{}, {[contract]:mark});
assert.deepEqual(JSON.parse(read().prices)[contract],market);
const manual = {...mark,at:130000};
post([],{}, {[contract]:manual});
post([],{}, {[contract]:market});
assert.deepEqual(JSON.parse(read().prices)[contract],manual);
const openingKey="@account:opening",repayKey="@account:repay";
const opening={kind:"balance",broker:"IBKR",basis:"net",cur:"USD",amount:-40,date:"2026-11-01",tm:"10:00",at:100};
const repayment={kind:"repay",broker:"IBKR",symbol:"DEMO",cur:"USD",amount:20,date:"2026-11-02",tm:"15:00",at:102};
const classified={...clearedNote,broker:"CATHAY",u:12};
post([classified],{}, {[openingKey]:opening});
post([clearedNote],{}, {[repayKey]:repayment});
assert.deepEqual(JSON.parse(read().trades).find(t=>t.id===classified.id),classified);
assert.deepEqual(JSON.parse(read().prices)[openingKey],opening);
assert.deepEqual(JSON.parse(read().prices)[repayKey],repayment);
const voided={voided:true,at:103};
post([],{}, {[repayKey]:voided});
post([],{}, {[repayKey]:repayment});
assert.deepEqual(JSON.parse(read().prices)[repayKey],voided);
const usdCorrection={kind:"wallet",broker:"IBKR",cur:"USD",amount:-7000,date:"2026-11-19",tm:"15:45",
  at:200,recordedAt:198,seen:["recent-sale"]};
const checkpoint={"@account:usd-correction":usdCorrection};
const holding={kind:"cathay",symbol:"SAMPLE",cur:"USD",qty:2,price:50,date:"2026-11-19",tm:"15:45",at:201};
const positionKey="@account:cathay-SAMPLE", secondKey="@account:cathay-OTHER";
const otherHolding={...holding,symbol:"OTHER",qty:1,at:202};
delete otherHolding.price;
const funded={...buy,id:"funded",broker:"IBKR",fd:"margin",marginPct:40,enteredAt:200,enteredLocal:"2026-11-19 15:45"};
post([funded],{}, {...checkpoint,[positionKey]:holding});
post([],{}, {[secondKey]:otherHolding});
const updated={...holding,qty:3,at:203};
delete updated.price;
post([],{}, {[positionKey]:updated});
post([],{}, {[positionKey]:holding});
let snapshots=JSON.parse(read().prices);
assert.deepEqual(snapshots[positionKey],updated);
assert.deepEqual(snapshots[secondKey],otherHolding);
assert.deepEqual(snapshots["@account:usd-correction"],usdCorrection);
assert.deepEqual(JSON.parse(read().trades).find(t=>t.id===funded.id),funded);
const soldOut={...updated,qty:0,at:204};
post([],{}, {[positionKey]:soldOut});
post([],{}, {[positionKey]:updated});
assert.deepEqual(JSON.parse(read().prices)[positionKey],soldOut);
// Options use the existing v13 chart batch, even in an options-only portfolio.
const annualKey="@account:yearCapital-2027",closeKey="@account:yearClose-2026";
const annual={kind:"yearCapital",year:2027,amount:1200,flow:null,at:220};
const close={kind:"yearClose",year:2026,amount:1000,at:215};
post([],{}, {[annualKey]:annual});
post([],{}, {[closeKey]:close,[annualKey]:{...annual,at:218,amount:800}});
assert.deepEqual(JSON.parse(read().prices)[annualKey],annual);
assert.deepEqual(JSON.parse(read().prices)[closeKey],close);
// v14: the server keeps the more complete history row, as the page does.
server.Utilities = {formatDate: (date, zone, pattern) => {
  assert.equal(zone, "Asia/Taipei"); assert.equal(pattern, "yyyy-MM-dd");
  return "2026-12-11";  // 01:00 in Taiwan, still Dec 10 in UTC
}};
function postHistory(history, today) {
  return server.doPost({ postData: { contents: JSON.stringify({
    trades: "[]", del: "{}", prices: "{}", history: JSON.stringify(history), ...(today ? {today} : {}),
  }) } });
}
const fullRow = {d:"2026-12-09",u:500,t:0,r:32,ci_u:400,ci_t:0,pnlBasis:"trades"};
const dailyRow = {d:"2026-12-09",u:480,t:0,r:32,pnl_u:60,pnl_t:0,pnlBasis:"daily"};
postHistory([fullRow]);
postHistory([dailyRow]);
assert.deepEqual(JSON.parse(read().history), [fullRow]);
postHistory([{...fullRow,u:510}]);
assert.equal(JSON.parse(read().history)[0].u, 510);
const todayRow = {d:"2026-12-11",u:600,t:0,r:32,ci_u:400,ci_t:0,pnlBasis:"trades"};
assert.ok(postHistory([todayRow], "2026-12-11").wrote.includes("C"));
// Only today's row moved: neither the sender's date nor the Taiwan fallback rewrites history.
assert.ok(!postHistory([{...todayRow,u:601}], "2026-12-11").wrote.includes("C"));
assert.ok(!postHistory([{...todayRow,u:602}]).wrote.includes("C"));
// With the UTC date the Dec 11 row looked like a past day, so every sync rewrote history.
assert.ok(postHistory([{...todayRow,u:603}], "2026-12-12").wrote.includes("C"));
// Listed and OTC boards are asked for together; whichever has the code answers.
let twUrl = "", twOpts = null;
const misReply = (body, code = 200) => ({getResponseCode: () => code, getContentText: () => JSON.stringify(body)});
server.UrlFetchApp = {fetch: (url, opts) => { twUrl = url; twOpts = opts; return misReply({msgArray:[
  {ex:"otc",c:"00679B",z:"28.40",y:"28.15",tlong:"1796970600000"}]}); }};
let tw = server.doGet({parameter:{action:"twprice",sym:"00679b"}});
assert.ok(twUrl.includes("tse_00679B.tw") && twUrl.includes("%7Cotc_00679B.tw"));
assert.equal(twOpts.muteHttpExceptions, true);
assert.deepEqual([tw.ok, tw.price, tw.yesterday, tw.traded, tw.ts, tw.board], [true, 28.40, 28.15, true, 1796970600, "otc"]);
// No trade printed in this snapshot: yesterday's close, flagged so the page keeps today's earlier print.
server.UrlFetchApp = {fetch: () => misReply({msgArray:[{ex:"tse",z:"-",y:"1040",tlong:"1796970605000"}]})};
tw = server.doGet({parameter:{action:"twprice",sym:"2330"}});
assert.deepEqual([tw.ok, tw.price, tw.yesterday, tw.traded, tw.ts], [true, 1040, 1040, false, 1796970605]);
server.UrlFetchApp = {fetch: () => misReply("busy", 503)};
assert.equal(server.doGet({parameter:{action:"twprice",sym:"2330"}}).ok, false);
assert.equal(server.doGet({parameter:{action:"twprice",sym:"2330.tw&x=1"}}).ok, false);
// YTD: Yahoo .TW, then .TWO for OTC codes, before the TWSE fallback.
const yahooTried = [];
server.UrlFetchApp = {fetch: url => {
  const path = decodeURIComponent(new URL(url).pathname);
  yahooTried.push(path.split("/").pop());
  if (path.endsWith(".TWO")) return {getResponseCode:()=>200,getContentText:()=>JSON.stringify({chart:{result:[{
    timestamp:[Date.UTC(2026,11,31,5)/1000], indicators:{quote:[{close:[180.5]}]}}]}})};
  return {getResponseCode:()=>404,getContentText:()=>""};
}};
const ytd = server.doGet({parameter:{action:"ytd",sym:"6488",mkt:"tw",year:"2027"}});
assert.deepEqual(yahooTried, ["6488.TW","6488.TWO"]);
assert.deepEqual([ytd.ok, ytd.price, ytd.ticker, ytd.baselineDate], [true, 180.5, "6488.TWO", "2026-12-31"]);
assert.equal(ytd.tried[0].src, "yahoo 6488.TW");
// The TWSE fallback only takes a plain Taiwan code.
const twseUrls = [];
server.UrlFetchApp = {fetch: url => { if (url.includes("twse.com.tw")) twseUrls.push(url);
  return {getResponseCode:()=>404,getContentText:()=>""}; }};
server.doGet({parameter:{action:"ytd",sym:"2330&date=1",mkt:"tw",year:"2027"}});
assert.deepEqual(twseUrls, []);
server.doGet({parameter:{action:"ytd",sym:"00679B",mkt:"tw",year:"2027"}});
assert.ok(twseUrls[0].endsWith("&stockNo=00679B"));
const ticker="TSLL261127C00010000", printTs=Date.parse("2026-11-23T20:59:41Z")/1000;
server.UrlFetchApp={fetchAll:requests=>{
  assert.equal(requests.length,1);
  assert.equal(new URL(requests[0].url).pathname,"/v8/finance/chart/"+ticker);
  const chart={chart:{result:[{meta:{symbol:ticker,instrumentType:"OPTION",
    regularMarketPrice:0.39,regularMarketTime:printTs}}]}};
  return [{getResponseCode:()=>200,getContentText:()=>JSON.stringify(chart)}];
}};
const batch=server.doGet({parameter:{action:"quotes",syms:ticker,mkt:"us"}});
assert.equal(batch.q[ticker].p,0.39);
assert.equal(batch.q[ticker].ts,printTs);
const nightTs = Date.parse("2026-11-24T02:00:00Z") / 1000; // Monday 21:00 ET
server.Date = class extends Date { constructor(...args){ super(...(args.length ? args : [nightTs*1000])); } static now(){return nightTs*1000;} };
server.Utilities = {formatDate: (_, zone, pattern) => pattern === "u" ? "1" : "21:00:00"};
server.yahooAuth = () => ({cookie:"fixture",crumb:"fixture"});
let quote = {symbol:"TEST",regularMarketPrice:20,overnightMarketPrice:22,overnightMarketTime:nightTs-60};
server.UrlFetchApp = {fetch: url => {
  assert.ok(url.includes("overnightPrice=true"));
  return {getResponseCode:()=>200,getContentText:()=>JSON.stringify({quoteResponse:{result:[quote]}})};
}};
let prices = {};
server.addNightPrices(["TEST","7203.T"],prices);
assert.equal(prices.TEST.p,22);
assert.equal(prices.TEST.prev,20);
assert.equal(prices.TEST.ts,nightTs-60);
prices = {TEST:{p:20,ts:nightTs-7200}};
quote.overnightMarketTime = nightTs-4000;
server.addNightPrices(["TEST"],prices);
assert.equal(prices.TEST.p,20);
delete quote.overnightMarketTime;
server.addNightPrices(["TEST"],prices);
assert.equal(prices.TEST.p,20);
// v14.2: long histories keep the first row and both ends of every older month.
const dates=(a,b)=>Array.from(server.mergeCore(a,b).hist,h=>h.d);
const days=[];
for(let t=Date.UTC(2026,1,10);days.length<1100;t+=864e5)days.push({d:new Date(t).toISOString().slice(0,10),u:1,ci_u:1,pnlBasis:"trades"});
const kept=dates({hist:days},{});
assert.equal(kept[0],"2026-02-10");
for(const d of ["2026-02-28","2026-03-01","2026-12-31","2027-01-01"])assert.ok(kept.includes(d),d);
assert.ok(!kept.includes("2026-02-20"));
assert.deepEqual(kept.slice(-730),days.slice(-730).map(h=>h.d));
assert.deepEqual(dates({hist:days},{hist:kept.map(d=>({d}))}),kept);
assert.deepEqual(dates({hist:kept.map(d=>({d}))},{}),kept);
// v14.2: benchmark closes use the adjusted series, skip gaps, and accept only US and Taiwan symbols (v14.3).
let asked="";
const bar=d=>Date.parse(d+"T14:30:00Z")/1000;
server.UrlFetchApp={fetch:url=>{asked=url;return {getResponseCode:()=>200,getContentText:()=>JSON.stringify({chart:{result:[{
  meta:{gmtoffset:-18000},timestamp:["2026-02-09","2026-02-10","2026-02-11"].map(bar),
  indicators:{quote:[{close:[101,102,103]}],adjclose:[{adjclose:[100,null,102.123456]}]}}]}})}}};
const bench=server.doGet({parameter:{action:"bench",sym:"VOO",from:"2026-02-10"}});
assert.deepEqual(JSON.parse(JSON.stringify(bench.rows)),[["2026-02-09",100],["2026-02-11",102.1235]]);
assert.ok(asked.includes("/chart/VOO?"));
asked="";
for(const sym of ["../x","","a b","7203.T","QQQ?x=1"])assert.equal(server.doGet({parameter:{action:"bench",sym,from:"2026-02-10"}}).ok,false,sym);
assert.equal(asked,"");
for(const sym of ["QQQ","SOXX","BRK-B","^GSPC","0050.TW","00881.TW","6488.TWO"])assert.equal(server.doGet({parameter:{action:"bench",sym,from:"2026-02-10"}}).ok,true,sym);
asked="";
assert.equal(server.doGet({parameter:{action:"bench",sym:"VOO",from:"x"}}).ok,false);
assert.equal(asked,"");
console.log("GAS v14.3 OK — sync, history rules, Taiwan dates, OTC quotes, restore, wallet, Cathay holdings, option quotes and overnight prices");
