// Vesqaryn operator-only CDP adapter. Never expose raw CDP methods to a model.
import { createHash } from 'node:crypto'
import { pathToFileURL } from 'node:url'
import { setTimeout as wait } from 'node:timers/promises'

function check(ok, message) {
  if (!ok) throw new Error(message)
}
const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex')

export function validate(a, endpoint) {
  check(/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(endpoint) &&
    Number(endpoint.split(':')[2]) <= 65535, 'explicit loopback VESQ_CDP required')
  const fields = {tabs:[], open:['url'], observe:[], close:[], navigate:['url'],
    click:['selector'], fill:['selector','text'], scroll:['dy']}
  check(a && typeof a.op === 'string' && Object.hasOwn(fields,a.op), 'unsupported operation')
  const keys = ['op', ...fields[a.op]]
  if (!['tabs','open'].includes(a.op)) keys.push('tab')
  if (!['tabs','open','observe'].includes(a.op)) keys.push('observation')
  check(keys.every(k => Object.hasOwn(a,k)) && Object.keys(a).length === keys.length,
    'missing or unexpected argument')
  if ('tab' in a) check(typeof a.tab === 'string' && /^[0-9a-f]{32}$/i.test(a.tab),'invalid tab')
  if ('observation' in a) check(typeof a.observation === 'string' &&
    /^[0-9a-f]{64}$/.test(a.observation), 'invalid observation')
  if ('url' in a) {
    check(typeof a.url === 'string' && a.url.length <= 4096 && /^https?:\/\//.test(a.url),'unsafe URL')
    let u
    try { u = new URL(a.url) } catch { throw Error('invalid URL') }
    check(!u.username && !u.password,'embedded credentials')
  }
  if ('selector' in a) check(typeof a.selector === 'string' &&
    (/^#[a-zA-Z_][a-zA-Z0-9_-]{0,127}$/.test(a.selector) ||
      (/^@(0|[1-9][0-9]{0,2}):[0-9a-f]{16}$/.test(a.selector) &&
       a.selector.split(':')[1] === a.observation.slice(0,16))),'invalid or stale control')
  if ('text' in a) check(typeof a.text === 'string' && a.text.length <= 4096,'invalid text')
  if ('dy' in a) check(Number.isSafeInteger(a.dy) && Math.abs(a.dy) <= 5000,'invalid delta')
}

async function connect(endpoint) {
  const response = await fetch(endpoint+'/json/version',{redirect:'error',signal:AbortSignal.timeout(3000)})
  check(response.ok,'CDP unavailable')
  const {webSocketDebuggerUrl:url} = await response.json()
  check(typeof url === 'string' && url.startsWith(endpoint.replace('http:', 'ws:')+'/devtools/browser/') &&
    /^[a-f\d-]+$/i.test(url.split('/devtools/browser/')[1]),'unexpected session')
  const socket = new WebSocket(url)
  await new Promise((resolve,reject) => {
    socket.onopen = resolve
    socket.onerror = () => reject(Error('CDP connection failed'))
  })
  let counter = 0
  const pending = new Map()
  socket.onclose = () => pending.forEach(p => p.reject(Error('session lost')))
  socket.onmessage = event => {
    const {id,result,error} = JSON.parse(event.data)
    const p = pending.get(id)
    if (!p) return
    pending.delete(id)
    if (error) p.reject(Error('CDP operation rejected'))
    else p.resolve(result)
  }
  return {
    session:digest(url),
    close:()=>socket.close(),
    send:(method,params={},sessionId)=>new Promise((resolve,reject)=>{
      const id = ++counter
      pending.set(id,{resolve,reject})
      socket.send(JSON.stringify({id,method,params,sessionId}))
    })
  }
}

// Executed in an isolated world. Page strings never become source code.
function interact(action, previous) {
  const nodes = [...document.querySelectorAll('input,textarea,button,a,select,[role],[contenteditable]')]
  function label(n) {
    const ids = n.getAttribute('aria-labelledby')?.trim().split(/\s+/).slice(0,8) || []
    return (ids.map(id => document.getElementById(id)?.innerText).join(' ').trim() ||
      n.ariaLabel || n.labels?.[0]?.innerText || n.placeholder || n.title ||
      (n.matches('a,button,[role=button],[role=link]') ? n.innerText : '') || '')
      .replace(/\s+/g,' ').trim().slice(0,160)
  }
  const restricted = n => n.matches('input[type=password],input[type=hidden],input[type=file]') ||
    /pass|secret|token|key|pin|card|otp|code|auth|credential|cvv|cc-|billing|security/i.test(
      [n.id,n.name,n.placeholder,n.autocomplete,n.ariaLabel,label(n)].join(' '))
  const snapshot = () => {
    if (nodes.length > 1000 || document.documentElement.outerHTML.length > 2000000) throw Error()
    const geometry = nodes.map(n => {
      const {x,y,width,height} = n.getBoundingClientRect()
      const value = n.matches('input,textarea,select') && !restricted(n) ? n.value : null
      if (value?.length > 8192) throw Error()
      return [x,y,width,height,n.checked,n.disabled,value,n.selectedIndex,n===document.activeElement]
    })
    const controls = nodes.flatMap((n,index) => {
      if (n.matches('input[type=hidden]')) return []
      const [x,y,w,h] = geometry[index]
      const unique = /^[a-zA-Z_][a-zA-Z0-9_-]{0,127}$/.test(n.id) &&
        document.querySelectorAll('#'+n.id).length===1
      const role = n.getAttribute('role') || (n.matches('a[href]') ? 'link' :
        n.matches('textarea,input[type=text],input:not([type])') ? 'textbox' :
        n.matches('input[type=search]') ? 'searchbox' : n.localName)
      return [{selector:unique ? '#'+n.id : '@'+index, kind:n.localName,type:n.type,role,
        label:label(n), disabled:n.matches(':disabled,[aria-disabled=true]'),
        visible:w>0 && h>0 && n.contains(document.elementFromPoint(x+w/2,y+h/2))}]
    })
    const text = document.body.innerText.slice(0,4096)
    return {html:document.documentElement.outerHTML,geometry,controls,text,url:location.href,
      title:document.title,scrollX,scrollY,width:innerWidth,height:innerHeight,
      focused:document.hasFocus(),active:document.activeElement?.id,ready:document.readyState}
  }
  const state = snapshot()
  if (!action) return state
  if (JSON.stringify(state) !== JSON.stringify(previous) || !state.focused) return 'stale or inactive'
  if (action.op === 'scroll') {
    scrollBy({top:action.dy,behavior:'instant'})
    return scrollY !== state.scrollY ? 'ok' : 'no scroll observed'
  }
  const matches = action.selector.startsWith('@')
    ? [nodes[Number(action.selector.slice(1).split(':')[0])]].filter(Boolean)
    : document.querySelectorAll(action.selector)
  const n = matches[0]
  if (matches.length !== 1 || n.matches(':disabled,[aria-disabled=true]')) return 'target unavailable'
  if (n.closest('[inert],[aria-hidden=true],[aria-disabled=true]') || !n.checkVisibility({
    opacityProperty:true,visibilityProperty:true})) return 'target hidden'
  const r = n.getBoundingClientRect()
  if (!n.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))) return 'target occluded'
  if (action.op === 'click') {
    if (!n.matches('button,a[href],[role=button]')) return 'unsupported click'
    if (n.matches('a')) {
      const url = new URL(n.href)
      if (url.origin!==location.origin || !/^https?:$/.test(url.protocol) ||
          url.username || url.password || (n.target && n.target!=='_self')) return 'manual action required'
    }
    const intent = [label(n),n.innerText,n.id,n.name,n.title,n.href].join(' ')
    if (n.form || n.closest('form,[download]') || !label(n) ||
        /send|submit|checkout|purchase|delete|remove|buy|pay|allow|grant|transfer|share|publish|confirm|approve|login|sign.?in|authorize|upload|download|subscribe|order/i.test(intent))
      return 'manual action required'
    n.click()
  } else {
    if (!n.matches('input[type=search],input[type=text],input:not([type]),textarea') ||
        n.readOnly || restricted(n)) return 'restricted field'
    n.value = action.text
    n.dispatchEvent(new Event('input',{bubbles:true}))
    if (n.value !== action.text) return 'fill unconfirmed'
  }
  return 'ok'
}

function safeUrl(raw) {
  try {
    const u = new URL(raw)
    if (['http:','https:'].includes(u.protocol)) return u.origin+u.pathname
  } catch {}
  return '[restricted]'
}

async function run(a) {
  const endpoint = process.env.VESQ_CDP
  validate(a,endpoint)
  const {send,session,close} = await connect(endpoint)
  try {
    const pages = async () => (await send('Target.getTargets')).targetInfos.filter(t => t.type==='page')
    if (a.op === 'tabs') return {session,tabs:(await pages()).map(t=>({
      tab:t.targetId,title:t.title.slice(0,256),url:safeUrl(t.url)
    }))}
    const tab = a.op === 'open' ? (await send('Target.createTarget',{url:'about:blank'})).targetId : a.tab
    check((await pages()).some(t => t.targetId === tab),'session or tab lost')
    const {sessionId} = await send('Target.attachToTarget',{targetId:tab,flatten:true})
    const call = (method,params) => send(method,params,sessionId)
    const {windowId:window} = await send('Browser.getWindowForTarget',{targetId:tab})
    const frame = async () => (await call('Page.getFrameTree')).frameTree.frame
    const evaluate = async (executionContextId,...args) => {
      const out = await call('Runtime.callFunctionOn',{executionContextId,
        functionDeclaration:interact.toString(), arguments:args.map(value=>({value})),returnByValue:true})
      check(!out.exceptionDetails,'unreadable, changed or oversized page')
      return out.result.value
    }
    const observe = async () => {
      const f = await frame()
      check(safeUrl(f.url) !== '[restricted]','only HTTP(S) pages supported')
      const {executionContextId:id} = await call('Page.createIsolatedWorld',{frameId:f.id,worldName:'vesqaryn'})
      const state = await evaluate(id)
      check((await frame()).loaderId===f.loaderId,'page changed during observation')
      const observation = digest([session,tab,window,f.loaderId,state])
      const {url,title,text,controls,scrollY,focused} = state
      return {id,state,output:{session,tab,window,observation,url:safeUrl(url),
        title:title.slice(0,256),text,scrollY,focused,
        controls:controls.map(c=>c.selector.startsWith('@') ?
          {...c,selector:c.selector+':'+observation.slice(0,16)} : c)}}
    }
    if (a.op !== 'open') {
      const before = await observe()
      if (a.op === 'observe') return before.output
      check(a.observation === before.output.observation && before.state.focused,'stale or inactive')
      if (a.op === 'close') {
        await send('Target.closeTarget',{targetId:tab})
        await wait(250)
        check(!(await pages()).some(t=>t.targetId===tab),'close uncertain')
        return {session,tab,closed:true}
      }
      if (a.op !== 'navigate') {
        const status = await evaluate(before.id,a,before.state)
        check(status==='ok',status)
      }
    }
    let loader
    if (a.url) {
      const result = await call('Page.navigate',{url:a.url})
      loader = result.loaderId
      check(!result.errorText && !result.isDownload,'navigation uncertain')
    }
    // Retry reads only. Never repeat an uncertain input.
    let last
    for (let i=0;i<8;i++) {
      await wait(150+i*40)
      try {
        const sample = await observe()
        if (loader && (await frame()).loaderId!==loader) continue
        if (sample.state.ready==='complete' && last===sample.output.observation) return sample.output
        last = sample.output.observation
      } catch { last = undefined }
    }
    throw Error('unstable observation, inspect before retry')
  } finally { close() }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const fail = message => { console.log(JSON.stringify({error:message})); process.exit(1) }
  setTimeout(()=>fail('deadline exceeded, inspect before retry'),12000).unref()
  try {
    let raw = ''
    process.stdin.setEncoding('utf8')
    for await (const chunk of process.stdin) {
      raw += chunk
      check(raw.length <= 16384,'request too large')
    }
    console.log(JSON.stringify(await run(JSON.parse(raw))))
  } catch (e) {
    fail(e instanceof SyntaxError ? 'invalid JSON' : e.message)
  }
}
