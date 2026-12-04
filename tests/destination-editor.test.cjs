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
