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
assert.equal(server.doGet({ parameter: { action: "ping" } }).version, "v13");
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
console.log("GAS v13 OK — sync, restore, wallet, Cathay holdings, option quotes and overnight prices");
