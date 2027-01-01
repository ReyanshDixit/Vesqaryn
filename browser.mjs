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
    click:['selector'], select:['selector','value'], fill:['selector','text'], scroll:['dy']}
  check(a && typeof a.op === 'string' && Object.hasOwn(fields,a.op), 'unsupported operation')
  check(!('frame' in a || 'shadow' in a),'frame and shadow controls are read-only')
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
    check(!/[\x00-\x20\x7f\\]/.test(a.url),'invalid URL')
  }
  if ('value' in a) check(typeof a.value === 'string' && a.value.length > 0 &&
    a.value.length <= 256 && !/[\x00-\x1f\x7f]/.test(a.value),'invalid option value')
  if ('selector' in a) check(typeof a.selector === 'string' &&
    (/^#[a-zA-Z_][a-zA-Z0-9_-]{0,127}$/.test(a.selector) ||
      (/^@(0|[1-9][0-9]{0,2}):[0-9a-f]{16}$/.test(a.selector) &&
       a.selector.split(':')[1] === a.observation.slice(0,16))),'invalid or stale control')
  if ('text' in a) check(typeof a.text === 'string' && a.text.length <= 4096 && !/[\x00-\x08\x0b-\x1f\x7f]/.test(a.text),'invalid text')
  if ('dy' in a) check(Number.isSafeInteger(a.dy) && a.dy!==0 && Math.abs(a.dy) <= 5000,'invalid delta')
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
    const {id,result,error,method} = JSON.parse(event.data)
    if (method === 'Page.javascriptDialogOpening') {
      pending.forEach(p => p.reject(Error('dialog requires manual review')))
      pending.clear()
      return
    }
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
  const consequential = /send|submit|checkout|purchase|delete|remove|buy|pay|allow|grant|transfer|share|publish|confirm|approve|login|sign.?in|authorize|upload|download|subscribe|order|account|password|sign.?up|register|profile|save changes/i
  const snapshot = () => {
    const regions = []
    const documents = []
    let blocked = ''
    let budget = 2000000
    let elements = 0
    function inspect(root, path, kind) {
      if (path.length > 6 || regions.length > 32) throw Error()
      if (!root) {
        regions.push({path,kind,readOnly:true,unavailable:true})
        return
      }
      const source = root.documentElement || root
      const markup = source.outerHTML || source.innerHTML
      budget -= markup.length
      if (budget < 0 || (elements += root.querySelectorAll('*').length) > 12000) throw Error()
      if (root.querySelector('[class*="captcha" i],[id*="captcha" i],iframe[src*="captcha" i],iframe[title*="captcha" i],iframe[src*="challenges.cloudflare.com" i],.cf-turnstile') ||
          /captcha|verify (?:that )?you.re (?:a )?human|verify (?:that )?you are (?:a )?human/i.test(root.body?.innerText || root.textContent || '')) {
        blocked = 'captcha requires manual review'
      } else if (root.querySelector('dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true],permission')) {
        blocked = 'permission or dialog requires manual review'
      }
      if (path.length) {
        const visible = root.documentElement ? root.body?.innerText || '' :
          [...root.children].map(n=>n.innerText || '').join(' ')
        const labels = [...root.querySelectorAll('button,a,input,textarea,select,[role]')]
          .filter(n=>!n.matches('input[type=hidden]')).slice(0,50)
          .map(n=>({kind:n.localName,label:restricted(n) ? '' : label(n)}))
        regions.push({path,kind,readOnly:true,text:visible.slice(0,1024),controls:labels})
        documents.push([markup,root.URL,root.defaultView?.performance.timeOrigin])
      }
      let index = 0
      for (const el of root.querySelectorAll('*')) {
        if (el.shadowRoot) inspect(el.shadowRoot,[...path,index],'shadow')
        if (el.matches('iframe,frame')) inspect(el.contentDocument,[...path,index],'frame')
        index++
      }
    }
    inspect(document,[],'top')
    if (nodes.length > 1000 || document.documentElement.outerHTML.length > 2000000) throw Error()
    const geometry = nodes.map(n => {
      const {x,y,width,height} = n.getBoundingClientRect()
      const value = n.matches('input,textarea,select') && !restricted(n) ? n.value : null
      if (value?.length > 8192) throw Error()
      return [x,y,width,height,n.checked,n.disabled,value,n.selectedIndex,n===document.activeElement]
    })
    const controls = nodes.flatMap((n,index) => {
      if (restricted(n)) return []
      const [x,y,w,h] = geometry[index]
      const unique = /^[a-zA-Z_][a-zA-Z0-9_-]{0,127}$/.test(n.id) &&
        document.querySelectorAll('#'+n.id).length===1
      const role = n.getAttribute('role') || (n.matches('a[href]') ? 'link' :
        n.matches('textarea,input[type=text],input:not([type])') ? 'textbox' :
        n.matches('input[type=search]') ? 'searchbox' : n.localName)
      return [{nodeIndex:index,selector:unique ? '#'+n.id : '@'+index, kind:n.localName,type:n.type,role,
        options:n.matches('select') && !restricted(n) ?
          [...n.options].slice(0,100).map(o=>({label:o.label.slice(0,120),selected:o.selected,
            disabled:o.matches(':disabled'),value:o.value.length<=256 ? o.value : null})) : null,
        label:label(n), disabled:n.matches(':disabled,[aria-disabled=true]'),
        visible:w>0 && h>0 && n.contains(document.elementFromPoint(x+w/2,y+h/2))}]
    })
    const text = document.body.innerText.slice(0,4096)
    const visibility = performance.getEntriesByType('visibility-state').map(e=>[e.name,e.startTime])
    return {visibility,regions,documents,blocked,html:document.documentElement.outerHTML,geometry,controls,text,url:location.href,
      title:document.title,scrollX,scrollY,width:innerWidth,height:innerHeight,
      focused:document.hasFocus(),active:document.activeElement?.id,ready:document.readyState}
  }
  const state = snapshot()
  if (!action) return state
  if (JSON.stringify(state) !== JSON.stringify(previous) || !state.focused) return 'stale or inactive'
  if (state.blocked) return state.blocked
  if (action.op === 'scroll') {
    scrollBy({top:action.dy,behavior:'instant'})
    return scrollY !== state.scrollY ? 'ok' : 'no scroll observed'
  }
  const matches = action.selector.startsWith('@')
    ? [nodes[Number(action.selector.slice(1).split(':')[0])]].filter(Boolean)
    : document.querySelectorAll(action.selector)
  const n = matches[0]
  if (!nodes.includes(n)) return 'target unavailable'
  if (restricted(n)) return 'restricted field'
  if (matches.length !== 1 || n.matches(':disabled,[aria-disabled=true]')) return 'target unavailable'
  if (n.closest('[inert],[aria-hidden=true],[aria-disabled=true]') || !n.checkVisibility({
    opacityProperty:true,visibilityProperty:true})) return 'target hidden'
  const r = n.getBoundingClientRect()
  if (!n.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))) return 'target occluded'
  if (n.matches('iframe,frame') || n.shadowRoot || n.querySelector('iframe,frame')) return 'frame and shadow controls are read-only'
  if (n.closest('[download]')) return 'download refused'
  const intent = [label(n),n.id,n.name,n.title,n.href].join(' ')
  if (action.op === 'click') {
    if (!n.matches('button,a[href],[role=button]')) return 'unsupported click'
    if (n.matches('a')) {
      const url = new URL(n.href)
      if (url.origin!==location.origin || !/^https?:$/.test(url.protocol) ||
          url.username || url.password || (n.target && n.target!=='_self')) return 'manual action required'
    }
    if (n.form || n.closest('form,[download]') || !label(n) ||
        consequential.test(intent+' '+n.innerText))
      return 'manual action required'
    n.click()
  } else if (action.op==='select') {
    if (!n.matches('select') || n.multiple || n.form || restricted(n)) return 'restricted field'
    const candidates = [...n.options].filter(o=>o.value===action.value)
    if (candidates.length!==1 || candidates[0].index>=100 || candidates[0].matches(':disabled') ||
        candidates[0].closest('[hidden]')) return 'option unavailable'
    if (consequential.test([intent,action.value,candidates[0].label].join(' '))) return 'manual action required'
    n.value = action.value
    for (const type of ['input','change']) n.dispatchEvent(new Event(type,{bubbles:true}))
    if (!n.isConnected || n.value!==action.value) return 'selection unconfirmed'
  } else {
    if (!n.matches('input[type=search],input[type=text],input:not([type]),textarea') ||
        n.readOnly || restricted(n)) return 'restricted field'
    if (consequential.test(intent)) return 'manual action required'
    n.value = action.text
    n.dispatchEvent(new Event('input',{bubbles:true}))
    if (n.value !== action.text) return 'fill unconfirmed'
  }
  return 'ok'
}

function safeUrl(raw) {
  try {
    const u = new URL(raw)
    if (!u.username && !u.password && ['http:','https:'].includes(u.protocol)) return u.origin+u.pathname
  } catch {}
  return '[restricted]'
}

export function verifyEffect(a, before, after) {
  const origin = new URL(before?.url ?? a.url).origin
  check(new URL(after.url).origin===origin && after.focused,'origin or focus changed, inspect before retry')
  if (a.op==='open') return
  check(!after.blocked,'manual review required after action')
  if (a.op==='navigate') {
    check(new URL(a.url).href===after.url,'navigation unconfirmed')
  } else if (a.op==='scroll') {
    check((after.scrollY-before.scrollY)*a.dy>0,'scroll unconfirmed')
  } else if (a.op==='click') {
    check(before.html!==after.html || before.text!==after.text || before.url!==after.url ||
      before.scrollY!==after.scrollY,'click unconfirmed, inspect before retry')
  } else if (a.op==='fill' || a.op==='select') {
    const ref = a.selector.split(':')[0]
    const prior = before.controls.find(c=>c.selector===ref)
    const current = after.controls.find(c=>c.selector===ref)
    check(prior && current && prior.kind===current.kind && prior.type===current.type &&
      prior.role===current.role && prior.label===current.label && current.visible &&
      !current.disabled && after.geometry[current.nodeIndex]?.[6]===(a.op==='fill' ? a.text : a.value),
      'input unconfirmed, inspect before retry')
  }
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
    if (a.op==='open') {
      await send('Browser.setDownloadBehavior',{behavior:'deny'})
      await send('Browser.grantPermissions',{permissions:[]})
    }
    const tab = a.op === 'open' ? (await send('Target.createTarget',{url:'about:blank'})).targetId : a.tab
    const target = (await pages()).find(t => t.targetId === tab)
    check(target,'session or tab lost')
    if (a.op!=='observe' && a.op!=='close') {
      const {browserContextIds} = await send('Target.getBrowserContexts')
      const browserContextId = browserContextIds.includes(target.browserContextId) ? target.browserContextId : undefined
      await send('Browser.setDownloadBehavior',{behavior:'deny',browserContextId})
    }
    const {sessionId} = await send('Target.attachToTarget',{targetId:tab,flatten:true})
    const call = (method,params) => send(method,params,sessionId)
    await call('Page.enable')
    const {windowId:window} = await send('Browser.getWindowForTarget',{targetId:tab})
    const frame = async () => (await call('Page.getFrameTree')).frameTree.frame
    const evaluate = async (executionContextId,...args) => {
      const out = await call('Runtime.callFunctionOn',{executionContextId,
        functionDeclaration:interact.toString(), arguments:args.map(value=>({value})),returnByValue:true})
      check(!out.exceptionDetails,'unreadable, changed or oversized page')
      return out.result.value
    }
    let before
    let origin = a.url ? new URL(a.url).origin : null
    const observe = async () => {
      const f = await frame()
      check(safeUrl(f.url) !== '[restricted]','only HTTP(S) pages supported')
      const frameOrigin = new URL(f.url).origin
      check(!origin || frameOrigin===origin,'origin changed')
      const {executionContextId:id} = await call('Page.createIsolatedWorld',{frameId:f.id,worldName:'vesqaryn'})
      const state = await evaluate(id)
      const fresh = await frame()
      check(fresh.id===f.id && fresh.loaderId===f.loaderId && new URL(fresh.url).origin===frameOrigin &&
        new URL(state.url).origin===frameOrigin && safeUrl(state.url)!=='[restricted]','page changed during observation')
      const observation = digest([session,target.browserContextId,tab,window,f.id,f.loaderId,frameOrigin,state])
      const {url,title,text,controls,scrollY,focused,regions,blocked} = state
      return {id,state,output:{session,tab,window,observation,url:safeUrl(url),
        title:title.slice(0,256),text,scrollY,focused,regions,blocked,
        controls:controls.map(({nodeIndex,...c})=>c.selector.startsWith('@') ?
          {...c,selector:c.selector+':'+observation.slice(0,16)} : c)}}
    }
    if (a.op !== 'open') {
      before = await observe()
      origin = new URL(before.state.url).origin
      if (a.op === 'observe') return before.output
      check(a.observation === before.output.observation && before.state.focused,'stale or inactive')
      if (a.op === 'close') {
        await send('Target.closeTarget',{targetId:tab})
        await wait(250)
        check(!(await pages()).some(t=>t.targetId===tab),'close uncertain')
        return {session,tab,closed:true}
      }
      check(!before.state.blocked,before.state.blocked)
      if (a.op !== 'navigate') {
        const status = await evaluate(before.id,a,before.state)
        check(status==='ok',status)
      }
    }
    let loader
    if (a.url) {
      const result = await call('Page.navigate',{url:a.url})
      loader = result.loaderId
      check(!result.isDownload,'download refused')
      check(!result.errorText,'navigation uncertain')
    }
    // Retry reads only. Never repeat an uncertain input.
    let last
    for (let i=0;i<8;i++) {
      await wait(150+i*40)
      try {
        const sample = await observe()
        if (loader && (await frame()).loaderId!==loader) continue
        if (sample.state.ready==='complete' && last===sample.output.observation) {
          verifyEffect(a,before?.state,sample.state)
          return sample.output
        }
        last = sample.output.observation
      } catch (error) {
        if (/unconfirmed|origin changed|manual review|origin or focus/.test(error.message)) throw error
        last = undefined
      }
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
