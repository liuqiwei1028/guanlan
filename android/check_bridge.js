// Run with node android/check_bridge.js. No credentials or device required.
const vm=require("vm"),assert=require("assert").strict,fs=require("fs");
const requests=[], responses=new Map();
const ctx={
    window:{},document:{addEventListener(){}},setTimeout,clearTimeout,
    Guanlan:{
        query(id,path,body){requests.push({id,path,body})},
        take(id){const result=responses.get(id);responses.delete(id);return result}
    }
};
vm.runInNewContext(fs.readFileSync(__dirname+'/phone.js','utf8'),ctx);
const {mobileRequest,mobileDone}=ctx.window;
function reply(id,data){
    responses.set(id,JSON.stringify(data));
    mobileDone(id,true);
}
async function test(){
    const get=mobileRequest('news'),post=mobileRequest('report',{ai:false,date:'2026-12-17'});
    assert.equal(requests[0].body,'');
    assert.equal(JSON.parse(requests[1].body).ai,false);
    reply(requests[1].id,{content:'复盘'});
    reply(requests[0].id,{items:[1,2]});
    assert.equal((await get).items.length,2);
    assert.equal((await post).content,'复盘');
    const invalid=mobileRequest('bond-import',{csv:'bad'});
    reply(requests[2].id,{error:'导入失败'});
    await assert.rejects(invalid,/导入失败/);
    const bad=mobileRequest('weekly');
    mobileDone(requests[3].id,false);
    await assert.rejects(bad,/暂时无法读取/);
    reply(requests[3].id,{items:[3]});
    assert.equal(responses.size,0);
    console.log('Bridge callback checks passed');
}
test().catch(e=>{console.error(e);process.exitCode=1});
