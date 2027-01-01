import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { spawn } from 'node:child_process'
import { validate, verifyEffect } from '../browser.mjs'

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

test('fresh input confirmation binds origin, focused control and final value',()=>{
  const field = {nodeIndex:0,selector:'#q',kind:'input',type:'search',role:'searchbox',label:'Find',visible:true}
  const before = {url:'http://127.0.0.1:1234/',focused:true,controls:[field],geometry:[[]],scrollY:0}
  const after = {...before,geometry:[[0,0,1,1,false,false,'result']]}
  const action = {op:'fill',selector:'#q',text:'result'}
  assert.doesNotThrow(()=>verifyEffect(action,before,after),'exact result must verify')
  for (const change of [{url:'http://127.0.0.1:1235/'},{focused:false},{blocked:'permission'},
      {controls:[]},{controls:[{...field,label:'replacement'}]},{geometry:before.geometry}]) {
    assert.throws(()=>verifyEffect(action,before,{...after,...change}),/origin|manual review|unconfirmed/,
      'unrelated or reverted result must not verify')
  }
  assert.throws(()=>verifyEffect({op:'click'},before,before),/unconfirmed/,'unchanged click must not succeed')
  assert.throws(()=>verifyEffect({op:'scroll',dy:1},before,{...before,scrollY:-1}),/unconfirmed/,
    'scroll must move in requested direction')
  assert.throws(()=>verifyEffect({op:'navigate',url:before.url+'other'},before,before),/unconfirmed/,
    'wrong path cannot verify navigation')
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
      <button id="noop">No change</button><input id="revert" oninput="setTimeout(()=>this.value='',10)">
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
  assert.ok(!current.controls.some(c=>c.selector==='#pw'),'Protected inputs must not be offered as targets')
  await assert.rejects(act('fill',{selector:'#pw',text:'x'}),/restricted field/)
  await assert.rejects(act('click',{selector:'#noop'}),/click unconfirmed/,'No visible effect requires manual inspection')
  current = await invoke({op:'observe',tab})
  await assert.rejects(act('fill',{selector:'#revert',text:'temporary'}),/input unconfirmed/,'Async revert must fail verification')
  current = await invoke({op:'observe',tab})
  await assert.rejects(act('navigate',{url:'http://127.0.0.1:1/different'}),/origin changed/,'Port change requires new tab')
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

test('select schema refuses frame, shadow and unsafe option references',()=>{
  const a = {op:'select',tab:'C'.repeat(32),observation:'b'.repeat(64),selector:'#mode',value:'dark'}
  assert.doesNotThrow(()=>validate(a,ep),'valid select must pass the contract')
  for (const extra of [{value:1},{value:'\n'},{value:''},{value:'x'.repeat(257)},{frame:0},{shadow:1}]) {
    assert.throws(()=>validate({...a,...extra},ep),/read-only|invalid option/,'unsafe select rejected')
  }
})

test('dedicated Chrome read-only regions, select and refusal boundaries',{skip:!process.env.VESQ_TEST_CDP}, async t=>{
  process.env.VESQ_CDP = process.env.VESQ_TEST_CDP
  const server = createServer((req,res)=>{
    res.setHeader('Content-Type','text/html')
    const extra = req.url==='/challenge' ? '<div class="captcha">Verify</div>' :
      req.url==='/permission' ? '<dialog open>Allow?</dialog>' : ''
    res.end(`<button id="top">One</button>
      <select id="mode" onchange="document.querySelector('#top').textContent=this.value">
        <option value="light">Day</option><option value="dark">Night</option>
        <option value="locked" disabled>Locked</option>
      </select>
      <a id="file" download href="/test.txt">Fetch</a>
      <button id="account">Change account</button>
      <div id="host"></div>
      <iframe srcdoc="<button id='child'>Frame read</button>"></iframe>
      <script>document.querySelector('#host').attachShadow({mode:'open'}).innerHTML='<button id="inside">Shadow read</button>'</script>
      ${extra}`)
  })
  await new Promise((ok,no)=>server.on('error',no).listen(0,'127.0.0.1',ok))
  t.after(()=>server.close())
  const url = 'http://127.0.0.1:'+server.address().port+'/'
  let state = await invoke({op:'open',url})
  const {tab} = state
  const act = (op,args={})=>invoke({op,tab,observation:state.observation,...args})
  assert.ok(state.focused,'precondition requires focused tab')
  for (const [kind,name] of [['frame','Frame read'],['shadow','Shadow read']]) {
    const region = state.regions.find(r=>r.kind===kind)
    assert.ok(region?.readOnly && region.text.includes(name),'nested visible text must be read-only')
    assert.ok(region.controls.some(c=>c.label===name) && region.controls.every(c=>!c.selector),
      'nested controls must expose labels without executable selectors')
  }
  for (const selector of ['#inside','#child']) {
    await assert.rejects(act('click',{selector}),/target unavailable/,'nested selectors cannot execute')
  }
  await assert.rejects(act('click',{selector:'#file'}),/download refused/,'download blocked')
  await assert.rejects(act('click',{selector:'#account'}),/manual action required/,'account changes blocked')
  await assert.rejects(act('select',{selector:'#mode',value:'locked'}),/option unavailable/,'disabled option blocked')
  const old = state.observation
  state = await act('select',{selector:'#mode',value:'dark'})
  assert.equal(state.controls.find(c=>c.selector==='#top').label,'dark','change event observed')
  assert.ok(state.controls.find(c=>c.selector==='#mode').options.some(o=>o.selected && o.value==='dark'),
    'selected value confirmed')
  await assert.rejects(act('click',{selector:'#top',observation:old}),/stale/,'old selection invalidated')
  for (const [path,reason] of [['challenge',/captcha/],['permission',/permission/]]) {
    const other = await invoke({op:'open',url:url+path})
    assert.match(other.blocked,reason,'challenge detected before input')
    await assert.rejects(invoke({op:'click',tab:other.tab,observation:other.observation,selector:'#top'}),
      reason,'challenge prevents action')
    assert.ok((await invoke({op:'close',tab:other.tab,observation:other.observation})).closed,'challenge cleanup')
  }
  const previous = state.observation
  state = await invoke({op:'observe',tab})
  await assert.rejects(act('click',{selector:'#top',observation:previous}),/stale/,'tab switch invalidates approval')
  assert.ok((await act('close')).closed,'session must close')
  await assert.rejects(invoke({op:'observe',tab}),/session or tab lost/,'closed target cannot be reused')
})
