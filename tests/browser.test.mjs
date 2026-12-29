import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { spawn } from 'node:child_process'
import { validate } from '../browser.mjs'

const ep = 'http://127.0.0.1:9222'
test('explicit loopback and strict field schema',()=>{
  for (const url of ['', 'https://example.org','http://127.0.0.1:9222@host']) {
    assert.throws(()=>validate({op:'tabs'},url))
  }
  for (const url of ['file:///tmp','javascript:void(0)','https://secret@host']) {
    assert.throws(()=>validate({op:'open',url},ep))
  }
  const action = {op:'click',tab:'A'.repeat(32),selector:'#go',observation:'b'.repeat(64)}
  validate(action,ep)
  for (const change of [{selector:'input[value]'},{observation:''},{script:'alert()'},{op:'eval'}])
    assert.throws(()=>validate({...action,...change},ep))
})

function invoke(a) {
  return new Promise((resolve,reject)=>{
    const c = spawn(process.execPath,['browser.mjs'])
    let raw = ''
    c.stdout.on('data',d=>raw+=d)
    c.on('exit',code=>code ? reject(Error(raw)) : resolve(JSON.parse(raw)))
    c.stdin.end(JSON.stringify(a))
  })
}

test('dedicated live Chrome round trip',{skip:!process.env.VESQ_TEST_CDP},async t=>{
  process.env.VESQ_CDP = process.env.VESQ_TEST_CDP
  const server = createServer((_,res)=>{
    res.setHeader('Content-Type','text/html')
    res.end(`<title>Fixture</title><input id="q" type="search"><input id="pw" type="password">
      <button id="go" onclick="this.innerText=document.querySelector('#q').value">Go</button>
      <div style="height:3000px"></div>`)
  })
  await new Promise((ok,no)=>server.on('error',no).listen(0,'127.0.0.1',ok))
  t.after(()=>server.close())
  const url = 'http://127.0.0.1:'+server.address().port+'/'
  let current = await invoke({op:'open',url})
  const {tab} = current
  const act = (op,args={})=>invoke({op,tab,observation:current.observation,...args})
  assert.ok((await invoke({op:'tabs'})).tabs.some(x=>x.tab===tab))
  current = await invoke({op:'observe',tab})
  await assert.rejects(act('fill',{selector:'#pw',text:'x'}),/restricted field/)
  current = await act('fill',{selector:'#q',text:'Success'})
  const old = current.observation
  current = await act('click',{selector:'#go'})
  assert.match(current.text,/Success/)
  await assert.rejects(act('click',{selector:'#go',observation:old}),/stale/)
  current = await act('scroll',{dy:300})
  assert.ok(current.scrollY>0)
  current = await act('navigate',{url:url+'next'})
  assert.equal(current.url,url+'next')
  assert.equal((await act('close')).closed,true)
})
