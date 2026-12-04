"use strict";
// Geometry in projected map pixels: matches the outline visible to the user.
const LassoGeometry = (() => {
    const cross=(a,b,c)=>(b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);
    const onSegment=(a,b,p)=>Math.abs(cross(a,b,p))<1e-7 &&
        p.x>=Math.min(a.x,b.x)-1e-7 && p.x<=Math.max(a.x,b.x)+1e-7 &&
        p.y>=Math.min(a.y,b.y)-1e-7 && p.y<=Math.max(a.y,b.y)+1e-7;
    function intersects(a,b,c,d) {
        return onSegment(a,b,c)||onSegment(a,b,d)||onSegment(c,d,a)||onSegment(c,d,b)||
            ((cross(a,b,c)>0)!==(cross(a,b,d)>0) && (cross(c,d,a)>0)!==(cross(c,d,b)>0));
    }
    function validate(points) {
        const p=points.filter((v,i)=>!i||v.x!==points[i-1].x||v.y!==points[i-1].y);
        if(p.length>1 && p[0].x===p.at(-1).x && p[0].y===p.at(-1).y) p.pop();
        if(p.length<3 || p.some(v=>!Number.isFinite(v.x)||!Number.isFinite(v.y))) return null;
        let area=0;
        for(let i=0;i<p.length;i++){
            const a=p[i],b=p[(i+1)%p.length],c=p[(i+2)%p.length];
            if(Math.abs(cross(a,b,c))<1e-7 && (onSegment(a,b,c)||onSegment(b,c,a))) return null;
            area+=a.x*b.y-b.x*a.y;
            for(let j=i+2;j<p.length;j++){
                if(i===0 && j===p.length-1) continue;
                if(intersects(a,b,p[j],p[(j+1)%p.length])) return null;
            }
        }
        return Math.abs(area)>=32?p:null;
    }
    function contains(p,point) {
        let inside=false;
        for(let i=0,j=p.length-1;i<p.length;j=i++){
            const a=p[j],b=p[i];
            if(onSegment(a,b,point)) return true;
            if((a.y>point.y)!==(b.y>point.y) && point.x<(b.x-a.x)*(point.y-a.y)/(b.y-a.y)+a.x) inside=!inside;
        }
        return inside;
    }
    return {validate,contains};
})();
if(typeof module!=="undefined") module.exports=LassoGeometry;
