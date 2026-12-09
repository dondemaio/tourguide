const {test}=require("node:test");
const assert=require("node:assert/strict");
const {validate,contains}=require("../src/web/lasso-geometry.js");
const points=coords=>coords.map(([x,y])=>({x,y}));
test("concave outline includes boundary and excludes notch",()=>{
    const p=validate(points([[0,0],[20,0],[20,20],[10,10],[0,20]]));
    assert.ok(p);
    assert.equal(contains(p,{x:5,y:5}),true);
    assert.equal(contains(p,{x:10,y:15}),false);
    assert.equal(contains(p,{x:15,y:15}),true);
    assert.equal(contains(p,{x:0,y:0}),true);
    assert.equal(contains(p,{x:21,y:5}),false);
});
test("rejects crossed, retraced, tiny and degenerate outlines",()=>{
    for(const c of [[[0,0],[20,20],[0,20],[20,0]],[[0,0],[20,0],[10,0],[20,20],[0,20]],[[0,0],[1,0],[1,1]],[[0,0],[10,0],[20,0]]]) assert.equal(validate(points(c)),null);
});
test("accepts duplicate samples and explicit closing point",()=>{
    assert.equal(validate(points([[0,0],[0,0],[20,0],[20,20],[0,20],[0,0]])).length,4);
});
