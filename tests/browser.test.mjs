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

test('control references bind to one observation',()=>{
  const action = {op:'fill',tab:'A'.repeat(32),selector:'@7:'+ 'b'.repeat(16),
    observation:'b'.repeat(64),text:'hello'}
  validate(action,ep)
  assert.throws(()=>validate({...action,observation:'c'.repeat(64)},ep))
  for (const index of ['1000','-1','01','1.5','','0#go'])
    assert.throws(()=>validate({...action,selector:'@'+index+':'+'b'.repeat(16)},ep))
})

function invoke(a) {
  return new Promise((resolve,reject)=>{
    const c = spawn(process.execPath,['browser.mjs'])
    let raw = ''
    c.stdout.on('data',d=>raw+=d)
    c.on('close',code=>code ? reject(Error(raw)) : resolve(JSON.parse(raw)))
    c.stdin.end(JSON.stringify(a))
  })
}

test('dedicated live Chrome round trip',{skip:!process.env.VESQ_TEST_CDP},async t=>{
  process.env.VESQ_CDP = process.env.VESQ_TEST_CDP
  const server = createServer((_,res)=>{
    res.setHeader('Content-Type','text/html')
    res.end(`<title>Fixture</title><input id="q" type="search"><input id="pw" type="password">
      <button id="go" onclick="this.innerText=document.querySelector('#q').value">Go</button>
      <button aria-label="Next record" onclick="this.innerText='Moved'">Next</button>
      <button>Purchase</button><input placeholder="Filter">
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
  const ref = name => current.controls.find(c=>c.label===name).selector
  assert.match(ref('Next record'),/^@/)
  await assert.rejects(act('click',{selector:ref('Purchase')}),/manual action required/)
  const previous = current.observation
  current = await act('fill',{selector:ref('Filter'),text:'private-test-data'})
  assert.notEqual(current.observation,previous)
  assert.doesNotMatch(JSON.stringify(current),/private-test-data/)
  await assert.rejects(act('click',{selector:'#go',observation:previous}),/stale/)
  current = await act('click',{selector:ref('Next record')})
  assert.match(current.text,/Moved/)
  current = await act('scroll',{dy:300})
  assert.ok(current.scrollY>0)
  current = await act('navigate',{url:url+'next'})
  assert.equal(current.url,url+'next')
  assert.equal((await act('close')).closed,true)
})

test('Live session against isolated Chrome', {skip:!process.env.VESQ_TEST_CDP}, async () => {
  const {execFileSync} = await import('node:child_process')
  execFileSync(process.platform === 'win32' ? 'python' : 'python3',
    ['-m','unittest','discover','-s','tests','-p','test_live_browser.py','-v'],
    {stdio:'inherit',timeout:180000})
})
