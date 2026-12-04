const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const source=fs.readFileSync("src/web/destinations.js","utf8");
const context=vm.createContext({});
vm.runInContext(source.slice(0,source.indexOf("function scheduleRow(")),context);
test("Tuesday copy selects Wednesday Thursday Friday only",()=>{
    const actual=vm.runInContext(`JSON.stringify(selectedCopyRows(
        days.map(day=>({dataset:{kind:"weekly",day}})),
        days.filter(day=>day!=="Tue").map(day=>({day,control:{checked:["Wed","Thu","Fri"].includes(day),value:"Mon"}})),
        "Tue").map(row=>row.dataset.day))`,context);
    assert.equal(actual,'["Wed","Thu","Fri"]');
});
test("source and exception rows are never copy targets",()=>{
    const actual=vm.runInContext(`selectedCopyRows([{dataset:{kind:"weekly",day:"Tue"}},{dataset:{kind:"recurring",day:"Wed"}}],
        ["Tue","Wed"].map(day=>({day,control:{checked:true}})),"Tue").length`,context);
    assert.equal(actual,0);
});

test("strict day/month/year dates round trip and reject impossible dates",()=>{
    assert.equal(vm.runInContext('parseDisplayDate("24/12/2026")',context),"2026-12-24");
    assert.equal(vm.runInContext('displayDate("2027-01-03")',context),"03/01/2027");
    assert.equal(vm.runInContext('parseDisplayDate("29/02/2024")',context),"2024-02-29");
    for(const value of ["31/02/2026","29/02/2026","2026-12-24","12/24/2026"]) assert.equal(vm.runInContext("parseDisplayDate("+JSON.stringify(value)+")",context),"");
});

test("single digit day and month are accepted and normalized",()=>{
    for(const value of ["1/2/2027","01/2/2027","1/02/2027","01/02/2027"]) {
        assert.equal(vm.runInContext("displayDate(parseDisplayDate("+JSON.stringify(value)+"))",context),"01/02/2027");
    }
    assert.equal(vm.runInContext('parseDisplayDate("0/2/2027")',context),"");
});
